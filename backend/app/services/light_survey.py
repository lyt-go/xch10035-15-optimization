"""光照条件模块的树冠实地复测作业服务。

复查批次回执是预约凭证：

* ``book`` 凭回执把其中当前仍有效的通过剪口预约成一张联合复测作业单；
* 班组 ``claim`` 领走整片树冠的复测任务；
* 联合范围中的剪口被更正退回时（``return-cut`` 或更正联动），
  作业单保留、范围收缩到仍可测的地点（如只剩 A），
  已有班组无需重新领工即可继续；若范围清空才需要重新领工；
* ``measure`` 回填实际测到的范围，并把范围回给修剪班（批次反馈），
  同时在光照条件模块落实地复测记录。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.review_batch import (
    ReviewError,
    _dumps,
    _loads,
    next_sequence_no,
    now_text,
)
from app.services.review_store import review_store

ORDER_PENDING = "待领工"
ORDER_CLAIMED = "已领工"
ORDER_MEASURING = "测量中"
ORDER_DONE = "已完成"
ORDER_CANCELLED = "已取消"

SCOPE_VALID = "有效"
SCOPE_RETURNED = "已退回"
SCOPE_MEASURED = "已实测"

ACTIVE_STATUSES = (ORDER_PENDING, ORDER_CLAIMED, ORDER_MEASURING)


class LightSurveyService:
    # ------------------------------------------------------------- 序列化
    @staticmethod
    def serialize_order(row: dict[str, Any]) -> dict[str, Any]:
        order = dict(row)
        scope = _loads(order.get("scope"), [])
        changes = _loads(order.get("scope_changes"), [])
        readings = _loads(order.get("readings"), [])
        order["scope"] = scope
        order["scope_changes"] = changes
        order["readings"] = readings
        order["effective_scope"] = [s for s in scope if s.get("state") == SCOPE_VALID]
        order["returned_scope"] = [s for s in scope if s.get("state") == SCOPE_RETURNED]
        order["measured_scope"] = [s for s in scope if s.get("state") == SCOPE_MEASURED]
        order["remaining_codes"] = [s.get("cut_code") for s in order["effective_scope"]]
        order["can_continue"] = bool(order["effective_scope"]) and order["status"] in (
            ORDER_CLAIMED, ORDER_MEASURING
        )
        order["needs_reclaim"] = order["status"] == ORDER_PENDING or not order["effective_scope"]
        return order

    def list_orders(
        self,
        status: str | None = None,
        tree_code: str | None = None,
        batch_no: str | None = None,
        receipt_no: str | None = None,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM survey_orders WHERE 1=1"
        params: list[Any] = []
        if status:
            sql += " AND status=?"
            params.append(status.strip())
        if tree_code:
            sql += " AND tree_code=?"
            params.append(tree_code.strip())
        if batch_no:
            sql += " AND batch_no=?"
            params.append(batch_no.strip())
        if receipt_no:
            sql += " AND receipt_no=?"
            params.append(receipt_no.strip())
        sql += " ORDER BY rowid DESC"
        with review_store.connect() as db:
            rows = [dict(r) for r in db.execute(sql, params).fetchall()]
        return [self.serialize_order(r) for r in rows]

    def get_order(self, order_no: str) -> dict[str, Any] | None:
        with review_store.connect() as db:
            row = db.execute(
                "SELECT * FROM survey_orders WHERE order_no=?", (order_no,)
            ).fetchone()
            return self.serialize_order(dict(row)) if row else None

    # ------------------------------------------------------------- 预约
    def book(self, payload: dict[str, Any]) -> dict[str, Any]:
        receipt_no = str(payload.get("receipt_no") or "").strip()
        if not receipt_no:
            raise ReviewError("预约必须指定复查批次回执编号 receipt_no")
        booker = str(payload.get("booker") or "").strip() or "养护员"
        with review_store.connect() as db:
            receipt = db.execute(
                "SELECT * FROM review_receipts WHERE receipt_no=?", (receipt_no,)
            ).fetchone()
            if receipt is None:
                raise ReviewError(f"复查批次回执 {receipt_no} 不存在，不能预约实地复测", 404)
            snapshot = _loads(receipt["snapshot"], {})
            batch_no = receipt["batch_no"]
            batch_row = db.execute(
                "SELECT * FROM review_batches WHERE batch_no=?", (batch_no,)
            ).fetchone()
            tree_code = snapshot.get("tree_code") or (batch_row["tree_code"] if batch_row else "")

            dup = db.execute(
                "SELECT order_no FROM survey_orders WHERE receipt_no=? AND status IN (?, ?, ?)",
                (receipt_no, ORDER_PENDING, ORDER_CLAIMED, ORDER_MEASURING),
            ).fetchone()
            if dup:
                raise ReviewError(
                    f"回执 {receipt_no} 已预约作业单 {dup['order_no']}，"
                    f"同一回执只能预约一次联合复测；续办后的新结果请用新回执预约"
                )

            wanted = payload.get("cut_codes")
            if wanted:
                wanted = [str(c).strip() for c in wanted if str(c).strip()]
            else:
                wanted = [it["cut_code"] for it in snapshot.get("items", []) if it.get("passed")]

            scope: list[dict[str, Any]] = []
            for code in wanted:
                item = db.execute(
                    "SELECT * FROM review_items WHERE batch_no=? AND cut_code=?",
                    (batch_no, code),
                ).fetchone()
                if item is None:
                    raise ReviewError(f"回执 {receipt_no} 所属批次中没有剪口 {code}")
                check = db.execute(
                    "SELECT * FROM review_checks WHERE id=?", (item["current_check_id"],)
                ).fetchone()
                # 只有当前仍有效、未被更正作废的通过结果才能进入预约范围。
                if check is None or not check["passed"] or not check["usable"] or check["superseded"]:
                    raise ReviewError(
                        f"剪口 {code} 当前没有可用于光照验收的有效复查结果"
                        f"（初始结论可能已被更正退回），不能纳入本次联合预约"
                    )
                cut = db.execute(
                    "SELECT * FROM review_cuts WHERE cut_code=?", (code,)
                ).fetchone()
                scope.append({
                    "cut_code": code,
                    "label": f"剪口{code}",
                    "location": cut["location"] if cut else None,
                    "tree_code": tree_code,
                    "receipt_no": receipt_no,
                    "check_id": check["id"],
                    "check_seq": check["seq"],
                    "conclusion": check["conclusion"],
                    "checker": check["checker"],
                    "state": SCOPE_VALID,
                    "measured": False,
                    "reading": None,
                    "return_reason": None,
                    "returned_at": None,
                    "returned_by": None,
                })
            if not scope:
                raise ReviewError("回执中没有可预约的通过剪口，无法建立复测作业单")

            order_no = next_sequence_no(db, "survey_orders", "order_no", "LS")
            now = now_text()
            changes = [{
                "at": now,
                "action": "book",
                "by": booker,
                "receipt_no": receipt_no,
                "scope_codes": [s["cut_code"] for s in scope],
                "message": f"凭复查批次回执预约 {tree_code} 树冠实地复测，联合地点：{'、'.join(s['cut_code'] for s in scope)}",
            }]
            db.execute(
                "INSERT INTO survey_orders "
                "(order_no, batch_no, receipt_no, tree_code, canopy_scope, status, team, leader, "
                "claimed_at, booker, planned_date, remark, created_at, updated_at, scope, scope_changes, readings) "
                "VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?, ?, ?, ?, ?, ?, '[]')",
                (
                    order_no, batch_no, receipt_no, tree_code,
                    f"{tree_code} 整片树冠（联合剪口：{'、'.join(s['cut_code'] for s in scope)}）",
                    ORDER_PENDING, booker, payload.get("planned_date") or "",
                    payload.get("remark") or "", now, now,
                    _dumps(scope), _dumps(changes),
                ),
            )
            for s in scope:
                db.execute(
                    "UPDATE review_checks SET acceptance_used=? WHERE id=?",
                    (order_no, s["check_id"]),
                )

        order = self.get_order(order_no)
        return {
            "ok": True,
            "message": (
                f"已凭回执 {receipt_no} 预约 {order_no}：{tree_code} 树冠联合复测范围 "
                f"{'、'.join(order['remaining_codes'])}，作业单等待班组领工"
            ),
            "order": order,
        }

    # ------------------------------------------------------------- 领工
    def claim(self, order_no: str, payload: dict[str, Any]) -> dict[str, Any]:
        team = str(payload.get("team") or "").strip()
        if not team:
            raise ReviewError("班组领工必须填写班组名称 team")
        with review_store.connect() as db:
            row = db.execute(
                "SELECT * FROM survey_orders WHERE order_no=?", (order_no,)
            ).fetchone()
            if row is None:
                raise ReviewError(f"复测作业单 {order_no} 不存在", 404)
            order = self.serialize_order(dict(row))
            if order["status"] in (ORDER_DONE, ORDER_CANCELLED):
                raise ReviewError(f"作业单 {order_no} 已{order['status']}，不能再领工")
            if order["status"] == ORDER_CLAIMED and order["team"] == team:
                raise ReviewError(f"作业单 {order_no} 已由 {team} 领工，请勿重复领工")
            now = now_text()
            changes = order["scope_changes"]
            changes.append({
                "at": now, "action": "claim", "team": team,
                "leader": str(payload.get("leader") or "").strip() or None,
                "by": str(payload.get("claimed_by") or "").strip() or team,
                "message": f"班组「{team}」领取整片树冠复测任务，范围：{'、'.join(order['remaining_codes']) or '（空）'}",
            })
            # 范围曾被退空而回到待领工状态时，允许同一/另一班组重新领工。
            db.execute(
                "UPDATE survey_orders SET status=?, team=?, leader=?, claimed_at=?, scope_changes=?, updated_at=? "
                "WHERE order_no=?",
                (
                    ORDER_CLAIMED, team, str(payload.get("leader") or "").strip() or None,
                    now, _dumps(changes), now, order_no,
                ),
            )
        order = self.get_order(order_no)
        return {
            "ok": True,
            "message": f"班组「{team}」已领取作业单 {order_no}，可测地点：{'、'.join(order['remaining_codes']) or '无'}",
            "order": order,
        }

    # ------------------------------------------------------------- 退回剪口
    def return_cut(
        self,
        order_no: str,
        cut_code: str,
        reason: str,
        returned_by: str | None = None,
        source_correction: str | None = None,
    ) -> dict[str, Any]:
        reason = str(reason or "").strip()
        if not reason:
            raise ReviewError("退回剪口必须填写原因 reason")
        with review_store.connect() as db:
            row = db.execute(
                "SELECT * FROM survey_orders WHERE order_no=?", (order_no,)
            ).fetchone()
            if row is None:
                raise ReviewError(f"复测作业单 {order_no} 不存在", 404)
            order = self.serialize_order(dict(row))
            if order["status"] == ORDER_DONE:
                raise ReviewError(f"作业单 {order_no} 已完成实测，不能再退回剪口")
            entry = next((s for s in order["scope"] if s.get("cut_code") == cut_code), None)
            if entry is None:
                raise ReviewError(f"作业单 {order_no} 的联合范围中没有剪口 {cut_code}")
            if entry.get("state") == SCOPE_RETURNED:
                raise ReviewError(f"剪口 {cut_code} 已从作业单 {order_no} 退回，不能重复退回")
            if entry.get("state") == SCOPE_MEASURED:
                raise ReviewError(f"剪口 {cut_code} 已完成实测，不能退回")

            now = now_text()
            entry["state"] = SCOPE_RETURNED
            entry["return_reason"] = reason
            entry["returned_at"] = now
            entry["returned_by"] = returned_by or "复查批次"
            changes = order["scope_changes"]
            changes.append({
                "at": now,
                "action": "return_cut",
                "cut_code": cut_code,
                "reason": reason,
                "by": returned_by or "复查批次",
                "source_correction": source_correction,
                "remaining_codes": [s["cut_code"] for s in order["scope"] if s.get("state") == SCOPE_VALID],
                "message": (
                    f"剪口 {cut_code} 因更正/复查原因被退回；"
                    f"剩余可测地点：{'、'.join(s['cut_code'] for s in order['scope'] if s.get('state') == SCOPE_VALID) or '无'}"
                ),
            })
            remaining = [s for s in order["scope"] if s.get("state") == SCOPE_VALID]
            new_status = order["status"]
            if not remaining:
                # 范围清空：原作业单无法继续，需要重新领工/重新预约。
                new_status = ORDER_PENDING
            db.execute(
                "UPDATE survey_orders SET scope=?, scope_changes=?, status=?, updated_at=? WHERE order_no=?",
                (_dumps(order["scope"]), _dumps(changes), new_status, now, order_no),
            )

        order = self.get_order(order_no)
        return {
            "ok": True,
            "message": (
                f"剪口 {cut_code} 已从作业单 {order_no} 的联合范围退回；"
                + (
                    f"班组可在原作业单内缩小范围继续测 {'、'.join(order['remaining_codes'])}，无需重新领工"
                    if order["can_continue"]
                    else "联合范围已清空，班组需要重新领工或凭新回执重新预约"
                )
            ),
            "order": order,
            "can_continue": order["can_continue"],
            "needs_reclaim": order["needs_reclaim"],
            "remaining_codes": order["remaining_codes"],
        }

    def return_cut_for_correction(
        self, batch_no: str, cut_code: str, reason: str, returned_by: str, correction_no: str
    ) -> list[dict[str, Any]]:
        """更正到达时，把该剪口从本批次所有进行中作业单的范围里退回。"""
        affected: list[dict[str, Any]] = []
        for order in self.list_orders(batch_no=batch_no):
            if order["status"] not in ACTIVE_STATUSES:
                continue
            if not any(s.get("cut_code") == cut_code and s.get("state") == SCOPE_VALID
                       for s in order["scope"]):
                continue
            result = self.return_cut(
                order["order_no"], cut_code, reason,
                returned_by=returned_by, source_correction=correction_no,
            )
            affected.append({
                "order_no": order["order_no"],
                "can_continue": result["can_continue"],
                "needs_reclaim": result["needs_reclaim"],
                "remaining_codes": result["remaining_codes"],
                "message": result["message"],
            })
        return affected

    # ------------------------------------------------------------- 实测回填
    def measure(self, order_no: str, payload: dict[str, Any]) -> dict[str, Any]:
        readings_in = payload.get("readings") or []
        if not readings_in:
            raise ReviewError("请至少回填一条实测读数 readings")
        measured_by = str(payload.get("measured_by") or "").strip() or "光照复测班组"
        measured_at = str(payload.get("measured_at") or "").strip() or now_text()

        with review_store.connect() as db:
            row = db.execute(
                "SELECT * FROM survey_orders WHERE order_no=?", (order_no,)
            ).fetchone()
            if row is None:
                raise ReviewError(f"复测作业单 {order_no} 不存在", 404)
            order = self.serialize_order(dict(row))
            if order["status"] not in (ORDER_CLAIMED, ORDER_MEASURING):
                raise ReviewError(f"作业单 {order_no} 当前状态为「{order['status']}」，领工后才能回填实测")

            errors: list[dict[str, str]] = []
            by_code = {r.get("cut_code"): r for r in readings_in}
            for code, reading in by_code.items():
                entry = next((s for s in order["scope"] if s.get("cut_code") == code), None)
                if entry is None:
                    errors.append({"cut_code": code, "message": f"剪口 {code} 不在作业单 {order_no} 的范围中"})
                elif entry.get("state") == SCOPE_RETURNED:
                    errors.append({"cut_code": code, "message": f"剪口 {code} 已退回，不能回填实测范围"})
                elif not str(reading.get("light_intensity") or "").strip():
                    errors.append({"cut_code": code, "message": f"剪口 {code} 缺少光照强度读数"})
            if errors:
                return {"ok": False, "message": "实测回填被拒绝：部分地点不可测或读数不完整", "errors": errors}

            reading_records = list(order["readings"])
            measured_cuts: list[str] = []
            new_records: list[dict[str, Any]] = []
            for code, reading in by_code.items():
                entry = next(s for s in order["scope"] if s.get("cut_code") == code)
                record = {
                    "cut_code": code,
                    "light_intensity": str(reading.get("light_intensity")).strip(),
                    "shade": str(reading.get("shade") or "").strip(),
                    "note": str(reading.get("note") or "").strip(),
                    "measured_by": measured_by,
                    "measured_at": measured_at,
                }
                entry["state"] = SCOPE_MEASURED
                entry["measured"] = True
                entry["reading"] = record
                measured_cuts.append(code)
                new_records.append(record)
                reading_records.append(record)

            effective = [s for s in order["scope"] if s.get("state") != SCOPE_RETURNED]
            all_measured = all(s.get("state") == SCOPE_MEASURED for s in effective)
            new_status = ORDER_DONE if all_measured else ORDER_MEASURING
            feedback_payload = {
                "order_no": order_no,
                "batch_no": order["batch_no"],
                "receipt_no": order["receipt_no"],
                "measured_cuts": measured_cuts,
                "measured_by": measured_by,
                "measured_at": measured_at,
                "readings": [r for r in reading_records if r["cut_code"] in measured_cuts],
                "reported_to": "修剪班",
                "message": f"作业单 {order_no} 实际测到范围：{'、'.join(measured_cuts)}，已回给修剪班",
            }
            now = now_text()
            db.execute(
                "UPDATE survey_orders SET scope=?, readings=?, status=?, feedback_at=?, updated_at=? WHERE order_no=?",
                (_dumps(order["scope"]), _dumps(reading_records), new_status, now, now, order_no),
            )
            db.execute(
                "INSERT INTO survey_feedback (order_no, batch_no, receipt_no, measured_cuts, payload, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    order_no, order["batch_no"], order["receipt_no"],
                    _dumps(measured_cuts), _dumps(feedback_payload), now,
                ),
            )

        # 联动光照条件模块：把实地复测读数落为正式光照记录。
        light_records: list[dict[str, Any]] = []
        light_errors: list[str] = []
        try:
            from app.services.light_condition import LightConditionService

            light_service = LightConditionService()
            for record in new_records:
                values = {
                    "记录编号": f"LIGH-RT-{order_no.split('-')[-1]}-{record['cut_code']}",
                    "古树编号": order["tree_code"],
                    "光照强度": record["light_intensity"],
                    "遮阴程度": record.get("shade") or "实地复测",
                    "遮挡物类型": f"复查回执 {order['receipt_no']} 联合复测",
                    "影响评估": f"作业单 {order_no} 实测剪口{record['cut_code']}；实测范围已回修剪班",
                    "记录人": measured_by,
                    "记录日期": measured_at[:10],
                }
                entry, missing = light_service.create_entry(values)
                if entry is not None:
                    light_records.append({"id": entry["id"], "记录编号": entry.get("记录编号")})
                else:
                    light_errors.append(f"光照记录写入失败：缺少 {'、'.join(missing)}")
        except Exception as exc:  # 光照模块联动失败不回滚作业实测
            light_errors.append(str(exc))

        order = self.get_order(order_no)
        return {
            "ok": True,
            "message": feedback_payload["message"],
            "order": order,
            "feedback": feedback_payload,
            "light_records": light_records,
            "light_errors": light_errors,
        }


light_survey_service = LightSurveyService()
