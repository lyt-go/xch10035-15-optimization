"""修剪记录逐笔复查批次领域服务。

业务规则（与验收场景一一对应）：

* 养护员一次选择 A/B/C 多处剪口建批，批次内每一处剪口都有独立核查结果和失败原因；
* 批量确认后保存**复查批次回执**（append-only），首次回执 R1 永久保留；
* 单条失败（如 B 错号）或更正退回（如 C 愈合不良更正）只能在**原批次续做**，
  续做生成新的续办回执，不覆盖、不抹掉 A 在原回执上的完结；
* 已凭回执用于光照联合复测、且结论未被更正作废的剪口（A），
  不能在原批次被重新登记为另一笔复查，也不能另开新批次；
* C 的旧结论始终留在核查历史里（含经办人），被更正作废后
  同一剪口只有一份当前可用于光照验收的结果。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.services.review_store import review_store


# ---- 状态词表 -------------------------------------------------------------
BATCH_DRAFT = "草稿"
BATCH_CONFIRMED = "已确认"
BATCH_CONTINUING = "续办中"
BATCH_DONE = "已办结"

ITEM_PENDING = "待核查"
ITEM_PASS = "通过"
ITEM_FAIL = "失败"
ITEM_REOPEN = "待续办"

CORRECTION_HEALING = "healing_poor"
CORRECTION_NUMBER = "number_fix"
CORRECTION_OTHER = "other"

# 验收场景的 A/B/C 三处剪口台账（与 seed.py 中 PRUN-CUT-A/B/C 对应，同一树冠）。
SCENARIO_CUTS: list[dict[str, Any]] = [
    {
        "cut_code": "A",
        "pruning_id": 4,
        "tree_code": "TREE-0002",
        "location": "剪口A · 树冠东南侧上层主枝切口（距主干约2.1m）",
        "declared_code": "PRUN-CUT-A",
        "site_tag": "CUT-A",
        "ledger_code": "PRUN-CUT-A",
        "healing": "愈合良好",
        "initial_checker": "许复查",
        "note": "初始复查：愈伤组织环完整，无流胶、无发黑。",
    },
    {
        "cut_code": "B",
        "pruning_id": 5,
        "tree_code": "TREE-0002",
        "location": "剪口B · 树冠西南侧下垂枝切口",
        # 申报编号 PRUN-CUT-B 与该剪口真实台账编号/现场标牌对不上，即「B 错号」。
        "declared_code": "PRUN-CUT-B",
        "site_tag": "CUT-B-07",
        "ledger_code": "PRUN-2026-1108-B",
        "healing": "已修剪",
        "initial_checker": "许复查",
        "note": "申报编号与现场标牌 CUT-B-07、台账 PRUN-2026-1108-B 不一致，疑似错号。",
    },
    {
        "cut_code": "C",
        "pruning_id": 6,
        "tree_code": "TREE-0002",
        "location": "剪口C · 树冠西北侧大枝回缩切口",
        "declared_code": "PRUN-CUT-C",
        "site_tag": "CUT-C",
        "ledger_code": "PRUN-CUT-C",
        "healing": "愈合良好",
        "initial_checker": "钱复查",
        "note": "初查愈合良好；随后将抵达「愈合不良更正」。",
    },
]


class ReviewError(Exception):
    """业务规则冲突；status_code 用于路由层映射 HTTP 状态。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_text() -> str:
    return datetime.now().strftime("%Y%m%d")


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _loads(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


def next_sequence_no(db, table: str, column: str, prefix: str) -> str:
    """生成 PREFIX-YYYYMMDD-NNN 形式的当日顺序号。"""
    like = f"{prefix}-{today_text()}-%"
    row = db.execute(
        f"SELECT {column} AS no FROM {table} WHERE {column} LIKE ? "
        f"ORDER BY {column} DESC LIMIT 1",
        (like,),
    ).fetchone()
    seq = 1
    if row and row["no"]:
        try:
            seq = int(str(row["no"]).rsplit("-", 1)[-1]) + 1
        except ValueError:
            seq = 1
    return f"{prefix}-{today_text()}-{seq:03d}"


class ReviewBatchService:
    """复查批次、逐笔核查、回执与更正的领域服务。"""

    def __init__(self) -> None:
        self._seed_cuts()

    # ------------------------------------------------------------------ 种子
    def _seed_cuts(self) -> None:
        with review_store.connect() as db:
            for cut in SCENARIO_CUTS:
                db.execute(
                    """
                    INSERT OR IGNORE INTO review_cuts
                        (cut_code, pruning_id, tree_code, location, declared_code,
                         site_tag, ledger_code, healing, initial_checker, note, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cut["cut_code"], cut["pruning_id"], cut["tree_code"], cut["location"],
                        cut["declared_code"], cut["site_tag"], cut["ledger_code"],
                        cut["healing"], cut["initial_checker"], cut["note"], now_text(),
                    ),
                )

    # ------------------------------------------------------------------ 读取
    def list_cuts(self, tree_code: str | None = None) -> list[dict[str, Any]]:
        with review_store.connect() as db:
            sql = "SELECT * FROM review_cuts"
            params: list[Any] = []
            if tree_code:
                sql += " WHERE tree_code = ?"
                params.append(tree_code.strip())
            sql += " ORDER BY cut_code"
            cuts = [dict(r) for r in db.execute(sql, params).fetchall()]
            for cut in cuts:
                item_row = db.execute(
                    """
                    SELECT i.state, i.batch_no, i.continue_reason,
                           c.passed, c.conclusion, c.checker, c.receipt_no,
                           c.superseded, c.usable, c.acceptance_used, c.checked_at
                    FROM review_items i
                    JOIN review_batches b ON b.batch_no = i.batch_no
                    LEFT JOIN review_checks c ON c.id = i.current_check_id
                    WHERE i.cut_code = ?
                    ORDER BY i.id DESC LIMIT 1
                    """,
                    (cut["cut_code"],),
                ).fetchone()
                cut["latest_review"] = dict(item_row) if item_row else None
            return cuts

    def list_batches(self) -> list[dict[str, Any]]:
        with review_store.connect() as db:
            rows = db.execute(
                "SELECT * FROM review_batches ORDER BY rowid DESC"
            ).fetchall()
            result = []
            for row in rows:
                batch = dict(row)
                items = db.execute(
                    "SELECT state, COUNT(*) AS n FROM review_items WHERE batch_no=? GROUP BY state",
                    (batch["batch_no"],),
                ).fetchall()
                batch["state_counts"] = {r["state"]: r["n"] for r in items}
                receipt = db.execute(
                    "SELECT receipt_no, version, kind FROM review_receipts "
                    "WHERE batch_no=? ORDER BY version DESC LIMIT 1",
                    (batch["batch_no"],),
                ).fetchone()
                batch["latest_receipt"] = dict(receipt) if receipt else None
                batch["receipt_count"] = db.execute(
                    "SELECT COUNT(*) AS n FROM review_receipts WHERE batch_no=?",
                    (batch["batch_no"],),
                ).fetchone()["n"]
                result.append(batch)
            return result

    def get_batch(self, batch_no: str) -> dict[str, Any] | None:
        with review_store.connect() as db:
            row = db.execute(
                "SELECT * FROM review_batches WHERE batch_no=?", (batch_no,)
            ).fetchone()
            if row is None:
                return None
            return self._assemble_batch(db, dict(row))

    def _assemble_batch(self, db, batch: dict[str, Any]) -> dict[str, Any]:
        batch_no = batch["batch_no"]
        cut_map = {c["cut_code"]: dict(c) for c in db.execute("SELECT * FROM review_cuts").fetchall()}

        items_out: list[dict[str, Any]] = []
        for item_row in db.execute(
            "SELECT * FROM review_items WHERE batch_no=? ORDER BY seq", (batch_no,)
        ).fetchall():
            item = dict(item_row)
            cut = cut_map.get(item["cut_code"], {})
            checks = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM review_checks WHERE batch_no=? AND cut_code=? ORDER BY id",
                    (batch_no, item["cut_code"]),
                ).fetchall()
            ]
            for check in checks:
                check["passed"] = bool(check["passed"])
                check["superseded"] = bool(check["superseded"])
                check["usable"] = bool(check["usable"])
            corrections = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM review_corrections WHERE batch_no=? AND cut_code=? ORDER BY rowid",
                    (batch_no, item["cut_code"]),
                ).fetchall()
            ]
            for corr in corrections:
                corr["payload"] = _loads(corr.get("payload"), {})
            current = next((c for c in checks if c["id"] == item.get("current_check_id")), None)
            item["cut"] = cut
            item["check_history"] = checks
            item["corrections"] = corrections
            item["current_check"] = current
            items_out.append(item)

        receipts = []
        for r in db.execute(
            "SELECT * FROM review_receipts WHERE batch_no=? ORDER BY version", (batch_no,)
        ).fetchall():
            receipt = dict(r)
            receipt["summary"] = _loads(receipt["summary"], {})
            receipt["snapshot"] = _loads(receipt["snapshot"], {})
            receipts.append(receipt)

        corrections_all = []
        for r in db.execute(
            "SELECT * FROM review_corrections WHERE batch_no=? ORDER BY rowid", (batch_no,)
        ).fetchall():
            corr = dict(r)
            corr["payload"] = _loads(corr.get("payload"), {})
            corrections_all.append(corr)

        orders = self._orders_for_batch(db, batch_no)
        feedback = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM survey_feedback WHERE batch_no=? ORDER BY id", (batch_no,)
            ).fetchall()
        ]
        for fb in feedback:
            fb["measured_cuts"] = _loads(fb["measured_cuts"], [])
            fb["payload"] = _loads(fb["payload"], {})

        batch["items"] = items_out
        batch["receipts"] = receipts
        batch["corrections"] = corrections_all
        batch["survey_orders"] = orders
        batch["survey_feedback"] = feedback
        batch["open_items"] = [
            {"cut_code": i["cut_code"], "state": i["state"], "continue_reason": i["continue_reason"]}
            for i in items_out
            if i["state"] in (ITEM_PENDING, ITEM_FAIL, ITEM_REOPEN)
        ]
        return batch

    def _orders_for_batch(self, db, batch_no: str) -> list[dict[str, Any]]:
        from app.services.light_survey import LightSurveyService

        rows = db.execute(
            "SELECT * FROM survey_orders WHERE batch_no=? ORDER BY rowid", (batch_no,)
        ).fetchall()
        return [LightSurveyService.serialize_order(dict(r)) for r in rows]

    # ------------------------------------------------------------------ 建批
    def create_batch(
        self,
        cut_codes: list[str],
        maintainer: str | None = None,
        remark: str | None = None,
    ) -> dict[str, Any]:
        codes: list[str] = []
        for raw in cut_codes or []:
            code = str(raw or "").strip()
            if code and code not in codes:
                codes.append(code)
        if not codes:
            raise ReviewError("请至少选择一处剪口加入复查批次")

        with review_store.connect() as db:
            cuts = {
                r["cut_code"]: dict(r)
                for r in db.execute(
                    f"SELECT * FROM review_cuts WHERE cut_code IN ({','.join('?' * len(codes))})",
                    codes,
                ).fetchall()
            }
            missing = [c for c in codes if c not in cuts]
            if missing:
                raise ReviewError(f"剪口台账中找不到：{'、'.join(missing)}")

            # 规则1：未办结批次里的剪口只能回原批次续做，不能另开新批。
            for code in codes:
                active = db.execute(
                    """
                    SELECT b.batch_no, b.status FROM review_items i
                    JOIN review_batches b ON b.batch_no = i.batch_no
                    WHERE i.cut_code=? AND b.status IN (?, ?, ?)
                    ORDER BY i.id DESC LIMIT 1
                    """,
                    (code, BATCH_DRAFT, BATCH_CONFIRMED, BATCH_CONTINUING),
                ).fetchone()
                if active:
                    raise ReviewError(
                        f"剪口 {code} 仍在原批次 {active['batch_no']}（{active['status']}）中，"
                        f"重新提交只能在该批次续做，不能另建复查批次"
                    )
                # 规则2：已凭回执用于光照验收且未被更正作废的结论，禁止重新登记复查。
                locked = db.execute(
                    """
                    SELECT c.receipt_no, c.acceptance_used FROM review_checks c
                    WHERE c.cut_code=? AND c.passed=1 AND c.superseded=0
                      AND c.acceptance_used IS NOT NULL AND c.acceptance_used != ''
                    ORDER BY c.id DESC LIMIT 1
                    """,
                    (code,),
                ).fetchone()
                if locked:
                    raise ReviewError(
                        f"剪口 {code} 已在回执 {locked['receipt_no']} 核查通过，"
                        f"并已用于复测作业单 {locked['acceptance_used']} 的光照验收，"
                        f"不能被重新登记为另一笔复查"
                    )

            batch_no = next_sequence_no(db, "review_batches", "batch_no", "RB")
            now = now_text()
            tree_code = cuts[codes[0]]["tree_code"]
            db.execute(
                "INSERT INTO review_batches (batch_no, tree_code, maintainer, status, remark, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (batch_no, tree_code, (maintainer or "").strip() or "养护员",
                 BATCH_DRAFT, (remark or "").strip(), now, now),
            )
            for seq, code in enumerate(codes, start=1):
                db.execute(
                    "INSERT INTO review_items (batch_no, cut_code, seq, state, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (batch_no, code, seq, ITEM_PENDING, now, now),
                )

        batch = self.get_batch(batch_no)
        return {"ok": True, "message": f"复查批次 {batch_no} 已建立，含 {len(codes)} 处剪口：{'、'.join(codes)}", "batch": batch}

    # ------------------------------------------------------------ 自动核查规则
    def auto_finding(self, cut: dict[str, Any]) -> dict[str, Any]:
        """台账级自动核查：申报编号与修剪台账编号对不上即判错号；否则按愈合状态给结论。"""
        declared = (cut.get("declared_code") or "").strip()
        site = (cut.get("site_tag") or "").strip()
        ledger = (cut.get("ledger_code") or "").strip()
        if declared and ledger and declared != ledger:
            return {
                "cut_code": cut["cut_code"],
                "passed": False,
                "conclusion": "剪口编号与修剪台账无法逐笔对应，判定错号",
                "failure_reason": (
                    f"错号：申报剪口/修剪编号「{declared}」与修剪台账编号「{ledger}」不一致"
                    f"（现场标牌为「{site or '—'}」），无法确认该剪口属于本批次所选记录"
                ),
                "checker": cut.get("initial_checker") or "复查员",
            }
        healing = cut.get("healing") or "愈合良好"
        passed = healing not in ("愈合不良",)
        conclusion = f"逐笔核查通过：{healing}，剪口与台账编号一致" if passed else f"核查不通过：{healing}"
        reason = None if passed else f"剪口愈合状态为「{healing}」，需更正后重新复查"
        return {
            "cut_code": cut["cut_code"],
            "passed": passed,
            "conclusion": conclusion,
            "failure_reason": reason,
            "checker": cut.get("initial_checker") or "复查员",
        }

    # ------------------------------------------------------------- 批量确认
    def confirm_batch(
        self,
        batch_no: str,
        findings: list[dict[str, Any]] | None,
        checker: str | None = None,
        checked_at: str | None = None,
    ) -> dict[str, Any]:
        with review_store.connect() as db:
            batch_row = db.execute(
                "SELECT * FROM review_batches WHERE batch_no=?", (batch_no,)
            ).fetchone()
            if batch_row is None:
                raise ReviewError(f"复查批次 {batch_no} 不存在", 404)
            if batch_row["status"] != BATCH_DRAFT:
                raise ReviewError(
                    f"批次 {batch_no} 已完成首次批量确认并保存回执；"
                    f"失败/退回项请通过「原批次续做」提交，不能重复确认"
                )
            items = {
                r["cut_code"]: dict(r)
                for r in db.execute(
                    "SELECT * FROM review_items WHERE batch_no=?", (batch_no,)
                ).fetchall()
            }
            cuts = {
                r["cut_code"]: dict(r)
                for r in db.execute("SELECT * FROM review_cuts").fetchall()
            }

            if findings:
                normalized = []
                seen = set()
                for raw in findings:
                    code = str(raw.get("cut_code") or "").strip()
                    if not code:
                        raise ReviewError("每条核查结果都必须指定剪口代号 cut_code")
                    if code in seen:
                        raise ReviewError(f"剪口 {code} 的核查结果重复提交")
                    seen.add(code)
                    if code not in items:
                        raise ReviewError(f"剪口 {code} 不属于批次 {batch_no}")
                    normalized.append(raw)
                missing = [c for c in items if c not in seen]
                if missing:
                    raise ReviewError(
                        "批量确认必须为所选每一处剪口给出独立核查结果，缺少：" + "、".join(missing)
                    )
                final_findings = []
                for raw in normalized:
                    code = raw["cut_code"]
                    passed = bool(raw.get("passed"))
                    final_findings.append({
                        "cut_code": code,
                        "passed": passed,
                        "conclusion": str(raw.get("conclusion") or "").strip()
                        or ("核查通过" if passed else "核查不通过"),
                        "failure_reason": (str(raw["failure_reason"]).strip() or None)
                        if not passed else None,
                        "checker": str(raw.get("checker") or checker or "").strip()
                        or cuts[code].get("initial_checker") or "养护复查员",
                        "corrected_code": raw.get("corrected_code"),
                    })
            else:
                final_findings = [
                    self.auto_finding(cuts[code])
                    for code in sorted(items.keys())  # A、B、C 字典序即场景顺序
                ]

            now = checked_at or now_text()
            receipt_no = f"{batch_no}-R1"
            receipt_items = []
            all_passed = True
            for finding in final_findings:
                code = finding["cut_code"]
                item = items[code]
                seq = db.execute(
                    "SELECT COUNT(*) AS n FROM review_checks WHERE batch_no=? AND cut_code=?",
                    (batch_no, code),
                ).fetchone()["n"] + 1
                cur = db.execute(
                    "INSERT INTO review_checks "
                    "(batch_no, cut_code, round, seq, passed, conclusion, failure_reason, "
                    "checker, checked_at, receipt_no, kind, superseded, usable, extra) "
                    "VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, '首次批量确认', 0, 1, ?)",
                    (
                        batch_no, code, seq, 1 if finding["passed"] else 0,
                        finding["conclusion"], finding["failure_reason"], finding["checker"],
                        now, receipt_no,
                        _dumps({"corrected_code": finding.get("corrected_code")}),
                    ),
                )
                check_id = cur.lastrowid
                state = ITEM_PASS if finding["passed"] else ITEM_FAIL
                if not finding["passed"]:
                    all_passed = False
                db.execute(
                    "UPDATE review_items SET state=?, current_check_id=?, failure_reason=?, "
                    "continue_reason=?, updated_at=? WHERE id=?",
                    (
                        state, check_id,
                        finding["failure_reason"] if not finding["passed"] else None,
                        finding["failure_reason"] if not finding["passed"] else None,
                        now, item["id"],
                    ),
                )
                receipt_items.append({
                    "cut_code": code,
                    "label": f"剪口{code}",
                    "location": cuts[code].get("location"),
                    "passed": finding["passed"],
                    "result": "通过" if finding["passed"] else "失败",
                    "conclusion": finding["conclusion"],
                    "failure_reason": finding["failure_reason"],
                    "checker": finding["checker"],
                    "checked_at": now,
                    "check_seq": seq,
                })

            summary = {
                "total": len(receipt_items),
                "passed": sum(1 for i in receipt_items if i["passed"]),
                "failed": sum(1 for i in receipt_items if not i["passed"]),
            }
            snapshot = {
                "receipt_no": receipt_no,
                "batch_no": batch_no,
                "version": 1,
                "kind": "批次回执（首次批量确认）",
                "tree_code": batch_row["tree_code"],
                "issued_at": now,
                "issuer": (checker or "").strip() or batch_row["maintainer"],
                "summary": summary,
                "items": receipt_items,
            }
            db.execute(
                "INSERT INTO review_receipts (receipt_no, batch_no, version, kind, issued_at, issuer, summary, snapshot) "
                "VALUES (?, ?, 1, ?, ?, ?, ?, ?)",
                (
                    receipt_no, batch_no, snapshot["kind"], now, snapshot["issuer"],
                    _dumps(summary), _dumps(snapshot),
                ),
            )
            new_status = BATCH_DONE if all_passed else BATCH_CONFIRMED
            db.execute(
                "UPDATE review_batches SET status=?, updated_at=? WHERE batch_no=?",
                (new_status, now, batch_no),
            )

        # 事务外把通过的逐笔结论回写到既有修剪记录（复查完成）；错号等未完成项不动状态。
        pruning_sync: list[dict[str, Any]] = []
        for finding in final_findings:
            if finding["passed"]:
                cut = self.get_cut(finding["cut_code"])
                synced = self.sync_pruning_action(cut.get("pruning_id") if cut else None, "复查完成")
                if synced:
                    pruning_sync.append(synced)

        batch = self.get_batch(batch_no)
        return {
            "ok": True,
            "message": (
                f"批量确认完成：{summary['passed']} 处通过、{summary['failed']} 处失败；"
                f"复查批次回执 {receipt_no} 已保存"
            ),
            "receipt_no": receipt_no,
            "summary": summary,
            "pruning_sync": pruning_sync,
            "batch": batch,
        }

    # ------------------------------------------------------------- 原批次续做
    def continue_batch(
        self,
        batch_no: str,
        findings: list[dict[str, Any]] | None,
        checker: str | None = None,
        checked_at: str | None = None,
    ) -> dict[str, Any]:
        if not findings:
            raise ReviewError("续做提交必须包含至少一条未完成剪口的核查结果")
        with review_store.connect() as db:
            batch_row = db.execute(
                "SELECT * FROM review_batches WHERE batch_no=?", (batch_no,)
            ).fetchone()
            if batch_row is None:
                raise ReviewError(f"复查批次 {batch_no} 不存在", 404)
            if batch_row["status"] == BATCH_DRAFT:
                raise ReviewError("批次尚未完成首次批量确认，请先执行批量确认")
            if batch_row["status"] == BATCH_DONE:
                raise ReviewError(f"批次 {batch_no} 已全部办结，没有可续做的未完成项")

            items = {
                r["cut_code"]: dict(r)
                for r in db.execute(
                    "SELECT * FROM review_items WHERE batch_no=?", (batch_no,)
                ).fetchall()
            }
            version_row = db.execute(
                "SELECT COALESCE(MAX(version), 0) AS v FROM review_receipts WHERE batch_no=?",
                (batch_no,),
            ).fetchone()
            version = int(version_row["v"]) + 1
            receipt_no = f"{batch_no}-R{version}"
            now = checked_at or now_text()

            results: list[dict[str, Any]] = []
            accepted: list[dict[str, Any]] = []
            for raw in findings:
                code = str(raw.get("cut_code") or "").strip()
                if not code:
                    raise ReviewError("每条续做结果都必须指定剪口代号 cut_code")
                if code not in items:
                    results.append({"cut_code": code, "ok": False, "message": f"剪口 {code} 不属于批次 {batch_no}"})
                    continue
                item = items[code]
                current = None
                if item.get("current_check_id"):
                    current = db.execute(
                        "SELECT * FROM review_checks WHERE id=?", (item["current_check_id"],)
                    ).fetchone()
                # 已通过且结论仍有效（未被更正作废）的剪口一律不许重新登记。
                if item["state"] == ITEM_PASS and current is not None and not current["superseded"]:
                    used = current["acceptance_used"]
                    msg = (
                        f"剪口 {code} 已在原回执 {current['receipt_no']} 核查通过"
                        + (f"，并已用于复测作业单 {used} 的光照验收" if used else "")
                        + "；已完结项不能重新登记为另一笔复查，续做只受理未完成项"
                    )
                    results.append({"cut_code": code, "ok": False, "message": msg,
                                    "receipt_no": current["receipt_no"]})
                    continue
                passed = bool(raw.get("passed"))
                finding = {
                    "cut_code": code,
                    "passed": passed,
                    "conclusion": str(raw.get("conclusion") or "").strip()
                    or ("续做核查通过" if passed else "续做核查不通过"),
                    "failure_reason": (str(raw["failure_reason"]).strip() or None) if not passed else None,
                    "checker": str(raw.get("checker") or checker or "").strip() or "养护复查员",
                    "corrected_code": raw.get("corrected_code"),
                }
                accepted.append(finding)
                results.append({"cut_code": code, "ok": True, "message": "已在原批次续做并记录",
                                "next_state": ITEM_PASS if passed else ITEM_FAIL})

            if not accepted:
                return {
                    "ok": False,
                    "message": "没有可续做的未完成项：已完结剪口（如已用于验收的 A）不能重新登记",
                    "results": results,
                    "batch": self.get_batch(batch_no),
                }

            receipt_items = []
            for finding in accepted:
                code = finding["cut_code"]
                item = items[code]
                seq = db.execute(
                    "SELECT COUNT(*) AS n FROM review_checks WHERE batch_no=? AND cut_code=?",
                    (batch_no, code),
                ).fetchone()["n"] + 1
                cur = db.execute(
                    "INSERT INTO review_checks "
                    "(batch_no, cut_code, round, seq, passed, conclusion, failure_reason, "
                    "checker, checked_at, receipt_no, kind, superseded, usable, extra) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '原批次续做', 0, 1, ?)",
                    (
                        batch_no, code, version, seq, 1 if finding["passed"] else 0,
                        finding["conclusion"], finding["failure_reason"], finding["checker"],
                        now, receipt_no, _dumps({"corrected_code": finding.get("corrected_code")}),
                    ),
                )
                check_id = cur.lastrowid
                state = ITEM_PASS if finding["passed"] else ITEM_FAIL
                db.execute(
                    "UPDATE review_items SET state=?, current_check_id=?, failure_reason=?, "
                    "updated_at=? WHERE id=?",
                    (state, check_id,
                     finding["failure_reason"] if not finding["passed"] else None,
                     now, item["id"]),
                )
                cut = db.execute("SELECT * FROM review_cuts WHERE cut_code=?", (code,)).fetchone()
                receipt_items.append({
                    "cut_code": code,
                    "label": f"剪口{code}",
                    "location": cut["location"] if cut else None,
                    "passed": finding["passed"],
                    "result": "通过" if finding["passed"] else "失败",
                    "conclusion": finding["conclusion"],
                    "failure_reason": finding["failure_reason"],
                    "checker": finding["checker"],
                    "checked_at": now,
                    "check_seq": seq,
                    "continued_from_item_state": item["state"],
                })

            summary = {
                "continued": len(receipt_items),
                "passed": sum(1 for i in receipt_items if i["passed"]),
                "failed": sum(1 for i in receipt_items if not i["passed"]),
            }
            prior = [
                r["receipt_no"] for r in db.execute(
                    "SELECT receipt_no FROM review_receipts WHERE batch_no=? ORDER BY version",
                    (batch_no,),
                ).fetchall()
            ]
            snapshot = {
                "receipt_no": receipt_no,
                "batch_no": batch_no,
                "version": version,
                "kind": "续办回执（原批次续做）",
                "tree_code": batch_row["tree_code"],
                "issued_at": now,
                "issuer": (checker or "").strip() or batch_row["maintainer"],
                "based_on_receipts": prior,
                "summary": summary,
                "items": receipt_items,
                "note": "本回执只记录本轮续做项；首次批次回执 R1 及 A 的原完结结论保持不变。",
            }
            db.execute(
                "INSERT INTO review_receipts (receipt_no, batch_no, version, kind, issued_at, issuer, summary, snapshot) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (receipt_no, batch_no, version, snapshot["kind"], now, snapshot["issuer"],
                 _dumps(summary), _dumps(snapshot)),
            )
            remaining = db.execute(
                "SELECT COUNT(*) AS n FROM review_items WHERE batch_no=? AND state != ?",
                (batch_no, ITEM_PASS),
            ).fetchone()["n"]
            new_status = BATCH_DONE if remaining == 0 else BATCH_CONTINUING
            db.execute(("UPDATE review_batches SET status=?, updated_at=? WHERE batch_no=?"),
                       (new_status, now, batch_no))

        # 续做结论回写修剪记录：通过→复查完成；确认愈合不良→标记不良。
        pruning_sync: list[dict[str, Any]] = []
        for finding in accepted:
            cut = self.get_cut(finding["cut_code"])
            action = "复查完成" if finding["passed"] else "标记不良"
            synced = self.sync_pruning_action(cut.get("pruning_id") if cut else None, action)
            if synced:
                pruning_sync.append(synced)

        return {
            "ok": True,
            "message": (
                f"原批次 {batch_no} 续做 {summary['continued']} 项"
                f"（通过 {summary['passed']}、失败 {summary['failed']}），"
                f"续办回执 {receipt_no} 已保存；原回执与 A 的完结不受影响"
            ),
            "receipt_no": receipt_no,
            "results": results,
            "summary": summary,
            "pruning_sync": pruning_sync,
            "batch": self.get_batch(batch_no),
        }

    # ------------------------------------------------------------- 更正抵达
    def register_correction(self, batch_no: str, payload: dict[str, Any]) -> dict[str, Any]:
        kind = str(payload.get("kind") or "").strip()
        if kind not in (CORRECTION_HEALING, CORRECTION_NUMBER, CORRECTION_OTHER):
            raise ReviewError("更正类型 kind 必须是 healing_poor / number_fix / other")
        code = str(payload.get("cut_code") or "").strip()
        if not code:
            raise ReviewError("更正必须指定剪口代号 cut_code")
        title = str(payload.get("title") or "").strip()
        detail = str(payload.get("detail") or "").strip()
        arrived_by = str(payload.get("arrived_by") or "").strip() or "更正送达人"

        old_conclusion: dict[str, Any] | None = None
        with review_store.connect() as db:
            batch_row = db.execute(
                "SELECT * FROM review_batches WHERE batch_no=?", (batch_no,)
            ).fetchone()
            if batch_row is None:
                raise ReviewError(f"复查批次 {batch_no} 不存在", 404)
            item_row = db.execute(
                "SELECT * FROM review_items WHERE batch_no=? AND cut_code=?",
                (batch_no, code),
            ).fetchone()
            if item_row is None:
                raise ReviewError(f"剪口 {code} 不属于批次 {batch_no}", 404)

            correction_no = str(payload.get("correction_no") or "").strip()
            if correction_no:
                exists = db.execute(
                    "SELECT 1 FROM review_corrections WHERE correction_no=?", (correction_no,)
                ).fetchone()
                if exists:
                    raise ReviewError(f"更正单号 {correction_no} 已登记，不能重复")
            else:
                correction_no = next_sequence_no(db, "review_corrections", "correction_no", "CORR")
            now = now_text()

            current_check = None
            if item_row["current_check_id"]:
                current_check = db.execute(
                    "SELECT * FROM review_checks WHERE id=?", (item_row["current_check_id"],)
                ).fetchone()

            if kind == CORRECTION_HEALING and current_check is not None and not current_check["superseded"]:
                # 旧结论保留可回查，但作废其验收效力：C 只保留一份当前可用结果。
                db.execute(
                    "UPDATE review_checks SET superseded=1, usable=0, superseded_by=? WHERE id=?",
                    (correction_no, current_check["id"]),
                )
                old_conclusion = {
                    "check_id": current_check["id"],
                    "receipt_no": current_check["receipt_no"],
                    "seq": current_check["seq"],
                    "conclusion": current_check["conclusion"],
                    "checker": current_check["checker"],
                    "checked_at": current_check["checked_at"],
                    "passed": bool(current_check["passed"]),
                    "superseded_by": correction_no,
                    "trace_hint": f"旧结论经办人 {current_check['checker']} 可在批次核查历史中按回执 {current_check['receipt_no']} 回查",
                }

            reason_text = f"{title or ('愈合不良更正' if kind == CORRECTION_HEALING else '错号更正')}（{correction_no}，{arrived_by}）"
            if detail:
                reason_text += f"：{detail}"
            if kind == CORRECTION_NUMBER and payload.get("corrected_code"):
                reason_text += f"；更正后编号为 {payload['corrected_code']}"

            new_state = ITEM_REOPEN
            db.execute(
                "UPDATE review_items SET state=?, continue_reason=?, updated_at=? WHERE id=?",
                (new_state, reason_text, now, item_row["id"]),
            )
            if kind == CORRECTION_NUMBER and payload.get("corrected_code"):
                db.execute(
                    "UPDATE review_cuts SET declared_code=?, updated_at=? WHERE cut_code=?",
                    (str(payload["corrected_code"]).strip(), now, code),
                )
            db.execute(
                "UPDATE review_batches SET status=?, updated_at=? WHERE batch_no=?",
                (BATCH_CONTINUING, now, batch_no),
            )
            db.execute(
                "INSERT INTO review_corrections "
                "(correction_no, batch_no, cut_code, kind, title, detail, arrived_by, arrived_at, payload) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    correction_no, batch_no, code, kind, title, detail, arrived_by, now,
                    _dumps({"corrected_code": payload.get("corrected_code"),
                            "old_check_id": current_check["id"] if current_check else None}),
                ),
            )

        # 事务外联动：把 C 关联的修剪记录状态推进到「愈合不良」（走既有领域动作）。
        pruning_synced: dict[str, Any] | None = None
        if kind == CORRECTION_HEALING:
            cut = self.get_cut(code)
            pruning_synced = self.sync_pruning_action(cut.get("pruning_id") if cut else None, "标记不良")

        # 事务外联动：把被退回剪口从已领工的复测作业单范围中移除（班组可缩小范围续测 A）。
        survey_returns: list[dict[str, Any]] = []
        if kind == CORRECTION_HEALING:
            from app.services.light_survey import light_survey_service

            survey_returns = light_survey_service.return_cut_for_correction(
                batch_no=batch_no,
                cut_code=code,
                reason=reason_text,
                returned_by=arrived_by,
                correction_no=correction_no,
            )

        return {
            "ok": True,
            "message": f"更正 {correction_no} 已登记到批次 {batch_no} 剪口 {code}，该剪口转入原批次续办",
            "correction_no": correction_no,
            "old_conclusion": old_conclusion,
            "pruning_synced": pruning_synced,
            "survey_returns": survey_returns,
            "batch": self.get_batch(batch_no),
        }

    def get_cut(self, cut_code: str) -> dict[str, Any] | None:
        with review_store.connect() as db:
            row = db.execute("SELECT * FROM review_cuts WHERE cut_code=?", (cut_code,)).fetchone()
            return dict(row) if row else None

    def sync_pruning_action(self, pruning_id: Any, action: str) -> dict[str, Any] | None:
        """把批次核查结论回写到既有修剪记录状态机（路由层不做业务判断）。"""
        if not pruning_id:
            return None
        try:
            from app.services.pruning_record import PruningRecordService

            entry, message = PruningRecordService().run_action(int(pruning_id), action)
            return {
                "pruning_id": int(pruning_id), "action": action, "message": message,
                "status": entry.get("status") if entry else None,
            }
        except Exception as exc:  # 联动失败不影响批次回执本身
            return {"pruning_id": pruning_id, "action": action, "error": str(exc)}


review_batch_service = ReviewBatchService()
