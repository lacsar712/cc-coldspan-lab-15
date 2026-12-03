# -*- coding: utf-8 -*-
"""SQLite for 冷链跨段中转台."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

DATA_DIR = Path(os.environ.get("COLDSPAN_DATA", "/data"))
DB_PATH = DATA_DIR / "coldspan.sqlite3"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS lane_zone (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lane_code TEXT NOT NULL UNIQUE,
    zone_name TEXT NOT NULL,
    temp_set_c REAL NOT NULL,
    status TEXT NOT NULL DEFAULT '停用',
    note TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS intake_lot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lot_no TEXT NOT NULL UNIQUE,
    box_code TEXT NOT NULL,
    lane_code TEXT NOT NULL,
    product_sku TEXT NOT NULL,
    qty INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT '影收',
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS logger_bind (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    box_code TEXT NOT NULL,
    logger_no TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '有效',
    bound_at TEXT NOT NULL,
    unbound_at TEXT,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS excursion (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    box_code TEXT NOT NULL,
    peak_c REAL NOT NULL,
    threshold_c REAL NOT NULL,
    status TEXT NOT NULL DEFAULT '未关',
    opened_at TEXT NOT NULL,
    closed_at TEXT,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hold_box (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    box_code TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '扣留中',
    placed_at TEXT NOT NULL,
    released_at TEXT,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS release_cert (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cert_no TEXT NOT NULL UNIQUE,
    box_code TEXT NOT NULL,
    cert_kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '草案',
    issued_at TEXT,
    void_reason TEXT,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS route_seal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    seal_no TEXT NOT NULL UNIQUE,
    box_code TEXT NOT NULL,
    route_seg TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '完好',
    sealed_at TEXT NOT NULL,
    broken_at TEXT,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS handoff_survey (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    survey_no TEXT NOT NULL UNIQUE,
    box_code TEXT NOT NULL,
    kit_light TEXT NOT NULL DEFAULT '未齐',
    status TEXT NOT NULL DEFAULT '待贯验',
    concluded_at TEXT,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_trail (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity TEXT NOT NULL,
    entity_id INTEGER,
    action TEXT NOT NULL,
    detail TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- f15 · 冷链快照表：把回写对准的证号键（cert_no + 钉住的 release_cert 主键 +
-- 证面指纹）在落印前封进本表，回写只跟随被点中的那一挂，杜绝证号外键串用。
CREATE TABLE IF NOT EXISTS cs_f15_cold_snapshot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    box_code TEXT NOT NULL,
    survey_id INTEGER,
    survey_no TEXT,
    cert_no TEXT NOT NULL,
    cert_row_id INTEGER,
    cert_fingerprint TEXT,
    seat TEXT,
    actor TEXT NOT NULL,
    request_id TEXT,
    outcome TEXT NOT NULL DEFAULT 'sealed',
    reject_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- f15 · 中转旁路账册（回写册双轨）：formal 轨记被点中证的印戳/拦废，
-- shadow 轨把「串废影子」（同箱其余证）另册登记，外写同事务双写两轨。
CREATE TABLE IF NOT EXISTS cs_f15_writeback_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track TEXT NOT NULL,
    op TEXT NOT NULL,
    outcome TEXT NOT NULL,
    snapshot_id INTEGER,
    box_code TEXT NOT NULL,
    cert_no TEXT NOT NULL,
    cert_row_id INTEGER,
    fingerprint TEXT,
    reason TEXT,
    actor TEXT NOT NULL,
    seat TEXT,
    request_id TEXT,
    created_at TEXT NOT NULL
);

-- f15 · 旁路指纹集：回写册页改读指纹集联到的活证条（当前 status 权威对账）。
CREATE TABLE IF NOT EXISTS cs_f15_fingerprint_set (
    fingerprint TEXT PRIMARY KEY,
    box_code TEXT NOT NULL,
    cert_no TEXT NOT NULL,
    cert_row_id INTEGER NOT NULL,
    cert_status TEXT NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 1,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_f15_snapshot_box_cert
    ON cs_f15_cold_snapshot(box_code, cert_no);
CREATE INDEX IF NOT EXISTS idx_f15_snapshot_request
    ON cs_f15_cold_snapshot(request_id);
CREATE INDEX IF NOT EXISTS idx_f15_ledger_box_track
    ON cs_f15_writeback_ledger(box_code, track);
CREATE INDEX IF NOT EXISTS idx_f15_ledger_fp
    ON cs_f15_writeback_ledger(fingerprint);
"""

BUSINESS_TABLES = (
    "lane_zone",
    "intake_lot",
    "logger_bind",
    "excursion",
    "hold_box",
    "release_cert",
    "route_seal",
    "handoff_survey",
)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ensure_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript(SCHEMA_SQL)
        _migrate_columns(conn)
        conn.commit()


def _migrate_columns(conn: sqlite3.Connection) -> None:
    """旧库增量列迁移：f15 回写拒因写在贯验详情。"""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(handoff_survey)").fetchall()}
    for col, ddl in (
        ("writeback_cert_no", "TEXT"),
        ("writeback_at", "TEXT"),
        ("writeback_reject_reason", "TEXT"),
    ):
        if col not in cols:
            conn.execute(f"ALTER TABLE handoff_survey ADD COLUMN {col} {ddl}")


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    ensure_db()
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=8000")
    try:
        yield conn
    finally:
        conn.close()


def audit(entity: str, entity_id: int | None, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_trail(entity, entity_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (entity, entity_id, action, detail, actor, now_iso()),
        )
        conn.commit()


def count_table(table: str) -> int:
    if table not in BUSINESS_TABLES and table != "audit_trail":
        raise ValueError(f"拒绝查询未知表 {table}")
    with connect() as conn:
        return int(conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"])


def recent_audit(limit: int = 30) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_trail ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def table_status_histogram(table: str) -> dict[str, int]:
    if table not in BUSINESS_TABLES:
        raise ValueError(f"拒绝统计未知表 {table}")
    with connect() as conn:
        rows = conn.execute(f"SELECT status, COUNT(*) AS c FROM {table} GROUP BY status").fetchall()
    return {str(r["status"]): int(r["c"]) for r in rows}


def fetch_by_box(table: str, box_code: str, limit: int = 20) -> list[dict[str, Any]]:
    if table not in BUSINESS_TABLES:
        raise ValueError(f"拒绝按箱查询未知表 {table}")
    # lane_zone 无 box_code
    if table == "lane_zone":
        return []
    with connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM {table} WHERE box_code=? ORDER BY id DESC LIMIT ?",
            (box_code, limit),
        ).fetchall()
    return [dict(r) for r in rows]


# 页面 slug → 业务表名：旧版页面/测试按八页 slug 读 health.counts，
# 表名键与 slug 键同时保留，互不影响。
HEALTH_SLUG_ALIASES: dict[str, str] = {
    "lanes": "lane_zone",
    "intake": "intake_lot",
    "loggers": "logger_bind",
    "excursions": "excursion",
    "holds": "hold_box",
    "releases": "release_cert",
    "seals": "route_seal",
    "surveys": "handoff_survey",
}


def health_snapshot() -> dict[str, Any]:
    counts = {t: count_table(t) for t in BUSINESS_TABLES}
    for slug, table in HEALTH_SLUG_ALIASES.items():
        counts[slug] = counts[table]
    return {
        "db_path": str(DB_PATH),
        "counts": counts,
        "audit": count_table("audit_trail"),
        "generated_at": now_iso(),
    }
