"""数据库读写。所有写操作在一个事务里完成。"""
from __future__ import annotations

import json
import sqlite3
from bisect import bisect_right
from typing import Optional

from .db import now_str
from .models import (EMPLOYEE_CLASSES, Employee, Product, RateSet, Ticket, ValidationError,
                     employee_from_row)


# =========================================================================== 员工
def list_employees(db, include_inactive=True) -> list[Employee]:
    sql = "SELECT * FROM employees"
    if not include_inactive:
        sql += " WHERE active = 1"
    sql += " ORDER BY role DESC, active DESC, id"
    return [employee_from_row(r) for r in db.execute(sql)]


def employees_by_id(db) -> dict[int, Employee]:
    return {e.id: e for e in list_employees(db)}


def get_employee(db, eid: int) -> Optional[Employee]:
    r = db.execute("SELECT * FROM employees WHERE id = ?", (eid,)).fetchone()
    return employee_from_row(r) if r else None


def current_rates(db, eid: int) -> Optional[RateSet]:
    r = db.execute("SELECT * FROM employee_rates WHERE employee_id = ? "
                   "ORDER BY effective_from DESC, id DESC LIMIT 1", (eid,)).fetchone()
    return RateSet.from_row(r) if r else None


def rate_history(db, eid: int) -> list[RateSet]:
    rows = db.execute("SELECT * FROM employee_rates WHERE employee_id = ? "
                      "ORDER BY effective_from, id", (eid,)).fetchall()
    return [RateSet.from_row(r) for r in rows]


class RateBook:
    """按时间查某人某一刻生效的比例。"""

    def __init__(self, db):
        self._hist: dict[int, list[RateSet]] = {}
        for r in db.execute("SELECT * FROM employee_rates ORDER BY employee_id, effective_from, id"):
            self._hist.setdefault(r["employee_id"], []).append(RateSet.from_row(r))
        self._keys = {eid: [h.effective_from for h in hs] for eid, hs in self._hist.items()}

    def at(self, eid: int, when: str) -> RateSet:
        hs = self._hist[eid]
        i = bisect_right(self._keys[eid], when) - 1
        # 单子录入时间早于第一套比例（理论上不会发生）时，用第一套
        return hs[max(i, 0)]


def _insert_rates(db, eid: int, rates: RateSet, when: str):
    db.execute(
        "INSERT INTO employee_rates (employee_id, effective_from, labor_rate, labor_cost_rate, "
        "card_new_rate, card_renew_rate, product_main_rate, product_sub_rate, product_cost_rate, tiers) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (eid, when, rates.labor_rate, rates.labor_cost_rate, rates.card_new_rate,
         rates.card_renew_rate, rates.product_main_rate, rates.product_sub_rate,
         rates.product_cost_rate, json.dumps(rates.tiers)))


def _parse_rates(data: dict, fallback: RateSet) -> RateSet:
    src = data.get("rates") or {}
    vals = {}
    for k in RateSet.FIELDS:
        v = src.get(k, getattr(fallback, k))
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise ValidationError(f"比例 {k} 不是数字")
        if not 0 <= v <= 1:
            raise ValidationError("比例要在 0 到 1 之间（例如 40% 填 0.4）")
        vals[k] = v
    tiers = src.get("tiers", fallback.tiers)
    try:
        tiers = sorted([[int(t), float(r)] for t, r in tiers])
    except (TypeError, ValueError):
        raise ValidationError("阶梯格式不对")
    return RateSet(**vals, tiers=tiers)


def _validate_employee_fields(data: dict, role: str) -> dict:
    name = (data.get("name") or "").strip()
    if not name:
        raise ValidationError("请填写名字")
    pay_mode = data.get("pay_mode", "commission")
    if pay_mode not in ("commission", "fixed", "guarantee"):
        raise ValidationError("工资方式不对")
    client_type = data.get("client_type") if role == "stylist" else None
    if role == "stylist" and client_type not in ("shop", "own"):
        raise ValidationError("理发师要选：店里客人 还是 自己客人")
    fixed = int(data.get("fixed_salary") or 0)
    guarantee = int(data.get("guarantee_amount") or 0)
    if pay_mode == "fixed" and fixed <= 0:
        raise ValidationError("固定工资要大于 0")
    if pay_mode == "guarantee" and guarantee <= 0:
        raise ValidationError("保底金额要大于 0")
    return dict(name=name, pay_mode=pay_mode, client_type=client_type,
                fixed_salary=fixed, guarantee_amount=guarantee)


