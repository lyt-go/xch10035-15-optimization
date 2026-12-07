"""修剪记录逐笔复查批次 + 光照联合复测的端到端业务场景测试。

完整复现验收故事：
养护员选 A/B/C 三处剪口建批 → 批量确认（A 通过、B 错号失败、C 初始通过）
→ 凭 R1 回执预约 A+C 联合日照复测 → 班组领工 → C 的愈合不良更正到达并退回 C
→ 作业列表显示班组可缩小范围继续测 A（无需重新领工）→ A 实测范围回修剪班
→ 回批次核对 C 的续办原因与 A 的原回执 → A 拒绝重新登记 → B 更正后原批次续做
→ C 更正后重新核查，旧结论经办人可回查且 C 只有一份当前有效结果。
"""
from __future__ import annotations

import os
import sys
import tempfile

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def fresh_client():
    """每个测试使用独立临时数据库并热重载 app 包。"""
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    old_db = os.environ.get("WORKBENCH_DB")
    os.environ["WORKBENCH_DB"] = path

    for mod in list(sys.modules):
        if mod.startswith("app"):
            del sys.modules[mod]

    from app.main import app

    client = TestClient(app)
    yield client

    if old_db is not None:
        os.environ["WORKBENCH_DB"] = old_db
    else:
        os.environ.pop("WORKBENCH_DB", None)
    try:
        os.unlink(path)
    except OSError:
        pass


def post(client, path, payload):
    resp = client.post(path, json=payload)
    assert resp.status_code == 200, f"{path} -> {resp.status_code}: {resp.text}"
    return resp.json()


def get(client, path):
    resp = client.get(path)
    assert resp.status_code == 200, f"GET {path} -> {resp.status_code}: {resp.text}"
    return resp.json()


