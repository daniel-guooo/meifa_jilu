"""业绩与提成计算引擎（纯计算，不碰数据库）。

核心思路：把每张单子拆成「每个员工在这张单子上的一笔」（Entry），
再按月、按录入时间顺序累加，算阶梯奖励。

一笔里计入阶梯累计的业绩 = 剪烫染洗业绩 + 产品(作为主) + 售卡续卡(分到的份额)。
阶梯奖励 = 这一笔的「扣成本后业绩」 × (这一笔之前累计已达到的档位比例)。
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from .models import CATEGORIES, Employee, Ticket


@dataclass
class Entry:
    """某员工在某张单子上的一笔。金额单位：分。"""
    employee_id: int
    ticket_id: int
    ticket_no: str
    biz_date: str
    created_at: str
    labor: dict = field(default_factory=lambda: {c: 0 for c in CATEGORIES})
    heads: dict = field(default_factory=lambda: {c: 0 for c in CATEGORIES})
    regular: int = 0
    male: int = 0
    female: int = 0
    product_main: int = 0
    product_sub: int = 0
    card_new: float = 0.0       # 分到的份额
    card_renew: float = 0.0
    # 提成（分，float）
    labor_comm: float = 0.0
    product_comm: float = 0.0
    card_comm: float = 0.0
    tier_comm: float = 0.0
    tier_base: float = 0.0      # 可拿阶梯奖励的「扣成本后业绩」
    tier_rate: float = 0.0
    cumulative_before: int = 0

    @property
    def labor_total(self) -> int:
        return sum(self.labor.values())

    @property
    def tier_amount(self) -> float:
        """计入阶梯累计的业绩。"""
        return self.labor_total + self.product_main + self.card_new + self.card_renew


def build_entries(tickets: list[Ticket], employees: dict[int, Employee], ratebook) -> list[Entry]:
    entries: dict[tuple, Entry] = {}

    def get(eid: int, t: Ticket) -> Entry:
        key = (eid, t.id)
        if key not in entries:
            entries[key] = Entry(eid, t.id, t.ticket_no, t.biz_date, t.created_at)
        return entries[key]

    for t in sorted(tickets, key=lambda x: (x.created_at, x.id)):
        for c in t.credits:
            e = employees[c["employee_id"]]
            en = get(e.id, t)
            en.labor[c["category"]] += c["amount"]
        if t.head_employee_id and t.head_category:
            en = get(t.head_employee_id, t)
            en.heads[t.head_category] += 1
            en.regular += int(t.is_regular)
            en.male += int(t.gender == "M")
            en.female += int(t.gender == "F")
        for p in t.products:
            get(p["main_employee_id"], t).product_main += p["amount"]
            if p.get("sub_employee_id"):
                get(p["sub_employee_id"], t).product_sub += p["amount"]
        for c in t.cards:
            # 理发师之间平分，助理之间平分
            by_role = defaultdict(list)
            for eid in c["staff"]:
                by_role[employees[eid].role].append(eid)
            for ids in by_role.values():
                share = c["amount"] / len(ids)
                for eid in ids:
                    en = get(eid, t)
                    if c["kind"] == "new":
                        en.card_new += share
                    else:
                        en.card_renew += share

    # 提成
    for en in entries.values():
        emp = employees[en.employee_id]
        if not emp.earns_commission:
            continue
        rates = ratebook.at(emp.id, en.created_at)
        en.labor_comm = emp.labor_commission(en.labor_total, rates)
        en.product_comm = (emp.product_commission(en.product_main, rates, as_main=True)
                           + emp.product_commission(en.product_sub, rates, as_main=False))
        en.card_comm = (emp.card_commission("new", en.card_new, rates)
                        + emp.card_commission("renew", en.card_renew, rates))
        en.tier_base = (emp.labor_tier_base(en.labor_total, rates)
                        + emp.product_tier_base(en.product_main, rates)
                        + en.card_new + en.card_renew)

    # 阶梯：每人每月单独累计，按录入时间先后
    by_emp_month = defaultdict(list)
    for en in entries.values():
        by_emp_month[(en.employee_id, en.biz_date[:7])].append(en)
    for (eid, _m), ens in by_emp_month.items():
        emp = employees[eid]
        ens.sort(key=lambda x: (x.created_at, x.ticket_id))
        cum = 0.0
        for en in ens:
            en.cumulative_before = int(round(cum))
            if emp.earns_commission:
                rates = ratebook.at(eid, en.created_at)
                en.tier_rate = emp.tier_bonus_rate(en.cumulative_before, rates)
                en.tier_comm = en.tier_base * en.tier_rate
            cum += en.tier_amount

    return sorted(entries.values(), key=lambda x: (x.created_at, x.ticket_id, x.employee_id))


# --------------------------------------------------------------------------- 汇总
def _blank_person():
    return {
        "labor": {c: 0 for c in CATEGORIES}, "heads": {c: 0 for c in CATEGORIES},
        "labor_total": 0, "head_total": 0, "regular": 0, "male": 0, "female": 0,
        "product_main": 0, "product_sub": 0, "card_new": 0.0, "card_renew": 0.0,
        "labor_comm": 0.0, "product_comm": 0.0, "card_comm": 0.0, "tier_comm": 0.0,
        "tickets": 0,
    }


def summarize_people(entries: list[Entry], employees: dict[int, Employee],
                     date_from: str, date_to: str) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for en in entries:
        if not (date_from <= en.biz_date <= date_to):
            continue
        p = out.setdefault(en.employee_id, _blank_person())
        for c in CATEGORIES:
            p["labor"][c] += en.labor[c]
            p["heads"][c] += en.heads[c]
        p["labor_total"] += en.labor_total
        p["head_total"] += sum(en.heads.values())
        for k in ("regular", "male", "female", "product_main", "product_sub", "card_new",
                  "card_renew", "labor_comm", "product_comm", "card_comm", "tier_comm"):
            p[k] += getattr(en, k)
        p["tickets"] += 1
    for eid, p in out.items():
        p["performance"] = p["labor_total"] + p["product_main"]   # 总业绩（不含卡）
        p["all_performance"] = p["performance"] + p["card_new"] + p["card_renew"]  # 阶梯口径
        p["commission_total"] = (p["labor_comm"] + p["product_comm"] + p["card_comm"]
                                 + p["tier_comm"])
        ph = p["heads"]
        p["perm_dye_rate"] = ((ph["perm"] + ph["dye"]) / p["head_total"]) if p["head_total"] else 0
    return out


def summarize_store(tickets: list[Ticket], date_from: str, date_to: str) -> dict:
    s = {"labor": {c: 0 for c in CATEGORIES}, "heads": {c: 0 for c in CATEGORIES},
         "labor_total": 0, "product": 0, "card_new": 0, "card_renew": 0,
         "pay_card": 0, "pay_cash": 0, "tickets": 0, "head_total": 0,
         "regular": 0, "male": 0, "female": 0}
    for t in tickets:
        if not (date_from <= t.biz_date <= date_to):
            continue
        s["tickets"] += 1
        for i in t.items:
            s["labor"][i["category"]] += i["amount"]
            s["labor_total"] += i["amount"]
        s["product"] += t.products_total
        for c in t.cards:
            s["card_" + c["kind"]] += c["amount"]
        s["pay_card"] += t.pay_card
        s["pay_cash"] += t.pay_cash
        if t.head_category:
            s["heads"][t.head_category] += 1
            s["head_total"] += 1
            s["regular"] += int(t.is_regular)
            s["male"] += int(t.gender == "M")
            s["female"] += int(t.gender == "F")
    s["performance"] = s["labor_total"] + s["product"]
    s["income"] = s["pay_card"] + s["pay_cash"]
    return s


# --------------------------------------------------------------------------- 日期工具
def month_range(ym: str) -> tuple[str, str]:
    y, m = map(int, ym.split("-"))
    first = date(y, m, 1)
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return first.isoformat(), (nxt - timedelta(days=1)).isoformat()


def period_range(period: str, day: str) -> tuple[str, str]:
    d = date.fromisoformat(day)
    if period == "day":
        return day, day
    if period == "week":   # 周一到周日
        start = d - timedelta(days=d.weekday())
        return start.isoformat(), (start + timedelta(days=6)).isoformat()
    if period == "month":
        return month_range(day[:7])
    raise ValueError("period")


def calc_window(date_from: str) -> str:
    """阶梯按月累计，所以计算要从「起始日所在月的 1 号」开始读单子。"""
    return date_from[:8] + "01"