def create_employee(db, data: dict) -> int:
    role = data.get("role")
    if role not in EMPLOYEE_CLASSES:
        raise ValidationError("请先选择：理发师 还是 助理")
    f = _validate_employee_fields(data, role)
    defaults = EMPLOYEE_CLASSES[role].default_rates(f["client_type"])
    rates = _parse_rates(data, defaults)
    when = now_str()
    cur = db.execute(
        "INSERT INTO employees (name, role, client_type, pay_mode, fixed_salary, guarantee_amount, "
        "active, created_at) VALUES (?,?,?,?,?,?,1,?)",
        (f["name"], role, f["client_type"], f["pay_mode"], f["fixed_salary"],
         f["guarantee_amount"], when))
    eid = cur.lastrowid
    # 第一套比例从很早就生效，保证补录的旧单子也能算
    _insert_rates(db, eid, rates, "0000-01-01T00:00:00")
    db.commit()
    return eid


def update_employee(db, eid: int, data: dict):
    e = get_employee(db, eid)
    if e is None:
        raise ValidationError("员工不存在")
    f = _validate_employee_fields({**e.to_dict(), **data}, e.role)
    active = int(bool(data.get("active", e.active)))
    db.execute("UPDATE employees SET name=?, client_type=?, pay_mode=?, fixed_salary=?, "
               "guarantee_amount=?, active=? WHERE id=?",
               (f["name"], f["client_type"], f["pay_mode"], f["fixed_salary"],
                f["guarantee_amount"], active, eid))
    if "rates" in data:
        cur = current_rates(db, eid)
        new = _parse_rates(data, cur)
        if not new.same_as(cur):
            # 只对「从现在起录入」的单子生效
            _insert_rates(db, eid, new, now_str())
    db.commit()


# =========================================================================== 产品
def list_products(db, include_inactive=True) -> list[Product]:
    sql = "SELECT * FROM products"
    if not include_inactive:
        sql += " WHERE active = 1"
    return [Product.from_row(r) for r in db.execute(sql + " ORDER BY active DESC, name")]


def products_by_id(db) -> dict[int, Product]:
    return {p.id: p for p in list_products(db)}


def create_product(db, data: dict) -> int:
    name = (data.get("name") or "").strip()
    if not name:
        raise ValidationError("请填写产品名字")
    cost, price, stock = (int(data.get(k) or 0) for k in ("cost_price", "sale_price", "stock"))
    if cost < 0 or price < 0:
        raise ValidationError("价格不能是负数")
    when = now_str()
    cur = db.execute("INSERT INTO products (name, cost_price, sale_price, stock, active, created_at) "
                     "VALUES (?,?,?,0,1,?)", (name, cost, price, when))
    pid = cur.lastrowid
    if stock:
        _stock_change(db, pid, stock, "purchase", unit_cost=cost, note="初始库存")
    db.commit()
    return pid


def update_product(db, pid: int, data: dict):
    r = db.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
    if r is None:
        raise ValidationError("产品不存在")
    p = Product.from_row(r)
    name = (data.get("name", p.name) or "").strip()
    if not name:
        raise ValidationError("请填写产品名字")
    db.execute("UPDATE products SET name=?, cost_price=?, sale_price=?, active=? WHERE id=?",
               (name, int(data.get("cost_price", p.cost_price)),
                int(data.get("sale_price", p.sale_price)),
                int(bool(data.get("active", p.active))), pid))
    db.commit()


def _stock_change(db, pid, change, reason, ticket_id=None, unit_cost=None, note=None):
    db.execute("UPDATE products SET stock = stock + ? WHERE id = ?", (change, pid))
    db.execute("INSERT INTO stock_logs (product_id, change, reason, ticket_id, unit_cost, note, "
               "created_at) VALUES (?,?,?,?,?,?,?)",
               (pid, change, reason, ticket_id, unit_cost, note, now_str()))


def stock_in(db, pid: int, data: dict):
    """进货（正数）或手动调整（可正可负）。进货时可以顺便更新进价。"""
    if db.execute("SELECT 1 FROM products WHERE id=?", (pid,)).fetchone() is None:
        raise ValidationError("产品不存在")
    qty = int(data.get("qty") or 0)
    if qty == 0:
        raise ValidationError("数量不能是 0")
    reason = data.get("reason", "purchase")
    if reason not in ("purchase", "adjust"):
        raise ValidationError("类型不对")
    if reason == "purchase" and qty < 0:
        raise ValidationError("进货数量要大于 0")
    unit_cost = data.get("unit_cost")
    unit_cost = int(unit_cost) if unit_cost not in (None, "") else None
    if reason == "purchase" and unit_cost is not None:
        db.execute("UPDATE products SET cost_price=? WHERE id=?", (unit_cost, pid))
    _stock_change(db, pid, qty, reason, unit_cost=unit_cost, note=data.get("note"))
    db.commit()


