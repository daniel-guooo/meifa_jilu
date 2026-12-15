"""SQLite 连接与表结构。

约定：
- 金额一律存整数「分」（2000 元 -> 200000）。
- 比例存小数（40% -> 0.40）。
- 时间存 ISO 字符串（本地时间）。
"""
import os
import sqlite3
from datetime import datetime

from flask import current_app, g

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS employees (
    id               INTEGER PRIMARY KEY,
    name             TEXT NOT NULL,
    role             TEXT NOT NULL CHECK (role IN ('stylist', 'assistant')),
    client_type      TEXT CHECK (client_type IN ('shop', 'own')),
    pay_mode         TEXT NOT NULL DEFAULT 'commission'
                     CHECK (pay_mode IN ('commission', 'fixed', 'guarantee')),
    fixed_salary     INTEGER,
    guarantee_amount INTEGER,
    active           INTEGER NOT NULL DEFAULT 1,
    created_at       TEXT NOT NULL
);

-- 提成比例历史：只增加不覆盖。单子按「录入时间」之前最近生效的一套计算。
CREATE TABLE IF NOT EXISTS employee_rates (
    id                INTEGER PRIMARY KEY,
    employee_id       INTEGER NOT NULL REFERENCES employees(id),
    effective_from    TEXT NOT NULL,
    labor_rate        REAL NOT NULL,
    labor_cost_rate   REAL NOT NULL,
    card_new_rate     REAL NOT NULL,
    card_renew_rate   REAL NOT NULL,
    product_main_rate REAL NOT NULL,
    product_sub_rate  REAL NOT NULL,
    product_cost_rate REAL NOT NULL,
    tiers             TEXT NOT NULL DEFAULT '[]'   -- JSON: [[门槛(分), 比例], ...]
);
CREATE INDEX IF NOT EXISTS idx_rates_emp ON employee_rates(employee_id, effective_from);

CREATE TABLE IF NOT EXISTS products (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    cost_price  INTEGER NOT NULL DEFAULT 0,
    sale_price  INTEGER NOT NULL DEFAULT 0,
    stock       INTEGER NOT NULL DEFAULT 0,
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stock_logs (
    id          INTEGER PRIMARY KEY,
    product_id  INTEGER NOT NULL REFERENCES products(id),
    change      INTEGER NOT NULL,
    reason      TEXT NOT NULL CHECK (reason IN ('purchase', 'sale', 'sale_revert', 'adjust')),
    ticket_id   INTEGER,
    unit_cost   INTEGER,
    note        TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tickets (
    id               INTEGER PRIMARY KEY,
    ticket_no        TEXT NOT NULL,
    biz_date         TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    head_employee_id INTEGER REFERENCES employees(id),
    head_category    TEXT CHECK (head_category IN ('cut', 'perm', 'dye', 'wash')),
    is_regular       INTEGER NOT NULL DEFAULT 0,
    gender           TEXT CHECK (gender IN ('M', 'F')),
    pay_card         INTEGER NOT NULL DEFAULT 0,
    pay_cash         INTEGER NOT NULL DEFAULT 0,
    note             TEXT,
    deleted_at       TEXT              -- 软删除：有值 = 已删除，不算业绩
);
CREATE INDEX IF NOT EXISTS idx_tickets_date ON tickets(biz_date);
-- 单号只在「没删除」的单子里不能重复
CREATE UNIQUE INDEX IF NOT EXISTS idx_tickets_no_active ON tickets(ticket_no) WHERE deleted_at IS NULL;

-- 单子操作记录：新建 / 修改 / 删除 / 恢复
CREATE TABLE IF NOT EXISTS ticket_logs (
    id          INTEGER PRIMARY KEY,
    ticket_id   INTEGER NOT NULL REFERENCES tickets(id),
    action      TEXT NOT NULL CHECK (action IN ('create', 'update', 'delete', 'restore')),
    detail      TEXT NOT NULL DEFAULT '',
    username    TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ticket_logs ON ticket_logs(ticket_id, id);

CREATE TABLE IF NOT EXISTS ticket_items (
    id         INTEGER PRIMARY KEY,
    ticket_id  INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    category   TEXT NOT NULL CHECK (category IN ('cut', 'perm', 'dye', 'wash')),
    amount     INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS ticket_credits (
    id          INTEGER PRIMARY KEY,
    ticket_id   INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    employee_id INTEGER NOT NULL REFERENCES employees(id),
    category    TEXT NOT NULL CHECK (category IN ('cut', 'perm', 'dye', 'wash')),
    amount      INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS ticket_products (
    id               INTEGER PRIMARY KEY,
    ticket_id        INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    product_id       INTEGER NOT NULL REFERENCES products(id),
    qty              INTEGER NOT NULL DEFAULT 1,
    amount           INTEGER NOT NULL,
    main_employee_id INTEGER NOT NULL REFERENCES employees(id),
    sub_employee_id  INTEGER REFERENCES employees(id)
);

CREATE TABLE IF NOT EXISTS ticket_cards (
    id         INTEGER PRIMARY KEY,
    ticket_id  INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('new', 'renew')),
    amount     INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS ticket_card_staff (
    card_id     INTEGER NOT NULL REFERENCES ticket_cards(id) ON DELETE CASCADE,
    employee_id INTEGER NOT NULL REFERENCES employees(id),
    PRIMARY KEY (card_id, employee_id)
);
"""


def now_str() -> str:
    return datetime.now().isoformat(timespec="microseconds")


def connect(path: str) -> sqlite3.Connection:
    if path != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect(current_app.config["DB_PATH"])
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


SCHEMA_VERSION = 2

# v1 -> v2：tickets 加 deleted_at（软删除），单号唯一改成「只在没删除的单子里唯一」。
# SQLite 改不了列约束，只能新建表、拷数据、换名字（官方推荐做法）。
MIGRATE_V2 = """
PRAGMA foreign_keys = OFF;
BEGIN;
CREATE TABLE tickets_v2 (
    id               INTEGER PRIMARY KEY,
    ticket_no        TEXT NOT NULL,
    biz_date         TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    head_employee_id INTEGER REFERENCES employees(id),
    head_category    TEXT CHECK (head_category IN ('cut', 'perm', 'dye', 'wash')),
    is_regular       INTEGER NOT NULL DEFAULT 0,
    gender           TEXT CHECK (gender IN ('M', 'F')),
    pay_card         INTEGER NOT NULL DEFAULT 0,
    pay_cash         INTEGER NOT NULL DEFAULT 0,
    note             TEXT,
    deleted_at       TEXT
);
INSERT INTO tickets_v2 (id, ticket_no, biz_date, created_at, updated_at, head_employee_id,
    head_category, is_regular, gender, pay_card, pay_cash, note)
SELECT id, ticket_no, biz_date, created_at, updated_at, head_employee_id,
    head_category, is_regular, gender, pay_card, pay_cash, note FROM tickets;
DROP TABLE tickets;
ALTER TABLE tickets_v2 RENAME TO tickets;
COMMIT;
PRAGMA foreign_keys = ON;
"""


def _columns(conn, table) -> set:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def init_schema(conn: sqlite3.Connection):
    """建表；旧数据库自动升级，数据保留。"""
    cols = _columns(conn, "tickets")
    if cols and "deleted_at" not in cols:
        conn.executescript(MIGRATE_V2)
    conn.executescript(SCHEMA)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()
