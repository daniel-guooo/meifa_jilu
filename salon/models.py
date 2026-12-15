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
    """错误：不让保存。"""


class NeedConfirm(Exception):
    """提醒：前台点「确定」后才保存。"""

    def __init__(self, messages: list):
        super().__init__("；".join(messages))
        self.messages = messages


BIG_AMOUNT = 1_000_000   # 单项超过 1 万元（分）提醒确认


def yuan(cents) -> str:
    return f"{cents / 100:g}"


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
    is_regular: Optional[bool] = None   # None = 没选
    gender: Optional[str] = None
    note: str = ""
    # 开单页上选了哪些理发师 / 助理（用来检查「选了人但没填金额」）
    stylist_ids: list = field(default_factory=list)
    assistant_ids: list = field(default_factory=list)
    id: Optional[int] = None
    created_at: str = ""
    updated_at: str = ""
    deleted_at: Optional[str] = None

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

    def validate(self, employees: dict, products: dict, today: str) -> list:
        """检查单子。

        有错误 -> 抛 ValidationError（不让保存）；
        没错误 -> 返回需要前台确认的提醒列表（可能为空）。
        """
        errs = []

        def emp(eid, what):
            e = employees.get(eid)
            if e is None:
                errs.append(f"{what}：员工不存在")
            return e

        # ---- 任何单子都必填 ----
        if not str(self.ticket_no).strip():
            errs.append("请填写单号")
        if not self.biz_date:
            errs.append("请填写日期")
        elif self.biz_date > today:
            errs.append("日期不能是未来的日期")
        if not (self.items or self.products or self.cards):
            errs.append("单子是空的：至少要有一个项目、产品或售卡/续卡")
        if self.pay_card < 0 or self.pay_cash < 0:
            errs.append("划卡、现金不能是负数")
        if self.pay_card + self.pay_cash != self.total:
            errs.append(f"划卡 + 现金 = {yuan(self.pay_card + self.pay_cash)} 元，"
                        f"但单子合计 = {yuan(self.total)} 元，两个要相等")

        # ---- 选了哪些人 ----
        picked = self.stylist_ids + self.assistant_ids
        if len(picked) != len(set(picked)):
            errs.append("同一个员工在这张单子里出现了两次")
        for eid in self.stylist_ids:
            e = emp(eid, "理发师")
            if e is not None and e.role != "stylist":
                errs.append(f"「{e.name}」不是理发师")
        for eid in self.assistant_ids:
            e = emp(eid, "助理")
            if e is not None and e.role != "assistant":
                errs.append(f"「{e.name}」不是助理")
        credited = {c["employee_id"] for c in self.credits}
        for eid in picked:
            e = employees.get(eid)
            if e is not None and eid not in credited:
                errs.append(f"选了「{e.name}」但没有填他做了什么")
        for c in self.credits:
            e = emp(c["employee_id"], "业绩")
            if e is not None and picked and c["employee_id"] not in picked:
                errs.append(f"「{e.name}」没有在理发师/助理里")

        # ---- 服务项目 ----
        item_cats = {i["category"] for i in self.items}
        cat_total = {c: sum(i["amount"] for i in self.items if i["category"] == c) for c in CATEGORIES}
        for i in self.items:
            if i["category"] not in CATEGORIES:
                errs.append("项目类型不对")
            elif i["amount"] <= 0:
                errs.append(f"{CATEGORY_NAMES[i['category']]}的金额要大于 0")
        person_cat = {}
        for c in self.credits:
            if c["category"] not in CATEGORIES:
                errs.append("业绩的项目类型不对")
                continue
            if c["amount"] < 0:
                errs.append("业绩不能是负数")
            if c["category"] not in item_cats:
                errs.append(f"填了{CATEGORY_NAMES[c['category']]}的业绩，但项目里没有{CATEGORY_NAMES[c['category']]}")
            key = (c["employee_id"], c["category"])
            person_cat[key] = person_cat.get(key, 0) + c["amount"]
        for (eid, cat), amt in person_cat.items():
            if cat in item_cats and amt > cat_total[cat] and eid in employees:
                errs.append(f"「{employees[eid].name}」的{CATEGORY_NAMES[cat]}填了 {yuan(amt)}，"
                            f"超过了这一项的实收 {yuan(cat_total[cat])}")

        stylist_credit_cats = {c["category"] for c in self.credits if c["amount"] > 0
                               and employees.get(c["employee_id"]) is not None
                               and employees[c["employee_id"]].role == "stylist"}
        if self.items:
            if self.is_regular is None:
                errs.append("请选择 新客 还是 熟客")
            if self.gender not in ("M", "F"):
                errs.append("请选择 男 还是 女")
            if not stylist_credit_cats:
                errs.append("请选择理发师并填写他做的项目")
            for cat in sorted(item_cats & set(CATEGORIES), key=CATEGORIES.index):
                if stylist_credit_cats and cat not in stylist_credit_cats:
                    errs.append(f"{CATEGORY_NAMES[cat]}没有理发师认领")
            if not self.head_employee_id or not self.head_category:
                errs.append("请选择人数记给哪个理发师、记在哪一项")
            else:
                e = emp(self.head_employee_id, "人数记给")
                if e is not None and not e.counts_heads:
                    errs.append("人数只能记给理发师")
                elif e is not None and self.head_employee_id not in credited:
                    errs.append("人数记给的理发师不在这张单子上")
                if self.head_category not in item_cats:
                    errs.append("人数记的项目不在这张单子的项目里")
        elif self.head_employee_id or self.head_category:
            errs.append("没有服务项目，不能记人数")

        # ---- 产品 ----
        for p in self.products:
            if p["product_id"] not in products:
                errs.append("请选择产品")
            if p["qty"] <= 0:
                errs.append("产品数量要大于 0")
            if p["amount"] < 0:
                errs.append("产品金额不能是负数")
            if not p.get("main_employee_id"):
                errs.append("产品要选「主」是谁")
            else:
                emp(p["main_employee_id"], "产品 主")
            if p.get("sub_employee_id"):
                emp(p["sub_employee_id"], "产品 副")
                if p["sub_employee_id"] == p["main_employee_id"]:
                    errs.append("产品的主和副不能是同一个人")

        # ---- 售卡 / 续卡 ----
        for c in self.cards:
            if c["kind"] not in CARD_KINDS:
                errs.append("卡的类型不对")
            if c["amount"] <= 0:
                errs.append("售卡/续卡金额要大于 0")
            if not c.get("staff"):
                errs.append("售卡/续卡要勾选是谁卖的")
            for eid in c.get("staff", []):
                emp(eid, "售卡/续卡")

        if errs:
            raise ValidationError("；".join(dict.fromkeys(errs)))

        # ---- 提醒（不拦截，前台确认即可） ----
        warns = []
        if self.items and not any(
                employees[c["employee_id"]].role == "assistant" for c in self.credits):
            warns.append("这张单子没有助理")
        for cat in sorted(item_cats & set(CATEGORIES), key=CATEGORIES.index):
            got = sum(c["amount"] for c in self.credits if c["category"] == cat
                      and employees[c["employee_id"]].role == "stylist")
            if 0 < got < cat_total[cat]:
                warns.append(f"{CATEGORY_NAMES[cat]}实收 {yuan(cat_total[cat])}，"
                             f"理发师一共只记了 {yuan(got)}")
        for i in self.items:
            if i["amount"] > BIG_AMOUNT:
                warns.append(f"{CATEGORY_NAMES[i['category']]} {yuan(i['amount'])} 元，金额超过 1 万")
        for p in self.products:
            if p["amount"] > BIG_AMOUNT:
                name = products[p["product_id"]].name if p["product_id"] in products else "产品"
                warns.append(f"{name} {yuan(p['amount'])} 元，金额超过 1 万")
        return warns
