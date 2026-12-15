"""数据库读写。所有写操作在一个事务里完成。"""
from __future__ import annotations

import json
import sqlite3
from datetime import date
from bisect import bisect_right
from typing import Optional

from .db import now_str
from .models import (CARD_NAMES, CATEGORY_NAMES, EMPLOYEE_CLASSES, Employee, NeedConfirm, Product,
                     RateSet, Ticket, ValidationError, employee_from_row, yuan)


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


def _check_name_free(db, table: str, name: str, exclude_id=None, what="员工"):
    r = db.execute(f"SELECT 1 FROM {table} WHERE name=? AND active=1 AND id IS NOT ?",
                   (name, exclude_id)).fetchone()
    if r:
        raise ValidationError(f"已经有一个在用的{what}叫「{name}」了")


def create_employee(db, data: dict) -> int:
    role = data.get("role")
    if role not in EMPLOYEE_CLASSES:
        raise ValidationError("请先选择：理发师 还是 助理")
    f = _validate_employee_fields(data, role)
    _check_name_free(db, "employees", f["name"])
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
    if active:
        _check_name_free(db, "employees", f["name"], eid)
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
    if cost < 0:
        raise ValidationError("进价不能是负数")
    if price <= 0:
        raise ValidationError("请填写售价")
    _check_name_free(db, "products", name, what="产品")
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
    price = int(data.get("sale_price", p.sale_price) or 0)
    cost = int(data.get("cost_price", p.cost_price) or 0)
    if price <= 0:
        raise ValidationError("请填写售价")
    if cost < 0:
        raise ValidationError("进价不能是负数")
    active = bool(data.get("active", p.active))
    if active:
        _check_name_free(db, "products", name, pid, what="产品")
    db.execute("UPDATE products SET name=?, cost_price=?, sale_price=?, active=? WHERE id=?",
               (name, cost, price, int(active), pid))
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

    reg = data.get("is_regular")
    try:
        return Ticket(
            ticket_no=str(data.get("ticket_no") or "").strip(),
            biz_date=data.get("biz_date") or "",
            items=[{"category": x["category"], "amount": i(x["amount"])}
                   for x in data.get("items", [])],
            credits=[{"employee_id": int(x["employee_id"]), "category": x["category"],
                      "amount": i(x["amount"])}
                     for x in data.get("credits", []) if i(x.get("amount")) > 0],
            products=[{"product_id": opt(x.get("product_id")), "qty": i(x.get("qty", 1)),
                       "amount": i(x["amount"]), "main_employee_id": opt(x.get("main_employee_id")),
                       "sub_employee_id": opt(x.get("sub_employee_id"))}
                      for x in data.get("products", [])],
            cards=[{"kind": x["kind"], "amount": i(x["amount"]),
                    "staff": sorted({int(s) for s in x.get("staff", [])})}
                   for x in data.get("cards", [])],
            pay_card=i(data.get("pay_card")),
            pay_cash=i(data.get("pay_cash")),
            head_employee_id=opt(data.get("head_employee_id")),
            head_category=data.get("head_category") or None,
            is_regular=None if reg is None or reg == "" else bool(reg),
            gender=data.get("gender") or None,
            note=(data.get("note") or "").strip(),
            stylist_ids=[int(x) for x in data.get("stylist_ids") or []],
            assistant_ids=[int(x) for x in data.get("assistant_ids") or []],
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


def _revert_stock(db, tid: int):
    for r in db.execute("SELECT product_id, qty FROM ticket_products WHERE ticket_id=?",
                        (tid,)).fetchall():
        _stock_change(db, r["product_id"], r["qty"], "sale_revert", ticket_id=tid)


def _apply_stock(db, tid: int):
    for r in db.execute("SELECT product_id, qty FROM ticket_products WHERE ticket_id=?",
                        (tid,)).fetchall():
        _stock_change(db, r["product_id"], -r["qty"], "sale", ticket_id=tid)


def _delete_children(db, tid: int):
    for table in ("ticket_items", "ticket_credits", "ticket_products", "ticket_cards"):
        db.execute(f"DELETE FROM {table} WHERE ticket_id=?", (tid,))


def _stock_warnings(db, t: Ticket) -> list[str]:
    warns = []
    for pid in {p["product_id"] for p in t.products}:
        r = db.execute("SELECT name, stock FROM products WHERE id=?", (pid,)).fetchone()
        if r and r["stock"] < 0:
            warns.append(f"「{r['name']}」库存不够了，现在是 {r['stock']}")
    return warns


def _no_taken(db, ticket_no: str, exclude_id: Optional[int] = None) -> bool:
    r = db.execute("SELECT id FROM tickets WHERE ticket_no=? AND deleted_at IS NULL "
                   "AND id IS NOT ?", (ticket_no, exclude_id)).fetchone()
    return r is not None


# ---------------------------------------------------------------- 操作记录
def _log(db, tid: int, action: str, detail: str, user: Optional[str]):
    db.execute("INSERT INTO ticket_logs (ticket_id, action, detail, username, created_at) "
               "VALUES (?,?,?,?,?)", (tid, action, detail, user, now_str()))


def describe_ticket(t: Ticket, emps: dict, prods: dict) -> dict:
    """把单子拆成「一段一段的文字」，用来比较修改前后。"""
    name = lambda eid: emps[eid].name if eid in emps else f"#{eid}"
    pname = lambda pid: prods[pid].name if pid in prods else f"#{pid}"
    d = {
        "单号": t.ticket_no,
        "日期": t.biz_date,
        "新/熟": {None: "未选", True: "熟客", False: "新客"}[t.is_regular],
        "男/女": {"M": "男", "F": "女"}.get(t.gender, "未选"),
        "项目": "、".join(f"{CATEGORY_NAMES[i['category']]} {yuan(i['amount'])}" for i in t.items) or "无",
        "人数记给": (f"{name(t.head_employee_id)}·{CATEGORY_NAMES[t.head_category]}"
                   if t.head_employee_id and t.head_category else "无"),
        "产品": "、".join(
            f"{pname(p['product_id'])}×{p['qty']} {yuan(p['amount'])}（主 {name(p['main_employee_id'])}"
            + (f"，副 {name(p['sub_employee_id'])}" if p.get("sub_employee_id") else "") + "）"
            for p in t.products) or "无",
        "售卡/续卡": "、".join(
            f"{CARD_NAMES[c['kind']]} {yuan(c['amount'])}（{'、'.join(name(e) for e in c['staff'])}）"
            for c in t.cards) or "无",
        "划卡": yuan(t.pay_card),
        "现金": yuan(t.pay_cash),
        "备注": t.note or "无",
    }
    people = {}
    for c in t.credits:
        people.setdefault(c["employee_id"], []).append(
            f"{CATEGORY_NAMES[c['category']]} {yuan(c['amount'])}")
    for eid in sorted(people):
        d[f"员工 {name(eid)}"] = "、".join(people[eid])
    return d


def diff_ticket(old: Ticket, new: Ticket, emps: dict, prods: dict) -> str:
    a, b = describe_ticket(old, emps, prods), describe_ticket(new, emps, prods)
    lines = []
    for k in list(dict.fromkeys(list(a) + list(b))):
        va, vb = a.get(k, "无"), b.get(k, "无")
        if va != vb:
            lines.append(f"{k}：{va} → {vb}")
    return "\n".join(lines) or "没有改动内容"


def summary_ticket(t: Ticket, emps: dict, prods: dict) -> str:
    d = describe_ticket(t, emps, prods)
    return "\n".join(f"{k}：{v}" for k, v in d.items() if v not in ("无",))


def ticket_logs(db, tid: int) -> list[dict]:
    return [dict(r) for r in db.execute(
        "SELECT * FROM ticket_logs WHERE ticket_id=? ORDER BY id DESC", (tid,))]


# ---------------------------------------------------------------- 保存 / 删除 / 恢复
def save_ticket(db, data: dict, tid: Optional[int] = None,
                user: Optional[str] = None) -> tuple[int, list[str]]:
    """新建（tid=None）或修改单子。

    有错误抛 ValidationError；有提醒且没确认抛 NeedConfirm；
    成功返回 (id, 保存后的提醒，例如库存不够)。
    """
    t = ticket_from_payload(data)
    emps, prods = employees_by_id(db), products_by_id(db)
    old = None
    if tid is not None:
        old = get_ticket(db, tid)
        if old is None:
            raise ValidationError("单子不存在")
        if old.deleted_at:
            raise ValidationError("这张单子已经删除了，要先恢复才能改")
    confirms = t.validate(emps, prods, date.today().isoformat())
    if _no_taken(db, t.ticket_no, tid):
        raise ValidationError(f"单号 {t.ticket_no} 已经录过了")
    if confirms and not data.get("confirmed"):
        raise NeedConfirm(confirms)
    when = now_str()
    try:
        if tid is None:
            tid = db.execute(
                "INSERT INTO tickets (ticket_no, biz_date, created_at, updated_at, head_employee_id, "
                "head_category, is_regular, gender, pay_card, pay_cash, note) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (t.ticket_no, t.biz_date, when, when, t.head_employee_id, t.head_category,
                 int(bool(t.is_regular)), t.gender, t.pay_card, t.pay_cash, t.note)).lastrowid
            _write_ticket_children(db, tid, t)
            _log(db, tid, "create", summary_ticket(t, emps, prods), user)
        else:
            _revert_stock(db, tid)
            _delete_children(db, tid)
            # 录入时间 created_at 不变：阶梯顺序和提成比例都按原来的
            db.execute(
                "UPDATE tickets SET ticket_no=?, biz_date=?, updated_at=?, head_employee_id=?, "
                "head_category=?, is_regular=?, gender=?, pay_card=?, pay_cash=?, note=? WHERE id=?",
                (t.ticket_no, t.biz_date, when, t.head_employee_id, t.head_category,
                 int(bool(t.is_regular)), t.gender, t.pay_card, t.pay_cash, t.note, tid))
            _write_ticket_children(db, tid, t)
            _log(db, tid, "update", diff_ticket(old, t, emps, prods), user)
        warns = _stock_warnings(db, t)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return tid, warns


