"""业务对象：员工（理发师 / 助理）、提成比例、产品、单子。

这些类不碰数据库，只负责「规则」：怎么算提成、怎么校验单子。
金额单位都是「分」（int），算出来的提成是 float（分），展示时再四舍五入。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Optional

CATEGORIES = ("cut", "perm", "dye", "wash")
CATEGORY_NAMES = {"cut": "剪发", "perm": "烫发", "dye": "染发", "wash": "洗吹"}
CARD_KINDS = ("new", "renew")
CARD_NAMES = {"new": "售卡", "renew": "续卡"}
PAY_MODES = ("commission", "fixed", "guarantee")

# 阶梯奖励默认值：[门槛(分), 比例]
DEFAULT_TIERS = [[4_000_000, 0.03], [5_000_000, 0.05], [6_000_000, 0.06], [7_000_000, 0.07]]


# --------------------------------------------------------------------------- 提成比例
@dataclass
class RateSet:
    """某个员工在某个时间点生效的一整套比例。"""
    labor_rate: float          # 手工提成
    labor_cost_rate: float     # 手工先扣的成本
    card_new_rate: float       # 售卡
    card_renew_rate: float     # 续卡
    product_main_rate: float   # 产品 主
    product_sub_rate: float    # 产品 副
    product_cost_rate: float   # 产品先扣的成本
    tiers: list = field(default_factory=list)  # [[门槛(分), 比例], ...] 按门槛升序
    effective_from: str = ""

    FIELDS = ("labor_rate", "labor_cost_rate", "card_new_rate", "card_renew_rate",
              "product_main_rate", "product_sub_rate", "product_cost_rate")

    @classmethod
    def from_row(cls, row) -> "RateSet":
        d = dict(row)
        tiers = d.get("tiers") or "[]"
        if isinstance(tiers, str):
            tiers = json.loads(tiers)
        return cls(**{k: float(d[k]) for k in cls.FIELDS},
                   tiers=sorted([[int(t), float(r)] for t, r in tiers]),
                   effective_from=d.get("effective_from", ""))

    def to_dict(self) -> dict:
        d = {k: getattr(self, k) for k in self.FIELDS}
        d["tiers"] = self.tiers
        d["effective_from"] = self.effective_from
        return d

    def same_as(self, other: "RateSet") -> bool:
        return all(abs(getattr(self, k) - getattr(other, k)) < 1e-9 for k in self.FIELDS) \
            and self.tiers == other.tiers


# --------------------------------------------------------------------------- 员工
@dataclass
class Employee:
    """员工基类。理发师和助理的差别放在子类里。"""
    id: Optional[int]
    name: str
    pay_mode: str = "commission"      # commission 提成 / fixed 固定 / guarantee 保底
    fixed_salary: int = 0             # 分
    guarantee_amount: int = 0         # 分
    active: bool = True
    client_type: Optional[str] = None

    role = "employee"
    role_name = "员工"

    # ---- 子类要覆盖的规则 ----
    @classmethod
    def default_rates(cls, client_type: Optional[str] = None) -> RateSet:
        raise NotImplementedError

    @property
    def counts_heads(self) -> bool:
        """单子上的人数 / 指定 / 男女能不能记给这个人。"""
        return False

    def tier_bonus_rate(self, cumulative_before: int, rates: RateSet) -> float:
        """阶梯奖励：录这一笔之前的累计业绩（分）已经超过哪个门槛，就拿哪个比例。"""
        return 0.0

    # ---- 通用规则 ----
    @property
    def earns_commission(self) -> bool:
        return self.pay_mode != "fixed"

    def labor_commission(self, amount: int, rates: RateSet) -> float:
        return amount * (1 - rates.labor_cost_rate) * rates.labor_rate

    def labor_tier_base(self, amount: int, rates: RateSet) -> float:
        return amount * (1 - rates.labor_cost_rate)

    def product_commission(self, amount: int, rates: RateSet, as_main: bool) -> float:
        rate = rates.product_main_rate if as_main else rates.product_sub_rate
        return amount * (1 - rates.product_cost_rate) * rate

    def product_tier_base(self, amount: int, rates: RateSet) -> float:
        return amount * (1 - rates.product_cost_rate)

    def card_commission(self, kind: str, share: float, rates: RateSet) -> float:
        rate = rates.card_new_rate if kind == "new" else rates.card_renew_rate
        return share * rate

    def final_pay(self, total_commission: float) -> float:
        """月底应发工资（分）。"""
        if self.pay_mode == "fixed":
            return float(self.fixed_salary)
        if self.pay_mode == "guarantee":
            return max(float(self.guarantee_amount), total_commission)
        return total_commission

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "role": self.role, "role_name": self.role_name,
            "client_type": self.client_type, "pay_mode": self.pay_mode,
            "fixed_salary": self.fixed_salary, "guarantee_amount": self.guarantee_amount,
            "active": self.active,
        }


class Stylist(Employee):
    role = "stylist"
    role_name = "理发师"

    @classmethod
    def default_rates(cls, client_type: Optional[str] = None) -> RateSet:
        if client_type == "own":   # 老师自己的客人：不扣成本，直接 50%
            labor_rate, labor_cost = 0.50, 0.0
        else:                      # 店里的客人：扣 10% 成本后 40%
            labor_rate, labor_cost = 0.40, 0.10
        return RateSet(labor_rate=labor_rate, labor_cost_rate=labor_cost,
                       card_new_rate=0.04, card_renew_rate=0.02,
                       product_main_rate=0.12, product_sub_rate=0.04, product_cost_rate=0.17,
                       tiers=[list(t) for t in DEFAULT_TIERS])

    @property
    def counts_heads(self) -> bool:
        return True

    def tier_bonus_rate(self, cumulative_before: int, rates: RateSet) -> float:
        rate = 0.0
        for threshold, r in rates.tiers:
            # 之前累计 >= 门槛：这一笔整笔都在门槛之上，拿奖励；
            # 跨过门槛的那一笔，它之前的累计 < 门槛，所以不拿。
            if cumulative_before >= threshold:
                rate = r
        return rate

    def to_dict(self) -> dict:
        d = super().to_dict()
        d["client_type_name"] = "自己客人" if self.client_type == "own" else "店里客人"
        return d


class Assistant(Employee):
    role = "assistant"
    role_name = "助理"

    @classmethod
    def default_rates(cls, client_type: Optional[str] = None) -> RateSet:
        return RateSet(labor_rate=0.08, labor_cost_rate=0.0,
                       card_new_rate=0.02, card_renew_rate=0.01,
                       product_main_rate=0.12, product_sub_rate=0.04, product_cost_rate=0.17,
                       tiers=[])


EMPLOYEE_CLASSES = {"stylist": Stylist, "assistant": Assistant}


def employee_from_row(row) -> Employee:
    d = dict(row)
    cls = EMPLOYEE_CLASSES[d["role"]]
    return cls(id=d["id"], name=d["name"], pay_mode=d["pay_mode"],
               fixed_salary=d.get("fixed_salary") or 0,
               guarantee_amount=d.get("guarantee_amount") or 0,
               active=bool(d["active"]), client_type=d.get("client_type"))


# --------------------------------------------------------------------------- 产品
@dataclass
class Product:
    id: Optional[int]
    name: str
    cost_price: int = 0
    sale_price: int = 0
    stock: int = 0
    active: bool = True

    @classmethod
    def from_row(cls, row) -> "Product":
        d = dict(row)
        return cls(id=d["id"], name=d["name"], cost_price=d["cost_price"],
                   sale_price=d["sale_price"], stock=d["stock"], active=bool(d["active"]))

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "cost_price": self.cost_price,
                "sale_price": self.sale_price, "stock": self.stock, "active": self.active}


# --------------------------------------------------------------------------- 单子
class ValidationError(Exception):
    pass


@dataclass
class Ticket:
    ticket_no: str
    biz_date: str
    items: list = field(default_factory=list)      # [{category, amount}]
    credits: list = field(default_factory=list)    # [{employee_id, category, amount}]
    products: list = field(default_factory=list)   # [{product_id, qty, amount, main_employee_id, sub_employee_id}]
    cards: list = field(default_factory=list)      # [{kind, amount, staff: [employee_id]}]
    pay_card: int = 0
    pay_cash: int = 0
    head_employee_id: Optional[int] = None
    head_category: Optional[str] = None
    is_regular: bool = False
    gender: Optional[str] = None
    note: str = ""
    id: Optional[int] = None
    created_at: str = ""
    updated_at: str = ""

    @property
    def items_total(self) -> int:
        return sum(i["amount"] for i in self.items)

    @property
    def products_total(self) -> int:
        return sum(p["amount"] for p in self.products)

    @property
    def cards_total(self) -> int:
        return sum(c["amount"] for c in self.cards)

    @property
    def total(self) -> int:
        return self.items_total + self.products_total + self.cards_total

    def validate(self, employees: dict, products: dict):
        """employees: {id: Employee}, products: {id: Product}。不通过抛 ValidationError。"""
        errs = []
        if not str(self.ticket_no).strip():
            errs.append("请填写单号")
        if not self.biz_date:
            errs.append("请填写日期")
        if not (self.items or self.products or self.cards):
            errs.append("单子是空的：至少要有一个项目、产品或售卡/续卡")

        def emp(eid, what):
            e = employees.get(eid)
            if e is None:
                errs.append(f"{what}：员工不存在")
            return e

        for i in self.items:
            if i["category"] not in CATEGORIES:
                errs.append("项目类型不对")
            if i["amount"] < 0:
                errs.append("项目金额不能是负数")

        for c in self.credits:
            emp(c["employee_id"], "业绩分配")
            if c["category"] not in CATEGORIES:
                errs.append("业绩分配的项目类型不对")
            if c["amount"] < 0:
                errs.append("业绩不能是负数")
        if self.items and not self.credits:
            errs.append("有项目但没有填是谁做的")

        if self.head_category or self.head_employee_id:
            e = emp(self.head_employee_id, "人数记给")
            if e is not None and not e.counts_heads:
                errs.append("人数只能记给理发师")
            if self.head_category not in CATEGORIES:
                errs.append("请选择人数记在哪一项")
            elif self.head_category not in {i["category"] for i in self.items}:
                errs.append("人数记的项目不在这张单子的项目里")

        for p in self.products:
            if p["product_id"] not in products:
                errs.append("产品不存在")
            if p["qty"] <= 0:
                errs.append("产品数量要大于 0")
            if p["amount"] < 0:
                errs.append("产品金额不能是负数")
            emp(p["main_employee_id"], "产品 主")
            if p.get("sub_employee_id"):
                emp(p["sub_employee_id"], "产品 副")
                if p["sub_employee_id"] == p["main_employee_id"]:
                    errs.append("产品的主和副不能是同一个人")

        for c in self.cards:
            if c["kind"] not in CARD_KINDS:
                errs.append("卡的类型不对")
            if c["amount"] <= 0:
                errs.append("售卡/续卡金额要大于 0")
            if not c.get("staff"):
                errs.append("售卡/续卡要选是谁卖的")
            for eid in c.get("staff", []):
                emp(eid, "售卡/续卡")

        if self.pay_card < 0 or self.pay_cash < 0:
            errs.append("划卡、现金不能是负数")
        if self.pay_card + self.pay_cash != self.total:
            errs.append(f"划卡 + 现金 = {(self.pay_card + self.pay_cash) / 100:g} 元，"
                        f"但单子合计 = {self.total / 100:g} 元，两个要相等")
        if errs:
            # 去重，保持顺序
            raise ValidationError("；".join(dict.fromkeys(errs)))
