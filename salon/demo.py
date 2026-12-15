"""演示数据：几个员工、几个产品、本月若干张单子。只用于试用。"""
import random
from datetime import date, timedelta

from . import repo


def seed(db):
    if db.execute("SELECT 1 FROM employees LIMIT 1").fetchone():
        raise SystemExit("数据库里已经有员工了，不写演示数据")
    E = {}
    E["Sam"] = repo.create_employee(db, {"role": "stylist", "client_type": "shop", "name": "Sam"})
    E["钱老师-店里"] = repo.create_employee(db, {"role": "stylist", "client_type": "shop", "name": "钱老师-店里客人"})
    E["钱老师-自己"] = repo.create_employee(db, {"role": "stylist", "client_type": "own", "name": "钱老师-自己客人"})
    E["钊"] = repo.create_employee(db, {"role": "stylist", "client_type": "shop", "name": "钊",
                                       "pay_mode": "guarantee", "guarantee_amount": 500000})
    E["莉莉"] = repo.create_employee(db, {"role": "assistant", "name": "莉莉"})
    E["伊晨"] = repo.create_employee(db, {"role": "assistant", "name": "伊晨"})
    E["欣茹"] = repo.create_employee(db, {"role": "assistant", "name": "欣茹(临时)",
                                        "pay_mode": "fixed", "fixed_salary": 300000})
    P = {}
    for name, cost, price, stock in [("卡诗大洗", 70000, 128000, 10), ("卡诗精华", 15000, 38000, 30),
                                     ("玫丽盼护理套装", 40000, 98000, 6)]:
        P[name] = repo.create_product(db, {"name": name, "cost_price": cost, "sale_price": price,
                                           "stock": stock})

    rnd = random.Random(7)
    today = date.today()
    stylists = [E["Sam"], E["钱老师-店里"], E["钱老师-自己"], E["钊"]]
    assistants = [E["莉莉"], E["伊晨"], E["欣茹"]]
    prices = {"cut": [26800, 39600, 66000], "perm": [150000, 238800], "dye": [89600, 257400],
              "wash": [6800, 9800]}
    no = 19000
    for d in range(1, today.day + 1):
        day = today.replace(day=d).isoformat()
        for _ in range(rnd.randint(3, 7)):
            no += 1
            s = rnd.choice(stylists)
            a = rnd.choice(assistants)
            cats = rnd.choice([["cut"], ["cut"], ["wash"], ["cut", "perm"], ["cut", "dye"], ["dye"]])
            items = [{"category": c, "amount": rnd.choice(prices[c])} for c in cats]
            credits = [{"employee_id": s, "category": i["category"], "amount": i["amount"]}
                       for i in items]
            credits.append({"employee_id": a, "category": items[-1]["category"],
                            "amount": items[-1]["amount"]})
            head = max(cats, key=lambda c: ["wash", "cut", "perm", "dye"].index(c))
            products, cards = [], []
            if rnd.random() < 0.15:
                pid = rnd.choice(list(P.values()))
                price = db.execute("SELECT sale_price FROM products WHERE id=?", (pid,)).fetchone()[0]
                products.append({"product_id": pid, "qty": 1, "amount": price,
                                 "main_employee_id": s, "sub_employee_id": a})
            if rnd.random() < 0.06:
                cards.append({"kind": rnd.choice(["new", "renew"]),
                              "amount": rnd.choice([500000, 1000000]), "staff": [s, a]})
            total = sum(i["amount"] for i in items) + sum(p["amount"] for p in products) + \
                sum(c["amount"] for c in cards)
            card_pay = sum(i["amount"] for i in items) if rnd.random() < 0.5 else 0
            repo.save_ticket(db, {
                "ticket_no": f"00{no}", "biz_date": day, "items": items, "credits": credits,
                "products": products, "cards": cards, "pay_card": card_pay,
                "pay_cash": total - card_pay, "head_employee_id": s, "head_category": head,
                "is_regular": rnd.random() < 0.6, "gender": rnd.choice(["M", "F", "F"]),
                "stylist_ids": [s], "assistant_ids": [a], "confirmed": True,
            }, user="演示数据")
