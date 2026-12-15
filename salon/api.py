"""JSON 接口。金额进出都是「分」（整数），比例是小数。"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from datetime import date
from functools import wraps

from flask import Blueprint, jsonify, request, send_file, session
from werkzeug.security import check_password_hash, generate_password_hash

from . import calc, repo
from .db import get_db, now_str
from .models import Assistant, NeedConfirm, Stylist, ValidationError

bp = Blueprint("api", __name__, url_prefix="/api")


# --------------------------------------------------------------------------- 通用
@bp.errorhandler(ValidationError)
def _validation(ex):
    return jsonify(error=str(ex), errors=str(ex).split("；")), 400


@bp.errorhandler(NeedConfirm)
def _need_confirm(ex):
    # 409：有提醒，前台确认后带 confirmed=true 再提交一次
    return jsonify(need_confirm=ex.messages), 409


def user() -> str:
    return session.get("username") or ""


def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not session.get("uid"):
            return jsonify(error="请先登录"), 401
        return fn(*a, **kw)
    return wrapper


def body() -> dict:
    return request.get_json(silent=True) or {}


# --------------------------------------------------------------------------- 登录
_fails: dict[str, deque] = defaultdict(deque)   # 简单防暴力破解：10 分钟内错 10 次就先锁住


def _too_many(ip: str) -> bool:
    q = _fails[ip]
    while q and q[0] < time.time() - 600:
        q.popleft()
    return len(q) >= 10


@bp.get("/me")
def me():
    db = get_db()
    has_user = db.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None
    return jsonify(user=session.get("username"), needs_setup=not has_user)


@bp.post("/setup")
def setup():
    """第一次使用：数据库里还没有账号时，可以直接创建第一个账号。"""
    db = get_db()
    if db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
        return jsonify(error="已经有账号了，请直接登录"), 400
    d = body()
    u, p = (d.get("username") or "").strip(), d.get("password") or ""
    if not u or len(p) < 6:
        raise ValidationError("用户名不能为空，密码至少 6 位")
    uid = db.execute("INSERT INTO users (username, password_hash, created_at) VALUES (?,?,?)",
                     (u, generate_password_hash(p), now_str())).lastrowid
    db.commit()
    session.clear()
    session.permanent = True
    session["uid"], session["username"] = uid, u
    return jsonify(ok=True)


@bp.post("/login")
def login():
    ip = request.remote_addr or "?"
    if _too_many(ip):
        return jsonify(error="错误次数太多，请 10 分钟后再试"), 429
    d = body()
    r = get_db().execute("SELECT * FROM users WHERE username=?",
                         ((d.get("username") or "").strip(),)).fetchone()
    if not r or not check_password_hash(r["password_hash"], d.get("password") or ""):
        _fails[ip].append(time.time())
        return jsonify(error="用户名或密码不对"), 401
    session.clear()
    session.permanent = True
    session["uid"], session["username"] = r["id"], r["username"]
    return jsonify(ok=True)


@bp.post("/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@bp.post("/password")
@login_required
def change_password():
    d = body()
    db = get_db()
    r = db.execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()
    if not check_password_hash(r["password_hash"], d.get("old") or ""):
        raise ValidationError("原密码不对")
    if len(d.get("new") or "") < 6:
        raise ValidationError("新密码至少 6 位")
    db.execute("UPDATE users SET password_hash=? WHERE id=?",
               (generate_password_hash(d["new"]), r["id"]))
    db.commit()
    return jsonify(ok=True)


# --------------------------------------------------------------------------- 员工
def _emp_json(db, e):
    d = e.to_dict()
    d["rates"] = repo.current_rates(db, e.id).to_dict()
    return d


@bp.get("/employees")
@login_required
def employees():
    db = get_db()
    return jsonify([_emp_json(db, e) for e in repo.list_employees(db)])


@bp.get("/employees/defaults")
@login_required
def employee_defaults():
    return jsonify({
        "stylist_shop": Stylist.default_rates("shop").to_dict(),
        "stylist_own": Stylist.default_rates("own").to_dict(),
        "assistant": Assistant.default_rates().to_dict(),
    })


@bp.post("/employees")
@login_required
def employee_create():
    eid = repo.create_employee(get_db(), body())
    return jsonify(id=eid)


@bp.put("/employees/<int:eid>")
@login_required
def employee_update(eid):
    repo.update_employee(get_db(), eid, body())
    return jsonify(ok=True)


@bp.get("/employees/<int:eid>/rates")
@login_required
def employee_rates(eid):
    return jsonify([r.to_dict() for r in repo.rate_history(get_db(), eid)])


# --------------------------------------------------------------------------- 产品
@bp.get("/products")
@login_required
def products():
    return jsonify([p.to_dict() for p in repo.list_products(get_db())])


@bp.post("/products")
@login_required
def product_create():
    return jsonify(id=repo.create_product(get_db(), body()))


@bp.put("/products/<int:pid>")
@login_required
def product_update(pid):
    repo.update_product(get_db(), pid, body())
    return jsonify(ok=True)


@bp.post("/products/<int:pid>/stock")
@login_required
def product_stock(pid):
    repo.stock_in(get_db(), pid, body())
    return jsonify(ok=True)


@bp.get("/products/<int:pid>/logs")
@login_required
def product_logs(pid):
    return jsonify(repo.stock_logs(get_db(), pid))


# --------------------------------------------------------------------------- 单子
def _ticket_json(t):
    return {
        "id": t.id, "ticket_no": t.ticket_no, "biz_date": t.biz_date,
        "created_at": t.created_at, "updated_at": t.updated_at, "deleted_at": t.deleted_at,
        "items": t.items, "credits": t.credits, "products": t.products, "cards": t.cards,
        "pay_card": t.pay_card, "pay_cash": t.pay_cash, "total": t.total,
        "head_employee_id": t.head_employee_id, "head_category": t.head_category,
        "is_regular": t.is_regular, "gender": t.gender, "note": t.note,
    }


@bp.get("/tickets")
@login_required
def tickets():
    today = date.today().isoformat()
    f = request.args.get("from") or today
    to = request.args.get("to") or f
    deleted = request.args.get("deleted") == "1"
    ts = repo.load_tickets(get_db(), f, to, request.args.get("q", "").strip(), deleted=deleted)
    ts.sort(key=lambda t: (t.biz_date, t.created_at), reverse=True)
    return jsonify([_ticket_json(t) for t in ts])


@bp.get("/tickets/<int:tid>")
@login_required
def ticket_get(tid):
    t = repo.get_ticket(get_db(), tid)
    if t is None:
        return jsonify(error="单子不存在"), 404
    return jsonify(_ticket_json(t))


@bp.post("/tickets")
@login_required
def ticket_create():
    tid, warns = repo.save_ticket(get_db(), body(), user=user())
    return jsonify(id=tid, warnings=warns)


@bp.put("/tickets/<int:tid>")
@login_required
def ticket_update(tid):
    tid, warns = repo.save_ticket(get_db(), body(), tid, user=user())
    return jsonify(id=tid, warnings=warns)


@bp.delete("/tickets/<int:tid>")
@login_required
def ticket_delete(tid):
    repo.delete_ticket(get_db(), tid, user=user(), reason=body().get("reason", ""))
    return jsonify(ok=True)


@bp.post("/tickets/<int:tid>/restore")
@login_required
def ticket_restore(tid):
    return jsonify(ok=True, warnings=repo.restore_ticket(get_db(), tid, user=user()))


@bp.get("/tickets/<int:tid>/logs")
@login_required
def ticket_logs(tid):
    return jsonify(repo.ticket_logs(get_db(), tid))


# --------------------------------------------------------------------------- 看板 / 工资
def compute(date_from: str, date_to: str):
    db = get_db()
    emps = repo.employees_by_id(db)
    ts = repo.load_tickets(db, calc.calc_window(date_from), date_to)
    entries = calc.build_entries(ts, emps, repo.RateBook(db))
    people = calc.summarize_people(entries, emps, date_from, date_to)
    store = calc.summarize_store(ts, date_from, date_to)
    return emps, ts, entries, people, store


def _people_rows(emps, people, with_pay=False):
    rows = []
    for e in sorted(emps.values(), key=lambda e: (e.role != "stylist", e.id)):
        p = people.get(e.id)
        if p is None:
            if not e.active and not (with_pay and e.pay_mode == "fixed"):
                continue
            p = calc._blank_person()
            p.update(performance=0, all_performance=0, commission_total=0.0, perm_dye_rate=0)
        row = {"employee": e.to_dict(), **p}
        if with_pay:
            row["pay"] = e.final_pay(p["commission_total"])
        rows.append(row)
    return rows


@bp.get("/dashboard")
@login_required
def dashboard():
    period = request.args.get("period", "day")
    day = request.args.get("date") or date.today().isoformat()
    f, to = calc.period_range(period, day)
    emps, _ts, _en, people, store = compute(f, to)
    return jsonify(period=period, date_from=f, date_to=to, store=store,
                   people=_people_rows(emps, people))


@bp.get("/payroll")
@login_required
def payroll():
    ym = request.args.get("month") or date.today().isoformat()[:7]
    f, to = calc.month_range(ym)
    emps, _ts, _en, people, store = compute(f, to)
    rows = _people_rows(emps, people, with_pay=True)
    return jsonify(month=ym, date_from=f, date_to=to, store=store, people=rows,
                   pay_total=sum(r["pay"] for r in rows))


@bp.get("/employees/<int:eid>/entries")
@login_required
def employee_entries(eid):
    """某人某月每一笔的明细（核对阶梯奖励用）。"""
    ym = request.args.get("month") or date.today().isoformat()[:7]
    f, to = calc.month_range(ym)
    _emps, _ts, entries, _p, _s = compute(f, to)
    out = []
    for en in entries:
        if en.employee_id != eid or not (f <= en.biz_date <= to):
            continue
        out.append({
            "ticket_id": en.ticket_id, "ticket_no": en.ticket_no, "biz_date": en.biz_date,
            "created_at": en.created_at, "labor": en.labor, "labor_total": en.labor_total,
            "product_main": en.product_main, "product_sub": en.product_sub,
            "card_new": en.card_new, "card_renew": en.card_renew,
            "labor_comm": en.labor_comm, "product_comm": en.product_comm,
            "card_comm": en.card_comm, "tier_comm": en.tier_comm, "tier_rate": en.tier_rate,
            "cumulative_before": en.cumulative_before, "tier_amount": en.tier_amount,
        })
    return jsonify(out)


@bp.get("/export")
@login_required
def export():
    from .export import build_workbook
    ym = request.args.get("month") or date.today().isoformat()[:7]
    f, to = calc.month_range(ym)
    emps, _ts, entries, people, store = compute(f, to)
    buf = build_workbook(ym, emps, entries, _people_rows(emps, people, with_pay=True), store)
    return send_file(buf, as_attachment=True, download_name=f"美发业绩工资-{ym}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