class TestReviewBatchNarrative:
    def test_abc_full_workflow(self, fresh_client: TestClient):
        client = fresh_client

        # ---------- 0. 剪口台账：A/B/C 在同一树冠 TREE-0002 ----------
        cuts = get(client, "/api/pruning-review/cuts")["items"]
        cut_map = {c["cut_code"]: c for c in cuts}
        assert {"A", "B", "C"} <= set(cut_map)
        assert all(cut_map[c]["tree_code"] == "TREE-0002" for c in ("A", "B", "C"))
        # B 的申报编号、现场标牌、台账编号三者不一致（错号伏笔）
        assert cut_map["B"]["declared_code"] != cut_map["B"]["site_tag"]
        assert cut_map["B"]["declared_code"] != cut_map["B"]["ledger_code"]

        # ---------- 1. 养护员选 A、B、C 提交复查批次 ----------
        created = post(client, "/api/pruning-review/batches", {
            "cut_codes": ["A", "B", "C"],
            "maintainer": "林养护",
            "remark": "三处剪口逐笔复查",
        })
        assert created["ok"] is True
        batch_no = created["batch"]["batch_no"]
        assert batch_no.startswith("RB-")
        assert created["batch"]["status"] == "草稿"
        assert [i["cut_code"] for i in created["batch"]["items"]] == ["A", "B", "C"]

        # ---------- 2. 批量确认：每处剪口各有结果与失败原因 ----------
        confirmed = post(client, f"/api/pruning-review/batches/{batch_no}/confirm", {
            "checker": "许复查",
            "items": [
                {
                    "cut_code": "A", "passed": True,
                    "conclusion": "剪口A愈合良好，愈伤环完整，核查通过",
                    "checker": "许复查",
                },
                {
                    "cut_code": "B", "passed": False,
                    "conclusion": "剪口编号与现场标牌、台账不符",
                    "failure_reason": "错号：申报编号 PRUN-CUT-B 与现场标牌 CUT-B-07、"
                                      "修剪台账 PRUN-2026-1108-B 均不一致，无法逐笔对应",
                    "checker": "许复查",
                },
                {
                    "cut_code": "C", "passed": True,
                    "conclusion": "剪口C初查愈合良好，暂未见异常",
                    "checker": "钱复查",  # C 旧结论经办人
                },
            ],
        })
        assert confirmed["ok"] is True
        receipt_v1 = confirmed["receipt_no"]
        assert receipt_v1 == f"{batch_no}-R1"
        assert confirmed["summary"] == {"total": 3, "passed": 2, "failed": 1}

        batch = get(client, f"/api/pruning-review/batches/{batch_no}")
        assert batch["status"] == "已确认"
        items = {i["cut_code"]: i for i in batch["items"]}
        assert items["A"]["state"] == "通过"
        assert items["B"]["state"] == "失败"
        assert "错号" in items["B"]["failure_reason"]
        assert "CUT-B-07" in items["B"]["failure_reason"]
        assert items["C"]["state"] == "通过"
        # 原回执逐笔快照完整保存 A/B/C 各自结果
        r1 = batch["receipts"][0]
        assert r1["version"] == 1 and r1["receipt_no"] == receipt_v1
        r1_map = {it["cut_code"]: it for it in r1["snapshot"]["items"]}
        assert r1_map["A"]["passed"] is True and r1_map["A"]["checker"] == "许复查"
        assert r1_map["B"]["passed"] is False and "错号" in r1_map["B"]["failure_reason"]
        assert r1_map["C"]["passed"] is True and r1_map["C"]["checker"] == "钱复查"
        # 通过结论回写既有修剪记录状态机（复查完成）；错号的 B 不推进状态
        assert get(client, "/api/pruning_record/4")["status"] == "已复查"  # A
        assert get(client, "/api/pruning_record/6")["status"] == "已复查"  # C 初始结果
        assert get(client, "/api/pruning_record/5")["status"] == "已修剪"  # B 错号未完成

        # ---------- 3. 用 A 与 C 的初始结果预约一次联合日照复测 ----------
        booked = post(client, "/api/light-surveys/book", {
            "receipt_no": receipt_v1,
            "booker": "林养护",
            "planned_date": "2026-12-08",
            "remark": "A、C 同属 TREE-0002 树冠，联合复测",
        })
        assert booked["ok"] is True
        order = booked["order"]
        order_no = order["order_no"]
        assert order_no.startswith("LS-")
        assert order["status"] == "待领工"
        assert order["tree_code"] == "TREE-0002"
        assert order["receipt_no"] == receipt_v1
        assert order["remaining_codes"] == ["A", "C"]
        assert {s["cut_code"] for s in order["scope"]} == {"A", "C"}
        # A 的初始结果被作业单引用（验收使用标记）
        batch = get(client, f"/api/pruning-review/batches/{batch_no}")
        a_item = next(i for i in batch["items"] if i["cut_code"] == "A")
        a_check = next(c for c in a_item["check_history"] if c["receipt_no"] == receipt_v1)
        assert a_check["acceptance_used"] == order_no

        # 同一回执不得重复预约
        dup = client.post("/api/light-surveys/book", json={"receipt_no": receipt_v1})
        assert dup.status_code == 400
        assert "已预约" in dup.json()["detail"]

        # ---------- 4. 班组领走整片树冠复测任务 ----------
        claimed = post(client, f"/api/light-surveys/{order_no}/claim", {
            "team": "树冠光照复测一班",
            "leader": "冯测光",
            "claimed_by": "冯测光",
        })
        assert claimed["ok"] is True
        assert claimed["order"]["status"] == "已领工"
        assert claimed["order"]["team"] == "树冠光照复测一班"
        # 重复领工被拒
        again = client.post(f"/api/light-surveys/{order_no}/claim",
                            json={"team": "树冠光照复测一班"})
        assert again.status_code == 400

        # ---------- 5. C 的愈合不良更正抵达，C 被退回 ----------
        corr = post(client, f"/api/pruning-review/batches/{batch_no}/corrections", {
            "cut_code": "C",
            "kind": "healing_poor",
            "title": "剪口C愈合不良更正",
            "detail": "现场复核发现 C 剪口韧皮部发黑、愈伤组织未形成，更正为愈合不良",
            "arrived_by": "郑修剪",
            "correction_no": "CORR-C-2026-001",
        })
        assert corr["ok"] is True
        # 旧结论经办人可回查
        assert corr["old_conclusion"]["checker"] == "钱复查"
        assert corr["old_conclusion"]["receipt_no"] == receipt_v1
        assert "钱复查" in corr["old_conclusion"]["trace_hint"]
        # 联动把 C 从已领工作业单退回，A 仍可测
        returns = corr["survey_returns"]
        assert len(returns) == 1
        assert returns[0]["order_no"] == order_no
        assert returns[0]["remaining_codes"] == ["A"]
        assert returns[0]["can_continue"] is True
        assert returns[0]["needs_reclaim"] is False
        # 关联修剪记录状态被推进为愈合不良
        pruning_c = get(client, "/api/pruning_record/6")
        assert pruning_c["status"] == "愈合不良"

        # ---------- 6. 刷新光照条件作业列表：班组可缩小范围继续测 A ----------
        jobs = get(client, "/api/light-surveys")["items"]
        assert len(jobs) == 1
        job = jobs[0]
        assert job["order_no"] == order_no
        assert job["status"] == "已领工"  # 原班组、原作业单仍然有效
        assert job["team"] == "树冠光照复测一班"
        assert job["remaining_codes"] == ["A"]
        assert job["can_continue"] is True
        assert job["needs_reclaim"] is False
        c_scope = next(s for s in job["scope"] if s["cut_code"] == "C")
        assert c_scope["state"] == "已退回"
        assert "愈合不良" in c_scope["return_reason"]
        a_scope = next(s for s in job["scope"] if s["cut_code"] == "A")
        assert a_scope["state"] == "有效"
        # 退回的 C 不能回填实测
        bad_measure = client.post(f"/api/light-surveys/{order_no}/measure", json={
            "measured_by": "冯测光",
            "readings": [{"cut_code": "C", "light_intensity": "10000lux"}],
        })
        assert bad_measure.json()["ok"] is False
        assert "已退回" in str(bad_measure.json()["errors"])

        # ---------- 7. 班组实测 A，实际范围回给修剪班 ----------
        measured = post(client, f"/api/light-surveys/{order_no}/measure", {
            "measured_by": "冯测光",
            "readings": [
                {"cut_code": "A", "light_intensity": "62000lux(正午)",
                 "shade": "回缩后无遮挡", "note": "东南侧上层剪口光照恢复"},
            ],
        })
        assert measured["ok"] is True
        order_done = measured["order"]
        assert order_done["status"] == "已完成"
        assert [s["cut_code"] for s in order_done["measured_scope"]] == ["A"]
        assert measured["feedback"]["measured_cuts"] == ["A"]
        assert measured["feedback"]["reported_to"] == "修剪班"
        # 光照条件模块落了实地复测记录
        light_rows = get(client, "/api/light_condition?size=200")["items"]
        rt_rows = [r for r in light_rows if str(r.get("记录编号", "")).startswith("LIGH-RT-")]
        assert any(r.get("古树编号") == "TREE-0002" and "A" in str(r.get("记录编号")) for r in rt_rows)

        # ---------- 8. 回修剪复查批次核对 C 的续办原因与 A 的原回执 ----------
        batch = get(client, f"/api/pruning-review/batches/{batch_no}")
        assert batch["status"] == "续办中"
        items = {i["cut_code"]: i for i in batch["items"]}
        assert items["C"]["state"] == "待续办"
        assert "CORR-C-2026-001" in items["C"]["continue_reason"]
        assert "愈合不良" in items["C"]["continue_reason"]
        # C 的旧结论留在历史里且被标记作废，经办人钱复查可回查
        c_history = items["C"]["check_history"]
        old_c = next(c for c in c_history if c["receipt_no"] == receipt_v1)
        assert old_c["checker"] == "钱复查"
        assert old_c["superseded"] is True
        assert old_c["usable"] is False
        assert old_c["superseded_by"] == "CORR-C-2026-001"
        # A 的原回执完好：A 仍是 R1 通过，未被任何后续更正抹掉
        assert items["A"]["state"] == "通过"
        assert items["A"]["current_check"]["receipt_no"] == receipt_v1
        assert items["A"]["current_check"]["superseded"] is False
        r1_again = next(r for r in batch["receipts"] if r["version"] == 1)
        a_in_r1 = next(i for i in r1_again["snapshot"]["items"] if i["cut_code"] == "A")
        assert a_in_r1["passed"] is True
        assert a_in_r1["checker"] == "许复查"
        # 实测范围反馈挂在批次上
        fb = batch["survey_feedback"]
        assert len(fb) == 1 and fb[0]["measured_cuts"] == ["A"]

        # ---------- 9. A 不能被重新登记为另一笔复查（原批次续做拒绝 A） ----------
        guard = post(client, f"/api/pruning-review/batches/{batch_no}/continue", {
            "checker": "许复查",
            "items": [{"cut_code": "A", "passed": True, "conclusion": "试图把 A 再登记一笔"}],
        })
        assert guard["ok"] is False
        a_result = next(r for r in guard["results"] if r["cut_code"] == "A")
        assert a_result["ok"] is False
        assert receipt_v1 in a_result["message"]
        assert order_no in a_result["message"]
        assert "不能重新登记" in a_result["message"]
        # 另开新批次选 A / C 同样被拒（只能回原批次续做）
        new_a = client.post("/api/pruning-review/batches", json={"cut_codes": ["A"]})
        assert new_a.status_code == 400
        assert "A" in new_a.json()["detail"]
        new_c = client.post("/api/pruning-review/batches", json={"cut_codes": ["C"]})
        assert new_c.status_code == 400
        assert batch_no in new_c.json()["detail"]

        # ---------- 10. B 的错号更正到达，只续做 B；A 的完结不受影响 ----------
        b_corr = post(client, f"/api/pruning-review/batches/{batch_no}/corrections", {
            "cut_code": "B",
            "kind": "number_fix",
            "title": "剪口B错号更正",
            "detail": "现场标牌为 CUT-B-07，对应修剪台账编号 PRUN-2026-1108-B，原申报编号 PRUN-CUT-B 有误",
            "arrived_by": "郑修剪",
            "correction_no": "CORR-B-2026-002",
            "corrected_code": "PRUN-2026-1108-B",
        })
        assert b_corr["ok"] is True
        b_continue = post(client, f"/api/pruning-review/batches/{batch_no}/continue", {
            "checker": "许复查",
            "items": [{
                "cut_code": "B", "passed": True,
                "conclusion": "编号已更正为台账 PRUN-2026-1108-B（现场标牌 CUT-B-07），三者对应一致，剪口愈合良好",
                "checker": "许复查", "corrected_code": "PRUN-2026-1108-B",
            }],
        })
        assert b_continue["ok"] is True
        receipt_r2 = b_continue["receipt_no"]
        assert receipt_r2 == f"{batch_no}-R2"
        assert all(r["cut_code"] == "B" for r in b_continue["batch"]["receipts"][-1]["snapshot"]["items"])
        # B 续做通过后，对应修剪记录推进到已复查
        assert get(client, "/api/pruning_record/5")["status"] == "已复查"
        batch = get(client, f"/api/pruning-review/batches/{batch_no}")
        items = {i["cut_code"]: i for i in batch["items"]}
        assert items["B"]["state"] == "通过"
        # R1 原回执里 B 的失败记录仍在；A 的 R1 完结原样保留
        r1 = next(r for r in batch["receipts"] if r["version"] == 1)
        b_in_r1 = next(i for i in r1["snapshot"]["items"] if i["cut_code"] == "B")
        assert b_in_r1["passed"] is False and "错号" in b_in_r1["failure_reason"]
        assert items["A"]["current_check"]["receipt_no"] == receipt_v1
        assert len(batch["receipts"]) == 2

        # ---------- 11. C 按更正重新核查：只有一份当前有效结果，旧经办人可回查 ----------
        c_continue = post(client, f"/api/pruning-review/batches/{batch_no}/continue", {
            "checker": "钱复查",
            "items": [{
                "cut_code": "C", "passed": False,
                "conclusion": "更正属实：C 剪口愈合不良，需二次清创处理并持续观察",
                "failure_reason": "愈合不良更正核验属实（CORR-C-2026-001）",
                "checker": "钱复查",
            }],
        })
        assert c_continue["ok"] is True
        receipt_r3 = c_continue["receipt_no"]
        assert receipt_r3 == f"{batch_no}-R3"
        batch = get(client, f"/api/pruning-review/batches/{batch_no}")
        c_item = next(i for i in batch["items"] if i["cut_code"] == "C")
        usable_checks = [c for c in c_item["check_history"] if c["usable"] and not c["superseded"]]
        assert len(usable_checks) == 1
        assert usable_checks[0]["receipt_no"] == receipt_r3
        # C 的否定结论（愈合不良属实）回写修剪记录为愈合不良
        assert get(client, "/api/pruning_record/6")["status"] == "愈合不良"
        # 旧结论（钱复查 / R1）仍可回查
        handlers = {(c["receipt_no"], c["checker"]) for c in c_item["check_history"]}
        assert (receipt_v1, "钱复查") in handlers
        # C 的终态是否定结论（愈合不良属实），批次保留续办/跟踪状态；A 的原回执始终是 R1
        assert batch["status"] == "续办中"
        a_item = next(i for i in batch["items"] if i["cut_code"] == "A")
        assert a_item["current_check"]["receipt_no"] == receipt_v1
        assert [r["version"] for r in batch["receipts"]] == [1, 2, 3]

        # ---------- 12. 资源不存在返回 404 ----------
        assert client.get("/api/pruning-review/batches/RB-NOPE").status_code == 404
        assert client.get("/api/light-surveys/LS-NOPE").status_code == 404


