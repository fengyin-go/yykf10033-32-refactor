"""风评上报 -> 审批派发的接续与并发测试。

覆盖：迟到确认、重复上报、并发确认、草稿缺失补建、原任务未确认时不冒充待办。
"""
from __future__ import annotations

import importlib
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _reload_store():
    import app.seed as seed_mod
    import app.store as store_mod
    importlib.reload(seed_mod)
    importlib.reload(store_mod)
    return store_mod.store


def _dry_approvals(svc, application: str) -> list[dict]:
    rows, _ = svc.list_entries(filters={"关联申请": application}, size=200)
    return [row for row in rows if row.get("status") == "草稿" and row.get("pending")]


def _run() -> dict:
    results = {"pass": 0, "fail": 0, "errors": []}

    def check(condition, msg):
        if condition:
            results["pass"] += 1
        else:
            results["fail"] += 1
            results["errors"].append(msg)
            print(f"  FAIL: {msg}")

    from app.services import service_for
    from app.services.data_flow import (
        _find_dispatch,
        flow_02_risk_to_approval,
        resume_risk_dispatch,
    )

    # ---------- 1. 正常上报：一份草稿 + 派发回执双写 ----------
    print("=== 派发 1: 正常上报 ===")
    store = _reload_store()
    risk_svc = service_for("risk_assess")
    appr_svc = service_for("approval")
    # risk id=9 赵六，已复核，关联申请 申请#7-赵六
    entry, msg = risk_svc.run_action(9, "上报审批", request_id="req-A")
    check(entry is not None, f"1: 上报成功 ({msg})")
    check(entry["派发编号"].startswith("DSP-"), "1: 风评回执带派发编号")
    check(len(_dry_approvals(appr_svc, "申请#7-赵六")) == 1, "1: 审批端一份可办理草稿")
    dispatch = _find_dispatch(9, "req-A")
    check(dispatch is not None and dispatch["approval_id"], "1: 派发台账已登记")

    # ---------- 2. 迟到确认 + 重复上报：接续同一派发，不出第二份 ----------
    print("=== 派发 2: 迟到确认接续 ===")
    entry2, _ = risk_svc.run_action(9, "上报审批", request_id="req-A")
    check(entry2 is not None and entry2["id"] == entry["id"], "2: 迟到确认接续同一审批单")
    check(len(_dry_approvals(appr_svc, "申请#7-赵六")) == 1, "2: 仍只有一份草稿")

    # 不同请求号但同一风险单，也应接续（风评上报只派发一次）
    entry3 = flow_02_risk_to_approval(9, request_id="req-B")
    check(entry3 is not None and entry3["id"] == entry["id"], "2b: 同一风险单复用同一派发")

    # ---------- 3. 并发确认：只允许一份能办理的审批 ----------
    print("=== 派发 3: 并发确认 ===")
    store = _reload_store()
    risk_svc = service_for("risk_assess")
    appr_svc = service_for("approval")
    barrier = threading.Barrier(8)
    errors: list[BaseException] = []

    def confirm():
        try:
            barrier.wait()
            service_for("risk_assess").run_action(9, "上报审批", request_id="race")
        except BaseException as exc:  # pragma: no cover - 记录意外异常
            errors.append(exc)

    threads = [threading.Thread(target=confirm) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    check(not errors, f"3: 并发无异常 ({errors})")
    check(len(_dry_approvals(appr_svc, "申请#7-赵六")) == 1,
          f"3: 并发后只有一份可办理草稿 (got {len(_dry_approvals(appr_svc, '申请#7-赵六'))})")

    # ---------- 4. 派发在、草稿缺失：沿用原派发编号补建 ----------
    print("=== 派发 4: 草稿缺失补建 ===")
    store = _reload_store()
    risk_svc = service_for("risk_assess")
    appr_svc = service_for("approval")
    entry, _ = risk_svc.run_action(9, "上报审批", request_id="req-C")
    dispatch_no = entry["派发编号"]
    # 模拟实际草稿丢失
    store.rows("approval")[:] = [
        row for row in store.rows("approval") if row["id"] != entry["id"]
    ]
    check(len(_dry_approvals(appr_svc, "申请#7-赵六")) == 0, "4: 草稿已被移除")
    approval, msg = resume_risk_dispatch(9, "req-C")
    check(approval is not None, f"4: 接续成功 ({msg})")
    check(approval["派发编号"] == dispatch_no, "4: 补建沿用原派发编号")
    check(len(_dry_approvals(appr_svc, "申请#7-赵六")) == 1, "4: 补建后一份草稿")

    # ---------- 5. 未确认的原上报不冒充审批待办 ----------
    print("=== 派发 5: 未确认不冒充待办 ===")
    store = _reload_store()
    appr_svc = service_for("approval")
    # risk id=1 是草稿，未上报
    before = len(appr_svc.list_entries(size=200)[0])
    approval, msg = resume_risk_dispatch(1, None)
    check(approval is not None, f"5: 接续时补完原提交 ({msg})")
    check(approval["status"] == "草稿", "5: 生成的是确已生成的审批草稿")
    check(store.find("risk_assess", 1)["status"] == "已复核", "5: 原上报已确认")
    check(len(appr_svc.list_entries(size=200)[0]) == before + 1, "5: 只新增了一份审批")

    # 审批台列表只包含审批模块自己的单，未确认的风评原任务不会以审批待办身份出现
    approval_rows = appr_svc.list_entries(size=200)[0]
    check(all("审批节点" in row for row in approval_rows), "5b: 审批列表只含审批单")
    check(
        not any(row.get("备注说明", "").startswith("同申请号") for row in approval_rows),
        "5b: 风评原任务没有混入审批表",
    )

    # ---------- 6. 同一申请号重复上报：只接续一份 ----------
    print("=== 派发 6: 同申请号复用 ===")
    store = _reload_store()
    risk_svc = service_for("risk_assess")
    appr_svc = service_for("approval")
    # 造一条同申请号的新风评已复核单
    store.rows("risk_assess").append({
        "id": 999, "status": "已复核", "pending": False, "abnormal": False,
        "关联申请": "申请#7-赵六", "信用评分": "A级", "收入负债比": "0.3",
        "抵押物估值": "120万", "评估结论": "低风险", "评估人员": "风控",
        "评估日期": "2026-11-29", "备注说明": "同申请号重复上报",
    })
    risk_svc.run_action(9, "上报审批", request_id="r1")
    first = _find_dispatch(9, "r1")
    risk_svc.run_action(999, "上报审批", request_id="r2")
    second = _find_dispatch(999, "r2")
    check(first is not None, "6: 首次上报建立派发")
    check(first["approval_id"] == _dry_approvals(appr_svc, "申请#7-赵六")[0]["id"],
          "6: 首次派发对应唯一草稿")
    check(second is not None and second["approval_id"] == first["approval_id"],
          f"6: 同申请号接续同一实际派发 (first={first}, second={second})")
    check(len(_dry_approvals(appr_svc, "申请#7-赵六")) == 1, "6: 仍只有一份草稿")

    print(f"\n{'=' * 50}")
    print(f"派发测试结果: {results['pass']} 通过, {results['fail']} 失败")
    return results


if __name__ == "__main__":
    outcome = _run()
    sys.exit(1 if outcome["fail"] else 0)
