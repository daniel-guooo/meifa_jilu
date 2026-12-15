import time

import pytest

from salon import create_app, calc, repo
from salon.db import get_db
from salon.models import ValidationError


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "DB_PATH": str(tmp_path / "t.db"), "SECRET_KEY": "x"})
    with app.app_context():
        yield app


@pytest.fixture
def db(app):
    return get_db()


Y = 100  # 1 元 = 100 分


def mk(db):
    ids = {
        "shop": repo.create_employee(db, {"role": "stylist", "client_type": "shop", "name": "Sam"}),
        "own": repo.create_employee(db, {"role": "stylist", "client_type": "own", "name": "钱-自己"}),
        "a1": repo.create_employee(db, {"role": "assistant", "name": "莉莉"}),
        "a2": repo.create_employee(db, {"role": "assistant", "name": "伊晨"}),
    }
    return ids


_no = [0]


def ticket(db, day="2026-11-04", items=(), credits=(), products=(), cards=(), head=None,
           pay_card=None, **kw):
    _no[0] += 1
    items = [{"category": c, "amount": a} for c, a in items]
    credits = [{"employee_id": e, "category": c, "amount": a} for e, c, a in credits]
    total = sum(i["amount"] for i in items) + sum(p["amount"] for p in products) + \
        sum(c["amount"] for c in cards)
    pc = total if pay_card is None else pay_card
    data = {"ticket_no": kw.pop("no", f"T{_no[0]}"), "biz_date": day, "items": items,
            "credits": credits, "products": list(products), "cards": list(cards),
            "pay_card": pc, "pay_cash": total - pc, **kw}
    if head:
        data["head_employee_id"], data["head_category"] = head
    tid, warns = repo.save_ticket(db, data)
    time.sleep(0.001)  # 保证录入时间严格递增
    return tid, warns


def people(db, f="2026-11-01", to="2026-11-30"):
    emps = repo.employees_by_id(db)
    ts = repo.load_tickets(db, calc.calc_window(f), to)
    en = calc.build_entries(ts, emps, repo.RateBook(db))
    return calc.summarize_people(en, emps, f, to), calc.summarize_store(ts, f, to)


def test_labor_commission_shop_own_assistant(db):
    e = mk(db)
    # 消费单 0019026：Sam 洗剪吹 500 + 烫发 1500，助理 1 只做了洗吹 500
    ticket(db, items=[("cut", 500 * Y), ("perm", 1500 * Y)],
           credits=[(e["shop"], "cut", 500 * Y), (e["shop"], "perm", 1500 * Y),
                    (e["a1"], "cut", 500 * Y)],
           head=(e["shop"], "perm"), is_regular=True, gender="F")
    ticket(db, items=[("dye", 1000 * Y)], credits=[(e["own"], "dye", 1000 * Y)],
           head=(e["own"], "dye"))
    p, s = people(db)
    assert p[e["shop"]]["labor_comm"] == pytest.approx(2000 * Y * 0.9 * 0.4)   # 720 元
    assert p[e["own"]]["labor_comm"] == pytest.approx(1000 * Y * 0.5)          # 500 元
    assert p[e["a1"]]["labor_comm"] == pytest.approx(500 * Y * 0.08)           # 40 元
    assert p[e["shop"]]["heads"]["perm"] == 1 and p[e["shop"]]["heads"]["cut"] == 0
    assert p[e["shop"]]["regular"] == 1 and p[e["shop"]]["female"] == 1
    assert "heads" in p[e["a1"]] and p[e["a1"]]["head_total"] == 0
    # 全店业绩按账单，不会因为两个人都记全额而重复
    assert s["labor_total"] == 3000 * Y


