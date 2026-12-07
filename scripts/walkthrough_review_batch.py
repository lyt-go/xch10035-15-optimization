#!/usr/bin/env python3
"""修剪复查批次 · A/B/C 验收场景的端到端走查脚本（仅用标准库）。

用法：
    # 先启动后端（可指定独立库）：
    WORKBENCH_DB=/tmp/review-walkthrough.sqlite3 \
        /workspace/backend/.venv/bin/uvicorn app.main:app \
        --app-dir /workspace/backend --host 127.0.0.1 --port 8000
    # 再运行：
    python3 /workspace/scripts/walkthrough_review_batch.py

脚本按题述顺序执行：
  1. 养护员选 A/B/C 建复查批次，批量确认（A 通过、B 错号、C 初始通过）并保存 R1 回执；
  2. 用 A+C 初始结果凭 R1 回执预约联合日照复测；
  3. 班组领工；C 的愈合不良更正到达，C 被退回作业单；
  4. 刷新光照作业列表，确认班组可在原作业单缩小范围继续测 A（无需重新领工）；
  5. 实测 A，范围回给修剪班；
  6. 回批次核对 C 的续办原因与 A 的原回执；
  7. 验证 A 不能被重新登记；B 更正后原批次续做且不抹掉 A；C 重查后只有一份当前有效结果。
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
RUN_TAG = datetime.now().strftime("%H%M%S")

_checks_passed = 0


def call(method: str, path: str, payload: dict | None = None, expect_ok: bool = True):
    url = f"{BASE_URL}{path}"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            status = resp.status
    except urllib.error.HTTPError as exc:
        body = json.loads(exc.read().decode("utf-8"))
        status = exc.code
    if expect_ok and status >= 400:
        raise AssertionError(f"{method} {path} 意外失败 HTTP {status}: {body}")
    return status, body


def check(name: str, condition: bool, detail: str = "") -> None:
    global _checks_passed
    if not condition:
        print(f"  ❌ 断言失败：{name} {detail}")
        raise SystemExit(1)
    _checks_passed += 1
    print(f"  ✅ {name}" + (f" — {detail}" if detail else ""))


def stage(title: str) -> None:
    print(f"\n{'=' * 72}\n{title}\n{'=' * 72}")


def main() -> None:
    # 健康检查（等待服务起来）
    for _ in range(30):
        try:
            _, health = call("GET", "/api/health", expect_ok=False)
            if health.get("ok"):
                break
        except Exception:
            pass
        time.sleep(0.5)
    else:
        raise SystemExit(f"后端未就绪：{BASE_URL}/api/health")
    print(f"已连接后端 {BASE_URL}")

    # ------------------------------------------------------------ 0. 台账
    stage("阶段 0｜读取剪口台账 A/B/C")
    _, cuts_resp = call("GET", "/api/pruning-review/cuts")
    cuts = {c["cut_code"]: c for c in cuts_resp["items"]}
    check("台账含 A/B/C", {"A", "B", "C"} <= set(cuts))
    check("A/B/C 同属 TREE-0002 树冠",
          all(cuts[c]["tree_code"] == "TREE-0002" for c in ("A", "B", "C")))
    print(f"  A={cuts['A']['location']}")
    print(f"  B 申报={cuts['B']['declared_code']} 标牌={cuts['B']['site_tag']} 台账={cuts['B']['ledger_code']}")
    print(f"  C={cuts['C']['location']}（初始经办人 {cuts['C']['initial_checker']}）")

    # ------------------------------------------------------------ 1. 建批+批量确认
    stage("阶段 1｜养护员选 A、B、C 提交复查并批量确认，保存批次回执")
    _, created = call("POST", "/api/pruning-review/batches", {
        "cut_codes": ["A", "B", "C"],
        "maintainer": "林养护",
        "remark": "A/B/C 三处剪口逐笔复查（验收走查）",
    })
    batch_no = created["batch"]["batch_no"]
    print(f"  批次号：{batch_no}")
    check("批次建立为草稿", created["batch"]["status"] == "草稿")

    _, confirmed = call("POST", f"/api/pruning-review/batches/{batch_no}/confirm", {
        "checker": "许复查",
        "items": [
            {"cut_code": "A", "passed": True,
             "conclusion": "剪口A愈合良好，愈伤环完整，核查通过", "checker": "许复查"},
            {"cut_code": "B", "passed": False,
             "conclusion": "剪口编号与现场标牌、台账不符",
             "failure_reason": "错号：申报编号 PRUN-CUT-B 与现场标牌 CUT-B-07、"
                               "修剪台账 PRUN-2026-1108-B 均不一致，无法逐笔对应",
             "checker": "许复查"},
            {"cut_code": "C", "passed": True,
             "conclusion": "剪口C初查愈合良好，暂未见异常", "checker": "钱复查"},
        ],
    })
    receipt_r1 = confirmed["receipt_no"]
    print(f"  首次批次回执：{receipt_r1}，汇总 {confirmed['summary']}")
    check("回执 R1 已保存", receipt_r1 == f"{batch_no}-R1")
    check("部分失败被如实记录", confirmed["summary"] == {"total": 3, "passed": 2, "failed": 1})

    _, batch_resp = call("GET", f"/api/pruning-review/batches/{batch_no}")
    items = {i["cut_code"]: i for i in batch_resp["items"]}
    check("A 独立结果=通过", items["A"]["state"] == "通过")
    check("B 独立结果=失败且有错号原因",
          items["B"]["state"] == "失败" and "错号" in items["B"]["failure_reason"])
    check("C 独立初始结果=通过（经办人钱复查）",
          items["C"]["state"] == "通过" and items["C"]["current_check"]["checker"] == "钱复查")

    _, prun_a = call("GET", "/api/pruning_record/4")
    _, prun_b = call("GET", "/api/pruning_record/5")
    _, prun_c = call("GET", "/api/pruning_record/6")
    check("A 的修剪记录回写为「已复查」", prun_a["status"] == "已复查", prun_a["status"])
    check("C 初始通过后修剪记录为「已复查」", prun_c["status"] == "已复查", prun_c["status"])
    check("B 错号未推进修剪状态（仍「已修剪」）", prun_b["status"] == "已修剪", prun_b["status"])

    # ------------------------------------------------------------ 2. 联合预约
    stage("阶段 2｜用 A 与 C 的初始结果凭 R1 回执预约联合日照复测")
    _, booked = call("POST", "/api/light-surveys/book", {
        "receipt_no": receipt_r1, "booker": "林养护", "planned_date": "2026-12-08",
        "remark": "A、C 同树冠联合复测",
    })
    order = booked["order"]
    order_no = order["order_no"]
    print(f"  复测作业单：{order_no}（{order['canopy_scope']}）")
    check("联合范围初始为 A+C", order["remaining_codes"] == ["A", "C"], str(order["remaining_codes"]))
    check("作业单状态=待领工", order["status"] == "待领工")

    # ------------------------------------------------------------ 3. 领工 + C 退回
    stage("阶段 3｜班组领工；C 的愈合不良更正抵达，C 被退回")
    _, claimed = call("POST", f"/api/light-surveys/{order_no}/claim", {
        "team": "树冠光照复测一班", "leader": "冯测光", "claimed_by": "冯测光",
    })
    print(f"  班组领工：{claimed['order']['team']} / 负责人 {claimed['order']['leader']}")
    check("作业单变为已领工", claimed["order"]["status"] == "已领工")

    corr_c_no = f"CORR-C-{RUN_TAG}"
    _, corr = call("POST", f"/api/pruning-review/batches/{batch_no}/corrections", {
        "cut_code": "C", "kind": "healing_poor",
        "title": "剪口C愈合不良更正",
        "detail": "现场复核 C 剪口韧皮部发黑、愈伤组织未形成，更正为愈合不良",
        "arrived_by": "郑修剪", "correction_no": corr_c_no,
    })
    print(f"  更正单：{corr['correction_no']}；旧结论经办人：{corr['old_conclusion']['checker']}")
    check("旧结论经办人可回查（钱复查/R1）",
          corr["old_conclusion"]["checker"] == "钱复查"
          and corr["old_conclusion"]["receipt_no"] == receipt_r1)
    _, prun_c_corr = call("GET", "/api/pruning_record/6")
    check("C 更正联动既有修剪记录为「愈合不良」", prun_c_corr["status"] == "愈合不良", prun_c_corr["status"])
    ret = corr["survey_returns"][0]
    print(f"  作业单联动退回 C：剩余地点 {ret['remaining_codes']}，"
          f"可继续={ret['can_continue']}，需重新领工={ret['needs_reclaim']}")
    check("联合单缩小到只剩 A", ret["remaining_codes"] == ["A"])
    check("班组可在原单继续测 A，无需重新领工",
          ret["can_continue"] is True and ret["needs_reclaim"] is False)

    # ------------------------------------------------------------ 4. 刷新作业列表
    stage("阶段 4｜刷新光照条件作业列表，判断能否缩小范围续测 A")
    _, jobs_resp = call("GET", "/api/light-surveys")
    jobs = jobs_resp["items"]
    job = next(j for j in jobs if j["order_no"] == order_no)
    print(f"  作业列表共 {len(jobs)} 张；本单状态={job['status']}，班组={job['team']}")
    print(f"  有效范围={job['remaining_codes']}；退回记录="
          f"{[(s['cut_code'], s['state']) for s in job['scope']]}")
    check("列表中本单仍由原班组持有（未因退回而作废）",
          job["status"] == "已领工" and job["team"] == "树冠光照复测一班")
    check("列表显示还可以测 A", job["remaining_codes"] == ["A"] and job["can_continue"] is True)
    check("不需要重新领工", job["needs_reclaim"] is False)

    # ------------------------------------------------------------ 5. 实测 A 回传
    stage("阶段 5｜班组在原作业单实测 A，实际测到范围回给修剪班")
    _, measured = call("POST", f"/api/light-surveys/{order_no}/measure", {
        "measured_by": "冯测光",
        "readings": [{"cut_code": "A", "light_intensity": "62000lux(正午)",
                      "shade": "回缩后无遮挡", "note": "东南侧上层剪口光照恢复"}],
    })
    print(f"  实测回执：{measured['message']}")
    print(f"  光照模块新记录：{[r['记录编号'] for r in measured['light_records']]}")
    check("作业单完成", measured["order"]["status"] == "已完成")
    check("实际测到范围=A 并回给修剪班",
          measured["feedback"]["measured_cuts"] == ["A"]
          and measured["feedback"]["reported_to"] == "修剪班")

    # ------------------------------------------------------------ 6. 回批次核对
    stage("阶段 6｜回到修剪复查批次：核对 C 的续办原因与 A 的原回执")
    _, batch_resp = call("GET", f"/api/pruning-review/batches/{batch_no}")
    items = {i["cut_code"]: i for i in batch_resp["items"]}
    print(f"  批次状态：{batch_resp['status']}")
    print(f"  C 续办原因：{items['C']['continue_reason']}")
    check("C 的续办原因记录了更正单号与愈合不良",
          corr_c_no in items["C"]["continue_reason"] and "愈合不良" in items["C"]["continue_reason"])
    old_c = next(c for c in items["C"]["check_history"] if c["receipt_no"] == receipt_r1)
    check("C 旧结论（钱复查）保留且标记作废、可回查",
          old_c["checker"] == "钱复查" and old_c["superseded"] and not old_c["usable"])
    r1 = next(r for r in batch_resp["receipts"] if r["version"] == 1)
    a_r1 = next(i for i in r1["snapshot"]["items"] if i["cut_code"] == "A")
    check("A 的原回执 R1 完好：A 仍通过、经办人许复查",
          items["A"]["current_check"]["receipt_no"] == receipt_r1
          and a_r1["passed"] and a_r1["checker"] == "许复查")
    check("批次挂载了 A 的实测范围反馈",
          any(f["measured_cuts"] == ["A"] for f in batch_resp["survey_feedback"]))

    # ------------------------------------------------------------ 7. 不变量守卫
    stage("阶段 7｜不变量：A 不得重新登记；B 更正只续做 B，不抹掉 A；C 仅一份当前结果")
    status, guard = call("POST", f"/api/pruning-review/batches/{batch_no}/continue", {
        "checker": "许复查",
        "items": [{"cut_code": "A", "passed": True, "conclusion": "试图把 A 再登记一笔复查"}],
    }, expect_ok=False)
    print(f"  强行续做 A → HTTP {status}，ok={guard.get('ok')}，"
          f"结果={guard.get('results', [{}])[0].get('message', guard.get('message'))}")
    check("A 的重复续做被拒绝", guard.get("ok") is False
          and "不能重新登记" in guard["results"][0]["message"])

    status, new_a = call("POST", "/api/pruning-review/batches", {"cut_codes": ["A"]}, expect_ok=False)
    check("另开新批次登记 A 被拒（400）", status == 400 and "A" in new_a["detail"])

    corr_b_no = f"CORR-B-{RUN_TAG}"
    _, _ = call("POST", f"/api/pruning-review/batches/{batch_no}/corrections", {
        "cut_code": "B", "kind": "number_fix", "title": "剪口B错号更正",
        "detail": "现场标牌 CUT-B-07 对应台账 PRUN-2026-1108-B，原申报编号有误",
        "arrived_by": "郑修剪", "correction_no": corr_b_no,
        "corrected_code": "PRUN-2026-1108-B",
    })
    _, b_cont = call("POST", f"/api/pruning-review/batches/{batch_no}/continue", {
        "checker": "许复查",
        "items": [{"cut_code": "B", "passed": True,
                   "conclusion": "编号已更正为 PRUN-2026-1108-B（标牌 CUT-B-07），对应一致，愈合良好",
                   "checker": "许复查", "corrected_code": "PRUN-2026-1108-B"}],
    })
    receipt_r2 = b_cont["receipt_no"]
    print(f"  B 原批次续做完成，续办回执 {receipt_r2}")
    check("B 续做通过", {i["cut_code"]: i for i in b_cont["batch"]["items"]}["B"]["state"] == "通过")
    _, prun_b_done = call("GET", "/api/pruning_record/5")
    check("B 更正续做后修剪记录回写「已复查」", prun_b_done["status"] == "已复查", prun_b_done["status"])

    _, batch_resp = call("GET", f"/api/pruning-review/batches/{batch_no}")
    items = {i["cut_code"]: i for i in batch_resp["items"]}
    r1_now = next(r for r in batch_resp["receipts"] if r["version"] == 1)
    b_r1 = next(i for i in r1_now["snapshot"]["items"] if i["cut_code"] == "B")
    check("R1 中 B 的错号失败记录保留", not b_r1["passed"] and "错号" in b_r1["failure_reason"])
    check("B 的更正没有抹掉 A 的 R1 完结",
          items["A"]["current_check"]["receipt_no"] == receipt_r1
          and items["A"]["state"] == "通过"
          and next(i for i in r1_now["snapshot"]["items"] if i["cut_code"] == "A")["passed"])
    check("回执版本链为 R1（原回执）+ R2（B 续办）",
          [r["version"] for r in batch_resp["receipts"]] == [1, 2])

    # C 按更正重新核查（否定结论），验证唯一当前有效结果与旧经办人回查
    _, c_cont = call("POST", f"/api/pruning-review/batches/{batch_no}/continue", {
        "checker": "钱复查",
        "items": [{"cut_code": "C", "passed": False,
                   "conclusion": "更正属实：C 剪口愈合不良，需二次清创并持续观察",
                   "failure_reason": f"愈合不良更正核验属实（{corr_c_no}）",
                   "checker": "钱复查"}],
    })
    receipt_r3 = c_cont["receipt_no"]
    _, batch_resp = call("GET", f"/api/pruning-review/batches/{batch_no}")
    c_item = next(i for i in batch_resp["items"] if i["cut_code"] == "C")
    usable = [c for c in c_item["check_history"] if c["usable"] and not c["superseded"]]
    check("C 只有一份当前可用于验收的结果（R3）",
          len(usable) == 1 and usable[0]["receipt_no"] == receipt_r3)
    _, prun_c_final = call("GET", "/api/pruning_record/6")
    check("C 终态否定结论回写修剪记录「愈合不良」", prun_c_final["status"] == "愈合不良", prun_c_final["status"])
    check("C 旧结论经办人钱复查仍可回查",
          any(c["receipt_no"] == receipt_r1 and c["checker"] == "钱复查"
              for c in c_item["check_history"]))

    stage("走查完成")
    print(f"全部 {_checks_passed} 项断言通过 ✅")
    print(f"批次 {batch_no}｜原回执 {receipt_r1}｜续办回执 {receipt_r2}/{receipt_r3}｜"
          f"复测单 {order_no}")
    print("提示：前端「修剪复查批次」页可查看同一批次的回执、逐笔历史与作业单；"
          "「光照条件」页底部刷新「光照复测作业列表」可看到范围收缩结果。")


if __name__ == "__main__":
    main()