def stock_logs(db, pid: int) -> list[dict]:
    rows = db.execute("SELECT l.*, t.ticket_no FROM stock_logs l LEFT JOIN tickets t "
                      "ON t.id = l.ticket_id WHERE product_id=? ORDER BY l.id DESC LIMIT 200",
                      (pid,))
    return [dict(r) for r in rows]


# =========================================================================== 单子
def ticket_from_payload(data: dict) -> Ticket:
    def i(v):
        try:
            return int(v or 0)
        except (TypeError, ValueError):
            raise ValidationError("金额格式不对")

    def opt(v):
        return int(v) if v not in (None, "", 0, "0") else None

    try:
        return Ticket(
            ticket_no=str(data.get("ticket_no") or "").strip(),
            biz_date=data.get("biz_date") or "",
            items=[{"category": x["category"], "amount": i(x["amount"])}
                   for x in data.get("items", [])],
            credits=[{"employee_id": int(x["employee_id"]), "category": x["category"],
                      "amount": i(x["amount"])}
                     for x in data.get("credits", []) if i(x.get("amount")) > 0],
            products=[{"product_id": int(x["product_id"]), "qty": i(x.get("qty", 1)),
                       "amount": i(x["amount"]), "main_employee_id": int(x["main_employee_id"]),
                       "sub_employee_id": opt(x.get("sub_employee_id"))}
                      for x in data.get("products", [])],
            cards=[{"kind": x["kind"], "amount": i(x["amount"]),
                    "staff": sorted({int(s) for s in x.get("staff", [])})}
                   for x in data.get("cards", [])],
            pay_card=i(data.get("pay_card")),
            pay_cash=i(data.get("pay_cash")),
            head_employee_id=opt(data.get("head_employee_id")),
            head_category=data.get("head_category") or None,
            is_regular=bool(data.get("is_regular")),
            gender=data.get("gender") or None,
            note=data.get("note") or "",
        )
    except (KeyError, TypeError, ValueError) as ex:
        raise ValidationError(f"单子内容不完整：{ex}")


def _write_ticket_children(db, tid: int, t: Ticket):
    for x in t.items:
        db.execute("INSERT INTO ticket_items (ticket_id, category, amount) VALUES (?,?,?)",
                   (tid, x["category"], x["amount"]))
    for x in t.credits:
        db.execute("INSERT INTO ticket_credits (ticket_id, employee_id, category, amount) "
                   "VALUES (?,?,?,?)", (tid, x["employee_id"], x["category"], x["amount"]))
    for x in t.products:
        db.execute("INSERT INTO ticket_products (ticket_id, product_id, qty, amount, "
                   "main_employee_id, sub_employee_id) VALUES (?,?,?,?,?,?)",
                   (tid, x["product_id"], x["qty"], x["amount"], x["main_employee_id"],
                    x["sub_employee_id"]))
        _stock_change(db, x["product_id"], -x["qty"], "sale", ticket_id=tid)
    for x in t.cards:
        cid = db.execute("INSERT INTO ticket_cards (ticket_id, kind, amount) VALUES (?,?,?)",
                         (tid, x["kind"], x["amount"])).lastrowid
        for eid in x["staff"]:
            db.execute("INSERT INTO ticket_card_staff (card_id, employee_id) VALUES (?,?)",
                       (cid, eid))


def _revert_ticket_children(db, tid: int):
    for r in db.execute("SELECT product_id, qty FROM ticket_products WHERE ticket_id=?",
                        (tid,)).fetchall():
        _stock_change(db, r["product_id"], r["qty"], "sale_revert", ticket_id=tid)
    for table in ("ticket_items", "ticket_credits", "ticket_products", "ticket_cards"):
        db.execute(f"DELETE FROM {table} WHERE ticket_id=?", (tid,))


def _stock_warnings(db, t: Ticket) -> list[str]:
    warns = []
    for pid in {p["product_id"] for p in t.products}:
        r = db.execute("SELECT name, stock FROM products WHERE id=?", (pid,)).fetchone()
        if r and r["stock"] < 0:
            warns.append(f"「{r['name']}」库存不够了，现在是 {r['stock']}")
    return warns