def test_product_and_cards(db):
    e = mk(db)
    pid = repo.create_product(db, {"name": "卡诗大洗", "cost_price": 700 * Y,
                                   "sale_price": 1000 * Y, "stock": 5})
    ticket(db, products=[{"product_id": pid, "qty": 1, "amount": 1000 * Y,
                          "main_employee_id": e["shop"], "sub_employee_id": e["a1"]}],
           cards=[{"kind": "new", "amount": 10000 * Y, "staff": [e["shop"], e["own"], e["a1"]]},
                  {"kind": "renew", "amount": 10000 * Y, "staff": [e["a1"], e["a2"]]}],
           pay_card=0)
    p, _ = people(db)
    # 主：1000 × 83% × 12% = 99.6；副：1000 × 83% × 4% = 33.2
    assert p[e["shop"]]["product_comm"] == pytest.approx(99.6 * Y)
    assert p[e["a1"]]["product_comm"] == pytest.approx(33.2 * Y)
    # 售卡 1 万：两个理发师平分，每人 5000 × 4% = 200；唯一的助理 1 万 × 2% = 200
    assert p[e["shop"]]["card_comm"] == pytest.approx(200 * Y)
    assert p[e["own"]]["card_comm"] == pytest.approx(200 * Y)
    # 续卡 1 万：两个助理平分，每人 5000 × 1% = 50；助理1 还有售卡 200
    assert p[e["a1"]]["card_comm"] == pytest.approx(250 * Y)
    assert p[e["a2"]]["card_comm"] == pytest.approx(50 * Y)
    assert repo.products_by_id(db)[pid].stock == 4


def test_tier_bonus_only_after_crossing(db):
    e = mk(db)
    s = e["shop"]
    ticket(db, items=[("perm", 38000 * Y)], credits=[(s, "perm", 38000 * Y)])
    # 卖一张 1 万的卡：累计 38000 -> 48000，跨过 4 万的这一笔不拿
    ticket(db, cards=[{"kind": "new", "amount": 10000 * Y, "staff": [s]}], pay_card=0)
    # 下一笔剪发 500：之前累计 48000 >= 4 万，拿 3%，基数是扣 10% 后的 450
    ticket(db, items=[("cut", 500 * Y)], credits=[(s, "cut", 500 * Y)])
    p, _ = people(db)
    assert p[s]["tier_comm"] == pytest.approx(450 * Y * 0.03)   # 13.5 元


def test_tier_exact_threshold_and_levels(db):
    e = mk(db)
    s = e["own"]   # 自己客人也有阶梯
    ticket(db, items=[("cut", 40000 * Y)], credits=[(s, "cut", 40000 * Y)])   # 正好到 4 万：不拿
    ticket(db, items=[("cut", 10000 * Y)], credits=[(s, "cut", 10000 * Y)])   # 之前 4 万：3%
    ticket(db, items=[("cut", 1000 * Y)], credits=[(s, "cut", 1000 * Y)])     # 之前 5 万：5%
    pid = repo.create_product(db, {"name": "x", "sale_price": 1000 * Y})
    ticket(db, products=[{"product_id": pid, "qty": 1, "amount": 1000 * Y,
                          "main_employee_id": s}])                            # 之前 5.1 万：5%，基数 830
    p, _ = people(db)
    expected = 10000 * Y * 0.03 + 1000 * Y * 0.05 + 830 * Y * 0.05
    assert p[s]["tier_comm"] == pytest.approx(expected)


def test_tier_resets_each_month_and_assistant_has_none(db):
    e = mk(db)
    ticket(db, day="2026-10-31", items=[("cut", 50000 * Y)], credits=[(e["shop"], "cut", 50000 * Y),
                                                                      (e["a1"], "cut", 50000 * Y)])
    ticket(db, day="2026-11-01", items=[("cut", 100 * Y)], credits=[(e["shop"], "cut", 100 * Y),
                                                                    (e["a1"], "cut", 100 * Y)])
    p, _ = people(db)
    assert p[e["shop"]]["tier_comm"] == 0
    assert p[e["a1"]]["tier_comm"] == 0


def test_rate_change_only_affects_later_tickets(db):
    e = mk(db)
    s = e["shop"]
    ticket(db, items=[("cut", 1000 * Y)], credits=[(s, "cut", 1000 * Y)])
    rates = repo.current_rates(db, s).to_dict()
    rates["labor_rate"] = 0.30
    repo.update_employee(db, s, {"rates": rates})
    time.sleep(0.001)
    ticket(db, items=[("cut", 1000 * Y)], credits=[(s, "cut", 1000 * Y)])
    p, _ = people(db)
    assert p[s]["labor_comm"] == pytest.approx(1000 * Y * 0.9 * (0.40 + 0.30))


