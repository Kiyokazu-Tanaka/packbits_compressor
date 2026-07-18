"""SQLite データベース層。

テーブル構成:
    assets       -- 銘柄マスタ(コード・名称・資産クラス・通貨・現在値)
    transactions -- 売買履歴(買付/売却・数量・単価・手数料)
    dividends    -- 配当・分配金の受取履歴
"""

import os
import sqlite3

DEFAULT_DB_PATH = os.path.join(os.path.expanduser("~"), ".investment_manager.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    code             TEXT NOT NULL UNIQUE,
    name             TEXT NOT NULL,
    asset_class      TEXT NOT NULL DEFAULT 'stock',
    currency         TEXT NOT NULL DEFAULT 'JPY',
    current_price    REAL,
    price_updated_at TEXT,
    yahoo_symbol     TEXT
);

CREATE TABLE IF NOT EXISTS transactions (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    date     TEXT NOT NULL,
    side     TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    quantity REAL NOT NULL CHECK (quantity > 0),
    price    REAL NOT NULL CHECK (price >= 0),
    fee      REAL NOT NULL DEFAULT 0 CHECK (fee >= 0),
    memo     TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS dividends (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    date     TEXT NOT NULL,
    amount   REAL NOT NULL CHECK (amount > 0),
    memo     TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_transactions_asset ON transactions(asset_id, date);
CREATE INDEX IF NOT EXISTS idx_dividends_asset ON dividends(asset_id, date);
"""


def connect(db_path=DEFAULT_DB_PATH):
    """データベースへ接続し、スキーマを初期化して Connection を返す。"""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(_SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn):
    """既存データベースへの後方互換マイグレーション。"""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(assets)")}
    if "yahoo_symbol" not in columns:
        with conn:
            conn.execute("ALTER TABLE assets ADD COLUMN yahoo_symbol TEXT")