def save_ticket(db, data: dict, tid: Optional[int] = None) -> tuple[int, list[str]]:
    """新建（tid=None）或修改单子。返回 (id, 提醒列表)。"""
    t = ticket_from_payload(data)
    t.validate(employees_by_id(db), products_by_id(db))
    when = now_str()
    try:
        if tid is None:
            tid = db.execute(
                "INSERT INTO tickets (ticket_no, biz_date, created_at, updated_at, head_employee_id, "
                "head_category, is_regular, gender, pay_card, pay_cash, note) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (t.ticket_no, t.biz_date, when, when, t.head_employee_id, t.head_category,
                 int(t.is_regular), t.gender, t.pay_card, t.pay_cash, t.note)).lastrowid
        else:
            if db.execute("SELECT 1 FROM tickets WHERE id=?", (tid,)).fetchone() is None:
                raise ValidationError("单子不存在")
            _revert_ticket_children(db, tid)
            # 录入时间 created_at 不变：阶梯顺序和提成比例都按原来的
            db.execute(
                "UPDATE tickets SET ticket_no=?, biz_date=?, updated_at=?, head_employee_id=?, "
                "head_category=?, is_regular=?, gender=?, pay_card=?, pay_cash=?, note=? WHERE id=?",
                (t.ticket_no, t.biz_date, when, t.head_employee_id, t.head_category,
                 int(t.is_regular), t.gender, t.pay_card, t.pay_cash, t.note, tid))
        _write_ticket_children(db, tid, t)
        warns = _stock_warnings(db, t)
        db.commit()
    except sqlite3.IntegrityError as ex:
        db.rollback()
        if "ticket_no" in str(ex):
            raise ValidationError(f"单号 {t.ticket_no} 已经录过了")
        raise
    except Exception:
        db.rollback()
        raise
    return tid, warns


def delete_ticket(db, tid: int):
    if db.execute("SELECT 1 FROM tickets WHERE id=?", (tid,)).fetchone() is None:
        raise ValidationError("单子不存在")
    _revert_ticket_children(db, tid)
    db.execute("DELETE FROM tickets WHERE id=?", (tid,))
    db.commit()


def load_tickets(db, date_from: str, date_to: str, ticket_no: str = "") -> list[Ticket]:
    """读出日期范围内的完整单子（含明细）。"""
    sql = "SELECT * FROM tickets WHERE biz_date BETWEEN ? AND ?"
    args = [date_from, date_to]
    if ticket_no:
        sql += " AND ticket_no LIKE ?"
        args.append(f"%{ticket_no}%")
    rows = db.execute(sql + " ORDER BY created_at, id", args).fetchall()
    if not rows:
        return []
    ids = [r["id"] for r in rows]
    marks = ",".join("?" * len(ids))
    tickets = {}
    for r in rows:
        d = dict(r)
        tickets[d["id"]] = Ticket(
            id=d["id"], ticket_no=d["ticket_no"], biz_date=d["biz_date"],
            created_at=d["created_at"], updated_at=d["updated_at"],
            head_employee_id=d["head_employee_id"], head_category=d["head_category"],
            is_regular=bool(d["is_regular"]), gender=d["gender"],
            pay_card=d["pay_card"], pay_cash=d["pay_cash"], note=d["note"] or "")
    for r in db.execute(f"SELECT * FROM ticket_items WHERE ticket_id IN ({marks}) ORDER BY id", ids):
        tickets[r["ticket_id"]].items.append({"category": r["category"], "amount": r["amount"]})
    for r in db.execute(f"SELECT * FROM ticket_credits WHERE ticket_id IN ({marks}) ORDER BY id", ids):
        tickets[r["ticket_id"]].credits.append(
            {"employee_id": r["employee_id"], "category": r["category"], "amount": r["amount"]})
    for r in db.execute(f"SELECT * FROM ticket_products WHERE ticket_id IN ({marks}) ORDER BY id", ids):
        tickets[r["ticket_id"]].products.append(
            {"product_id": r["product_id"], "qty": r["qty"], "amount": r["amount"],
             "main_employee_id": r["main_employee_id"], "sub_employee_id": r["sub_employee_id"]})
    cards = {}
    for r in db.execute(f"SELECT * FROM ticket_cards WHERE ticket_id IN ({marks}) ORDER BY id", ids):
        c = {"kind": r["kind"], "amount": r["amount"], "staff": []}
        cards[r["id"]] = c
        tickets[r["ticket_id"]].cards.append(c)
    if cards:
        cmarks = ",".join("?" * len(cards))
        for r in db.execute(f"SELECT * FROM ticket_card_staff WHERE card_id IN ({cmarks})",
                            list(cards)):
            cards[r["card_id"]]["staff"].append(r["employee_id"])
    return list(tickets.values())


def get_ticket(db, tid: int) -> Optional[Ticket]:
    r = db.execute("SELECT biz_date FROM tickets WHERE id=?", (tid,)).fetchone()
    if r is None:
        return None
    for t in load_tickets(db, r["biz_date"], r["biz_date"]):
        if t.id == tid:
            return t
    return None