def test_pay_modes(db):
    fixed = repo.create_employee(db, {"role": "assistant", "name": "临时", "pay_mode": "fixed",
                                      "fixed_salary": 3000 * Y})
    g = repo.create_employee(db, {"role": "stylist", "client_type": "shop", "name": "新人",
                                  "pay_mode": "guarantee", "guarantee_amount": 5000 * Y})
    ticket(db, items=[("cut", 1000 * Y)], credits=[(g, "cut", 1000 * Y), (fixed, "cut", 1000 * Y)])
    p, _ = people(db)
    emps = repo.employees_by_id(db)
    assert p[fixed]["labor_total"] == 1000 * Y           # 记业绩
    assert p[fixed]["commission_total"] == 0             # 没有提成
    assert emps[fixed].final_pay(0) == 3000 * Y
    assert emps[g].final_pay(p[g]["commission_total"]) == 5000 * Y      # 不够保底
    assert emps[g].final_pay(6000 * Y) == 6000 * Y                      # 超过保底按实际


def test_validation(db):
    e = mk(db)
    with pytest.raises(ValidationError, match="相等"):
        repo.save_ticket(db, {"ticket_no": "X1", "biz_date": "2026-11-01",
                              "items": [{"category": "cut", "amount": 100}],
                              "credits": [{"employee_id": e["shop"], "category": "cut", "amount": 100}],
                              "pay_card": 50, "pay_cash": 0})
    with pytest.raises(ValidationError, match="理发师"):
        ticket(db, items=[("cut", 100)], credits=[(e["a1"], "cut", 100)], head=(e["a1"], "cut"))
    ticket(db, no="DUP", items=[("cut", 100)], credits=[(e["shop"], "cut", 100)])
    with pytest.raises(ValidationError, match="已经录过"):
        ticket(db, no="DUP", items=[("cut", 100)], credits=[(e["shop"], "cut", 100)])


def test_edit_and_delete_restore_stock(db):
    e = mk(db)
    pid = repo.create_product(db, {"name": "精华", "sale_price": 380 * Y, "stock": 1})
    prod = {"product_id": pid, "qty": 2, "amount": 760 * Y, "main_employee_id": e["shop"]}
    tid, warns = ticket(db, products=[prod])
    assert repo.products_by_id(db)[pid].stock == -1 and warns   # 允许负数，但提醒
    t = repo.get_ticket(db, tid)
    data = {"ticket_no": t.ticket_no, "biz_date": t.biz_date,
            "products": [{**prod, "qty": 1, "amount": 380 * Y}], "pay_card": 0, "pay_cash": 380 * Y}
    repo.save_ticket(db, data, tid)
    assert repo.products_by_id(db)[pid].stock == 0
    assert repo.get_ticket(db, tid).created_at == t.created_at   # 录入时间不变
    repo.delete_ticket(db, tid)
    assert repo.products_by_id(db)[pid].stock == 1


def test_api_login_flow(app):
    c = app.test_client()
    assert c.get("/api/employees").status_code == 401
    assert c.get("/api/me").json["needs_setup"] is True
    assert c.post("/api/setup", json={"username": "boss", "password": "123456"}).status_code == 200
    assert c.get("/api/employees").status_code == 200
    c.post("/api/logout")
    assert c.post("/api/login", json={"username": "boss", "password": "bad"}).status_code == 401
    assert c.post("/api/login", json={"username": "boss", "password": "123456"}).status_code == 200
    c.post("/api/employees", json={"role": "stylist", "client_type": "shop", "name": "Sam"})
    r = c.get("/api/dashboard?period=month&date=2026-11-04")
    assert r.status_code == 200 and r.json["date_from"] == "2026-11-01"
    assert c.get("/api/payroll?month=2026-11").status_code == 200
    x = c.get("/api/export?month=2026-11")
    assert x.status_code == 200 and x.data[:2] == b"PK"


def test_week_range():
    assert calc.period_range("week", "2026-12-16") == ("2026-12-14", "2026-12-20")