class TestReviewBatchAutoConfirm:
    def test_auto_confirm_detects_wrong_number(self, fresh_client: TestClient):
        """不传核查明细时按台账自动逐笔核查：B 自动判错号，A/C 通过。"""
        client = fresh_client
        created = post(client, "/api/pruning-review/batches", {"cut_codes": ["A", "B", "C"]})
        batch_no = created["batch"]["batch_no"]
        confirmed = post(client, f"/api/pruning-review/batches/{batch_no}/confirm", {})
        assert confirmed["ok"] is True
        batch = get(client, f"/api/pruning-review/batches/{batch_no}")
        items = {i["cut_code"]: i for i in batch["items"]}
        assert items["A"]["state"] == "通过"
        assert items["C"]["state"] == "通过"
        assert items["B"]["state"] == "失败"
        assert "错号" in items["B"]["failure_reason"]
        # A/C 自动通过后修剪记录进入已复查，B 保持已修剪
        assert get(client, "/api/pruning_record/4")["status"] == "已复查"
        assert get(client, "/api/pruning_record/6")["status"] == "已复查"
        assert get(client, "/api/pruning_record/5")["status"] == "已修剪"
        # 首次确认后不能再次确认
        again = client.post(f"/api/pruning-review/batches/{batch_no}/confirm", json={})
        assert again.status_code == 400

    def test_confirm_requires_every_cut_result(self, fresh_client: TestClient):
        """批量确认必须覆盖所选每一处剪口，不能只确认部分。"""
        client = fresh_client
        created = post(client, "/api/pruning-review/batches", {"cut_codes": ["A", "B", "C"]})
        batch_no = created["batch"]["batch_no"]
        resp = client.post(f"/api/pruning-review/batches/{batch_no}/confirm", json={
            "items": [{"cut_code": "A", "passed": True, "conclusion": "ok"}],
        })
        assert resp.status_code == 400
        assert "缺少" in resp.json()["detail"]

    def test_book_requires_valid_receipt_and_cannot_book_returned_cut(
        self, fresh_client: TestClient
    ):
        """不存在的回执不能预约；C 结论被更正作废后不能用旧回执把 C 纳入预约。"""
        client = fresh_client
        missing = client.post("/api/light-surveys/book", json={"receipt_no": "RB-X-R1"})
        assert missing.status_code == 404

        created = post(client, "/api/pruning-review/batches", {"cut_codes": ["A", "B", "C"]})
        batch_no = created["batch"]["batch_no"]
        confirmed = post(client, f"/api/pruning-review/batches/{batch_no}/confirm", {
            "items": [
                {"cut_code": "A", "passed": True, "conclusion": "A ok", "checker": "许复查"},
                {"cut_code": "B", "passed": False, "failure_reason": "错号", "checker": "许复查"},
                {"cut_code": "C", "passed": True, "conclusion": "C 初查 ok", "checker": "钱复查"},
            ],
        })
        r1 = confirmed["receipt_no"]
        booked = post(client, "/api/light-surveys/book", {"receipt_no": r1})
        order_no = booked["order"]["order_no"]
        post(client, f"/api/light-surveys/{order_no}/claim", {"team": "复测一班"})
        # C 更正退回
        post(client, f"/api/pruning-review/batches/{batch_no}/corrections", {
            "cut_code": "C", "kind": "healing_poor",
            "title": "C 愈合不良更正", "detail": "愈合不良", "arrived_by": "郑修剪",
        })
        # 先把剩余可测的 A 实测完成，闭合第一张作业单
        m = post(client, f"/api/light-surveys/{order_no}/measure", {
            "measured_by": "冯测光",
            "readings": [{"cut_code": "A", "light_intensity": "60000lux"}],
        })
        assert m["order"]["status"] == "已完成"
        # 用旧回执显式预约 C：当前 C 结论已被更正作废，拒绝
        resp = client.post("/api/light-surveys/book", json={
            "receipt_no": r1, "cut_codes": ["C"],
        })
        assert resp.status_code == 400
        assert "C" in resp.json()["detail"]

    def test_survey_list_and_batch_list_endpoints(self, fresh_client: TestClient):
        client = fresh_client
        batches = get(client, "/api/pruning-review/batches")["items"]
        assert batches == []
        surveys = get(client, "/api/light-surveys")["items"]
        assert surveys == []
