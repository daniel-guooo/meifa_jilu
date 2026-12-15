"""月底导出 Excel：第一张全员工资汇总，后面每人一张按天明细。"""
from __future__ import annotations

import io
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .models import CATEGORIES, CATEGORY_NAMES

HEAD_FILL = PatternFill("solid", fgColor="EDE7E1")
BOLD = Font(bold=True)
THIN = Side(style="thin", color="BBBBBB")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
MONEY = '#,##0.00'


def y(cents) -> float:
    return round((cents or 0) / 100, 2)


def _style_table(ws, first_row, last_row, ncols, money_cols=()):
    for r in range(first_row, last_row + 1):
        for c in range(1, ncols + 1):
            cell = ws.cell(r, c)
            cell.border = BOX
            if r == first_row:
                cell.font, cell.fill = BOLD, HEAD_FILL
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            elif c in money_cols:
                cell.number_format = MONEY
    for c in range(1, ncols + 1):
        ws.column_dimensions[get_column_letter(c)].width = 12
    ws.column_dimensions["A"].width = 16
    ws.freeze_panes = ws.cell(first_row + 1, 2)


PAY_MODE = {"commission": "提成", "fixed": "固定工资", "guarantee": "保底"}


def build_workbook(ym, emps, entries, rows, store) -> io.BytesIO:
    wb = Workbook()
    ws = wb.active
    ws.title = "工资汇总"
    ws.append([f"{ym} 美发业绩工资汇总"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([])
    head = ["姓名", "类型", "工资方式", "客数", "指定", "男", "女"] + \
           [CATEGORY_NAMES[c] + "业绩" for c in CATEGORIES] + \
           ["劳动业绩", "产品(主)", "产品(副)", "售卡", "续卡", "总业绩(不含卡)",
            "手工提成", "产品提成", "售卡续卡提成", "阶梯奖励", "提成合计", "应发工资", "签名"]
    ws.append(head)
    first = ws.max_row
    money_cols = set(range(8, len(head)))
    for r in rows:
        e = r["employee"]
        kind = e["role_name"] + (f"·{e['client_type_name']}" if e.get("client_type_name") else "")
        ws.append([e["name"], kind, PAY_MODE[e["pay_mode"]], r["head_total"], r["regular"],
                   r["male"], r["female"]] +
                  [y(r["labor"][c]) for c in CATEGORIES] +
                  [y(r["labor_total"]), y(r["product_main"]), y(r["product_sub"]),
                   y(r["card_new"]), y(r["card_renew"]), y(r["performance"]),
                   y(r["labor_comm"]), y(r["product_comm"]), y(r["card_comm"]),
                   y(r["tier_comm"]), y(r["commission_total"]), y(r["pay"]), ""])
    total_row = ["合计", "", ""] + [None] * (len(head) - 3)
    ws.append(total_row)
    last = ws.max_row
    for c in range(4, len(head)):
        col = get_column_letter(c)
        ws.cell(last, c, f"=SUM({col}{first + 1}:{col}{last - 1})")
    ws.cell(last, 1).font = BOLD
    _style_table(ws, first, last, len(head), money_cols)

    ws.append([])
    ws.append(["全店", "单数", store["tickets"], "劳动业绩", y(store["labor_total"]),
               "产品", y(store["product"]), "售卡", y(store["card_new"]),
               "续卡", y(store["card_renew"]), "划卡", y(store["pay_card"]),
               "现金", y(store["pay_cash"]), "实收", y(store["income"])])

    # 每人按天明细
    by_emp_day = defaultdict(lambda: defaultdict(list))
    for en in entries:
        if en.biz_date[:7] == ym:
            by_emp_day[en.employee_id][en.biz_date].append(en)
    for r in rows:
        e = r["employee"]
        if e["id"] not in by_emp_day:
            continue
        name = "".join(ch for ch in e["name"] if ch not in '[]:*?/\\')[:28] or f"员工{e['id']}"
        sh = wb.create_sheet(name)
        sh.append([f"{ym} {e['name']} 个人业绩"])
        sh["A1"].font = Font(bold=True, size=13)
        sh.append([])
        h = ["日期"] + [f"{CATEGORY_NAMES[c]}人数" for c in CATEGORIES] + \
            [f"{CATEGORY_NAMES[c]}业绩" for c in CATEGORIES] + \
            ["指定", "男", "女", "产品(主)", "产品(副)", "售卡", "续卡",
             "手工提成", "产品提成", "售卡续卡提成", "阶梯奖励", "当日提成"]
        sh.append(h)
        f0 = sh.max_row
        for day in sorted(by_emp_day[e["id"]]):
            ens = by_emp_day[e["id"]][day]
            s = lambda k: sum(getattr(x, k) for x in ens)
            comm = s("labor_comm") + s("product_comm") + s("card_comm") + s("tier_comm")
            sh.append([day] + [sum(x.heads[c] for x in ens) for c in CATEGORIES] +
                      [y(sum(x.labor[c] for x in ens)) for c in CATEGORIES] +
                      [s("regular"), s("male"), s("female"), y(s("product_main")),
                       y(s("product_sub")), y(s("card_new")), y(s("card_renew")),
                       y(s("labor_comm")), y(s("product_comm")), y(s("card_comm")),
                       y(s("tier_comm")), y(comm)])
        sh.append(["合计"] + [None] * (len(h) - 1))
        l0 = sh.max_row
        for c in range(2, len(h) + 1):
            col = get_column_letter(c)
            sh.cell(l0, c, f"=SUM({col}{f0 + 1}:{col}{l0 - 1})")
        _style_table(sh, f0, l0, len(h), set(range(6, 10)) | set(range(13, len(h) + 1)))
        sh.append([])
        sh.append(["应发工资", y(r["pay"]), "工资方式", PAY_MODE[e["pay_mode"]]])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