def delete_ticket(db, tid: int, user: Optional[str] = None, reason: str = ""):
    """软删除：单子还在数据库里，但不算业绩；卖出的产品退回库存。"""
    r = db.execute("SELECT deleted_at FROM tickets WHERE id=?", (tid,)).fetchone()
    if r is None:
        raise ValidationError("单子不存在")
    if r["deleted_at"]:
        raise ValidationError("这张单子已经删除过了")
    try:
        _revert_stock(db, tid)
        db.execute("UPDATE tickets SET deleted_at=? WHERE id=?", (now_str(), tid))
        _log(db, tid, "delete", reason.strip() or "", user)
        db.commit()
    except Exception:
        db.rollback()
        raise


def restore_ticket(db, tid: int, user: Optional[str] = None) -> list[str]:
    t = get_ticket(db, tid)
    if t is None:
        raise ValidationError("单子不存在")
    if not t.deleted_at:
        raise ValidationError("这张单子没有被删除")
    if _no_taken(db, t.ticket_no, tid):
        raise ValidationError(f"单号 {t.ticket_no} 已经被另一张单子用了，不能恢复")
    try:
        _apply_stock(db, tid)
        db.execute("UPDATE tickets SET deleted_at=NULL WHERE id=?", (tid,))
        _log(db, tid, "restore", "", user)
        warns = _stock_warnings(db, t)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return warns


# ---------------------------------------------------------------- 读取
def load_tickets(db, date_from: str, date_to: str, ticket_no: str = "",
                 deleted: bool = False, ids: Optional[list] = None) -> list[Ticket]:
    """读出完整单子（含明细）。默认只读没删除的；deleted=True 只读已删除的。"""
    if ids is not None:
        sql, args = f"SELECT * FROM tickets WHERE id IN ({','.join('?' * len(ids))})", list(ids)
    else:
        sql = "SELECT * FROM tickets WHERE biz_date BETWEEN ? AND ?"
        sql += " AND deleted_at IS NOT NULL" if deleted else " AND deleted_at IS NULL"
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
            pay_card=d["pay_card"], pay_cash=d["pay_cash"], note=d["note"] or "",
            deleted_at=d["deleted_at"])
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
    ts = load_tickets(db, "", "", ids=[tid])
    return ts[0] if ts else None
