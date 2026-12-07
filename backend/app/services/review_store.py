"""复查批次与光照复测作业的持久化仓库。

与通用模块仓库（``app.store`` 的 modules 键值表）共用同一个 SQLite 文件，
但复查批次、逐笔核查、回执、更正和复测作业是独立的关系表，
避免把有状态的批次流程塞进通用 JSON 行里。
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS review_cuts (
    cut_code      TEXT PRIMARY KEY,   -- 剪口代号：A / B / C
    pruning_id    INTEGER,            -- 关联 pruning_record.id
    tree_code     TEXT NOT NULL,      -- 所属树冠（古树编号）
    location      TEXT,               -- 剪口位置描述
    declared_code TEXT,               -- 养护员提交时申报的剪口/修剪编号
    site_tag      TEXT,               -- 现场剪口标牌编号
    ledger_code   TEXT,               -- 修剪台账编号
    healing       TEXT,               -- 台账记载的初始愈合状态
    initial_checker TEXT,             -- 初始结论经办人
    note          TEXT,
    updated_at    TEXT
);

CREATE TABLE IF NOT EXISTS review_batches (
    batch_no   TEXT PRIMARY KEY,      -- RB-YYYYMMDD-001
    tree_code  TEXT,
    maintainer TEXT,                   -- 提交复查的养护员
    status     TEXT NOT NULL,         -- 草稿 / 已确认 / 续办中 / 已办结
    remark     TEXT,
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS review_items (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_no            TEXT NOT NULL,
    cut_code            TEXT NOT NULL,
    seq                 INTEGER NOT NULL,
    state               TEXT NOT NULL,  -- 待核查 / 通过 / 失败 / 待续办
    current_check_id    INTEGER,
    failure_reason      TEXT,
    continue_reason     TEXT,           -- 未完成项在原批次续办的原因
    created_at          TEXT,
    updated_at          TEXT,
    UNIQUE (batch_no, cut_code)
);

CREATE TABLE IF NOT EXISTS review_checks (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_no         TEXT NOT NULL,
    cut_code         TEXT NOT NULL,
    round            INTEGER NOT NULL,    -- 第几次确认轮次（与回执版本一致）
    seq              INTEGER NOT NULL,    -- 该剪口自己的历史序号
    passed           INTEGER NOT NULL,
    conclusion       TEXT,
    failure_reason   TEXT,
    checker          TEXT,                 -- 核查经办人
    checked_at       TEXT,
    receipt_no       TEXT,                 -- 本笔结果落在哪张回执上
    kind             TEXT,                 -- 首次批量确认 / 原批次续做
    superseded       INTEGER NOT NULL DEFAULT 0,
    superseded_by    TEXT,                 -- 触发作废的更正单号
    usable           INTEGER NOT NULL DEFAULT 1,  -- 是否可用于光照验收
    acceptance_used  TEXT,                 -- 已被哪张复测作业单引用
    extra            TEXT
);

CREATE TABLE IF NOT EXISTS review_receipts (
    receipt_no  TEXT PRIMARY KEY,          -- {batch_no}-R{version}
    batch_no    TEXT NOT NULL,
    version     INTEGER NOT NULL,
    kind        TEXT NOT NULL,
    issued_at   TEXT,
    issuer      TEXT,
    summary     TEXT NOT NULL,             -- JSON 汇总
    snapshot    TEXT NOT NULL              -- JSON 回执逐笔快照（ append-only ）
);

CREATE TABLE IF NOT EXISTS review_corrections (
    correction_no TEXT PRIMARY KEY,        -- CORR-YYYYMMDD-001
    batch_no      TEXT NOT NULL,
    cut_code      TEXT NOT NULL,
    kind          TEXT NOT NULL,          -- healing_poor / number_fix / other
    title         TEXT,
    detail        TEXT,
    arrived_by    TEXT,
    arrived_at    TEXT,
    payload       TEXT
);

CREATE TABLE IF NOT EXISTS survey_orders (
    order_no      TEXT PRIMARY KEY,         -- LS-YYYYMMDD-001
    batch_no      TEXT NOT NULL,
    receipt_no    TEXT NOT NULL,
    tree_code     TEXT,
    canopy_scope  TEXT,
    status        TEXT NOT NULL,           -- 待领工 / 已领工 / 测量中 / 已完成 / 已取消
    team          TEXT,
    leader        TEXT,
    claimed_at    TEXT,
    booker        TEXT,
    planned_date  TEXT,
    remark        TEXT,
    created_at    TEXT,
    updated_at    TEXT,
    scope         TEXT NOT NULL,            -- JSON：联合预约的剪口地点与状态
    scope_changes TEXT NOT NULL,            -- JSON：领工/退回/缩减等事件
    readings      TEXT NOT NULL DEFAULT '[]',-- JSON：实测读数
    feedback_at   TEXT
);

CREATE TABLE IF NOT EXISTS survey_feedback (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no     TEXT NOT NULL,
    batch_no     TEXT NOT NULL,
    receipt_no   TEXT,
    measured_cuts TEXT NOT NULL,            -- JSON 实测到的剪口范围
    payload      TEXT NOT NULL,             -- JSON 回给修剪班的回执内容
    created_at   TEXT
);
"""


class ReviewStore:
    """进程内串行化的 SQLite 访问入口；连接按需创建、短事务提交。"""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self._init_schema()

    @property
    def path(self) -> str:
        # 动态读取：测试会通过 WORKBENCH_DB 切换临时库并热重载 app 包。
        from app.store import store

        return str(store.path)

    @contextmanager
    def connect(self):
        with self.lock:
            conn = sqlite3.connect(self.path, timeout=15)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self.connect() as db:
            db.executescript(SCHEMA)


review_store = ReviewStore()
