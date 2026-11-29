"""跨模块数据流编排：将信贷审批协作台中各模块的业务流转自动化。

每条数据流方法命名遵循 Flow_<序号>_<简要描述> 规范，并附带文档字符串说明触发条件、执行步骤与预期结果。
"""
from __future__ import annotations

import datetime as _dt
from typing import Any

import app.store as _store_mod


def _get_store():
    """获取当前数据仓库实例（支持 importlib.reload 后动态获取最新 store）。"""
    return _store_mod.store


def _next_id(module_name: str) -> int:
    rows = _get_store().rows(module_name)
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _today() -> str:
    return _dt.date.today().isoformat()


# ---------------------------------------------------------------------------
# Flow-01: 贷款申请受理后自动创建风险评估草稿
# ---------------------------------------------------------------------------
def flow_01_apply_to_risk_assess(application_id: int) -> dict[str, Any] | None:
    """贷款申请(application)「受理中」后自动创建风险评估(risk_assess)草稿。

    触发条件：application 状态变更为"受理中"。
    执行步骤：
      1. 读取申请记录，获取申请人信息和贷款金额。
      2. 在 risk_assess 表创建一条"草稿"状态记录，关联申请 ID。
    返回：创建的风险评估记录，若申请不存在则返回 None。
    """
    app = _get_store().find("application", application_id)
    if app is None:
        return None
    applicant = app.get("申请人", "")
    loan_amount = app.get("贷款金额", 0)
    rows = _get_store().rows("risk_assess")
    entry = {
        "id": _next_id("risk_assess"),
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "关联申请": f"申请#{application_id}-{applicant}",
        "信用评分": "自动生成",
        "收入负债比": "待评估",
        "抵押物估值": "待评估",
        "评估结论": "待评估",
        "评估人员": "系统自动指派",
        "评估日期": _today(),
        "备注说明": f"由申请#{application_id}受理自动触发创建",
    }
    rows.append(entry)
    return entry


# ---------------------------------------------------------------------------
# 派发台账：风评上报与审批草稿之间的一对一派发关系
# ---------------------------------------------------------------------------
# 上报确认是「查重 -> 建草稿 -> 记派发」的复合动作。台账放在 store 上而不是
# 业务表里：它不属于任何业务模块，不参与列表筛选，也不出现在运营概览中。
# 并发确认共用 store.dispatch_lock，保证同一份上报只会派发出一份可办理的审批。

DISPATCH_SOURCE = "risk_assess"


def _dispatches() -> list[dict[str, Any]]:
    return _get_store().dispatches


def _find_dispatch(risk_id: int, request_id: str | None = None) -> dict[str, Any] | None:
    """按请求号或原上报单号找派发台账；请求号优先，便于迟到确认精确接续。"""
    if request_id:
        for dispatch in _dispatches():
            if request_id in _dispatch_requests(dispatch):
                return dispatch
    for dispatch in _dispatches():
        if (dispatch.get("source_module") == DISPATCH_SOURCE
                and int(dispatch.get("source_id", 0)) == int(risk_id)):
            return dispatch
    return None


def _dispatch_requests(dispatch: dict[str, Any]) -> list[str]:
    requested = dispatch.get("request_ids")
    if isinstance(requested, list):
        return [str(item) for item in requested]
    single = dispatch.get("request_id")
    return [str(single)] if single else []


def _remember_request(dispatch: dict[str, Any], request_id: str | None) -> None:
    if not request_id:
        return
    request_ids = _dispatch_requests(dispatch)
    if request_id not in request_ids:
        request_ids.append(request_id)
    dispatch["request_ids"] = request_ids


def _find_dispatch_by_approval(approval_id: int) -> dict[str, Any] | None:
    for dispatch in _dispatches():
        if int(dispatch.get("approval_id") or 0) == int(approval_id):
            return dispatch
    return None


def _find_reusable_dispatch(linked_app: str, risk_id: int) -> dict[str, Any] | None:
    """同一申请号下仍可办理的派发：重复上报时接续它，而不是再开一份。"""
    for dispatch in _dispatches():
        if dispatch.get("source_id") == risk_id:
            continue
        if str(dispatch.get("application", "")) != str(linked_app):
            continue
        approval = _get_store().find("approval", int(dispatch.get("approval_id") or 0))
        if approval is None:
            continue
        if approval.get("status") == "草稿" and approval.get("pending"):
            return dispatch
    return None


def _next_dispatch_no() -> str:
    used = 0
    for dispatch in _dispatches():
        text = str(dispatch.get("dispatch_no", ""))
        try:
            used = max(used, int(text.rsplit("-", 1)[-1]))
        except (TypeError, ValueError):
            continue
    return f"DSP-{used + 1:04d}"


def _stamp_receipt(risk: dict[str, Any], dispatch: dict[str, Any],
                   approval: dict[str, Any]) -> None:
    """把派发回执同时写到风评原任务和审批待办，两边看到同一个派发编号。"""
    dispatch_no = str(dispatch["dispatch_no"])
    risk["派发编号"] = dispatch_no
    risk["派发审批单"] = approval.get("id")
    risk["派发状态"] = "已派发"
    approval["派发编号"] = dispatch_no
    approval["来源评估单"] = dispatch.get("source_id")
    approval["派发来源"] = f"风险评估#{dispatch.get('source_id')}"


def _build_approval_entry(risk_id: int, risk: dict[str, Any],
                          dispatch_no: str) -> dict[str, Any]:
    linked_app = risk.get("关联申请", "")
    score = risk.get("信用评分", "N/A")
    return {
        "id": _next_id("approval"),
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "关联申请": linked_app,
        "审批节点": "风控复核节点",
        "审批人员": "审批主管",
        "审批意见": f"基于风险评估#{risk_id}（信用评分:{score}）发起审批",
        "审批时间": _today(),
        "审批结果": "待审批",
        "下一节点": "终审节点",
        "备注说明": f"由风险评估#{risk_id}复核通过自动触发",
        "派发编号": dispatch_no,
        "来源评估单": risk_id,
        "派发来源": f"风险评估#{risk_id}",
    }


# ---------------------------------------------------------------------------
# Flow-02: 风险评估复核通过后自动创建审批流程
# ---------------------------------------------------------------------------
def flow_02_risk_to_approval(
    risk_id: int,
    request_id: str | None = None,
) -> dict[str, Any] | None:
    """风险评估(risk_assess)「已复核」后自动创建审批流程(approval)草稿。

    触发条件：risk_assess 状态变更为"已复核"（复核评估或上报审批）。
    执行步骤：
      1. 读取风险评估记录，获取关联申请信息。
      2. 若这份上报已有派发台账，直接接续原派发，不重复建草稿。
      3. 否则在 approval 表创建一条"草稿"状态审批记录并登记派发编号。
    返回：可办理的审批记录，若风险评估不存在则返回 None。
    """
    store = _get_store()
    with store.dispatch_lock:
        risk = store.find("risk_assess", risk_id)
        if risk is None:
            return None

        # 1. 这份上报已经确认过（同一请求号或同一风险单）：接续同一实际派发。
        dispatch = _find_dispatch(risk_id, request_id)
        if dispatch is not None:
            approval = store.find("approval", int(dispatch.get("approval_id") or 0))
            if approval is None:
                # 派发还在、草稿缺失：沿用原派发编号补建，不新开派发。
                approval = _build_approval_entry(
                    risk_id, risk, str(dispatch["dispatch_no"]))
                store.rows("approval").append(approval)
                dispatch["approval_id"] = approval["id"]
                dispatch["status"] = "已生成"
            _remember_request(dispatch, request_id)
            _stamp_receipt(risk, dispatch, approval)
            return approval

        # 2. 同一申请号已有可办理的派发草稿：接续它，避免两份审批。
        reusable = _find_reusable_dispatch(str(risk.get("关联申请", "")), risk_id)
        if reusable is not None:
            approval = store.find("approval", int(reusable.get("approval_id") or 0))
            if approval is not None:
                _remember_request(reusable, request_id)
                _stamp_receipt(risk, reusable, approval)
                return approval

        # 3. 先落派发责任，再建审批草稿；任一步失败都可凭台账接续原提交。
        dispatch = {
            "dispatch_no": _next_dispatch_no(),
            "source_module": DISPATCH_SOURCE,
            "source_id": risk_id,
            "application": risk.get("关联申请", ""),
            "approval_id": None,
            "status": "待生成",
            "request_id": request_id,
            "request_ids": [request_id] if request_id else [],
            "created_at": _today(),
        }
        _dispatches().append(dispatch)
        approval = _build_approval_entry(risk_id, risk, str(dispatch["dispatch_no"]))
        store.rows("approval").append(approval)
        dispatch["approval_id"] = approval["id"]
        dispatch["status"] = "已生成"
        _stamp_receipt(risk, dispatch, approval)
        return approval


# ---------------------------------------------------------------------------
# Flow-03: 审批通过后自动触发合同签订和抵押物关联
# ---------------------------------------------------------------------------
def flow_03_approval_to_contract_collateral(approval_id: int) -> dict[str, Any] | None:
    """审批流程(approval)「已通过」后自动触发合同签订(contract)和抵押物管理(collateral)关联。

    触发条件：approval 状态变更为"已通过"。
    执行步骤：
      1. 读取审批记录，提取关联申请信息。
      2. 在 contract 表创建"草稿"状态合同记录。
      3. 在 collateral 表创建"草稿"状态抵押物记录。
    返回：包含合同和抵押物创建结果的字典，若审批不存在则返回 None。
    """
    approval = _get_store().find("approval", approval_id)
    if approval is None:
        return None
    linked_app = approval.get("关联申请", "")
    # 创建合同
    rows_contract = _get_store().rows("contract")
    contract_no = f"CONT-{_next_id('contract'):04d}"
    new_contract = {
        "id": _next_id("contract"),
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "关联申请": linked_app,
        "合同编号": contract_no,
        "借款金额": 0,
        "年利率": "待定",
        "还款方式": "等额本息",
        "签约日期": _today(),
        "合同状态": "待签订",
        "备注说明": f"由审批#{approval_id}通过自动触发创建",
    }
    rows_contract.append(new_contract)
    # 创建抵押物管理记录
    rows_collateral = _get_store().rows("collateral")
    new_collateral = {
        "id": _next_id("collateral"),
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "关联申请": linked_app,
        "抵押物类型": "房产",
        "评估价值": "待评估",
        "抵押率": "70%",
        "登记日期": _today(),
        "解押日期": "—",
        "权属状态": "待登记",
        "备注说明": f"由审批#{approval_id}通过自动触发关联",
    }
    rows_collateral.append(new_collateral)
    return {"contract": new_contract, "collateral": new_collateral}


# ---------------------------------------------------------------------------
# Flow-04: 合同生效后自动生成还款计划
# ---------------------------------------------------------------------------
def flow_04_contract_to_repayment(contract_id: int) -> list[dict[str, Any]]:
    """合同签订(contract)「已生效」后自动生成还款计划(repayment)记录。

    触发条件：contract 状态变更为"已生效"。
    执行步骤：
      1. 读取合同记录，获取借款金额。
      2. 按月生成12期还款计划记录，状态为"草稿"。
    返回：生成的还款计划列表。
    """
    contract = _get_store().find("contract", contract_id)
    if contract is None:
        return []
    loan_amount_raw = contract.get("借款金额", 0)
    try:
        loan_amount = float(loan_amount_raw)
    except (TypeError, ValueError):
        loan_amount = 0
    monthly = round(loan_amount / 12, 2) if loan_amount > 0 else 0
    rows = _get_store().rows("repayment")
    base_date = _dt.date.today()
    plans = []
    for i in range(12):
        due = base_date + _dt.timedelta(days=30 * (i + 1))
        plan = {
            "id": _next_id("repayment"),
            "status": "草稿",
            "pending": True,
            "abnormal": False,
            "关联合同": f"合同#{contract_id}",
            "应还日期": due.isoformat(),
            "应还金额": monthly,
            "实还日期": "—",
            "实还金额": 0,
            "还款方式": "等额本息",
            "逾期天数": "0",
            "备注说明": f"由合同#{contract_id}生效自动生成第{i+1}期",
        }
        rows.append(plan)
        plans.append(plan)
    return plans


# ---------------------------------------------------------------------------
# Flow-05: 还款逾期时自动创建催收管理草稿
# ---------------------------------------------------------------------------
def flow_05_repayment_to_collection(repayment_id: int) -> dict[str, Any] | None:
    """还款记录(repayment)逾期时自动创建催收管理(collection)草稿。

    触发条件：repayment 状态变更为"逾期中"。
    执行步骤：
      1. 读取还款记录，获取关联合同和逾期金额。
      2. 在 collection 表创建"草稿"状态催收记录。
    返回：创建的催收记录，若还款不存在则返回 None。
    """
    repayment = _get_store().find("repayment", repayment_id)
    if repayment is None:
        return None
    linked_contract = repayment.get("关联合同", "")
    overdue_amount = repayment.get("应还金额", 0)
    overdue_days = repayment.get("逾期天数", "0")
    rows = _get_store().rows("collection")
    entry = {
        "id": _next_id("collection"),
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "关联合同": linked_contract,
        "逾期金额": overdue_amount,
        "逾期天数": overdue_days,
        "催收方式": "电话催收",
        "催收日期": _today(),
        "催收结果": "待催收",
        "催收人员": "系统自动指派",
        "备注说明": f"由还款#{repayment_id}逾期自动触发创建",
    }
    rows.append(entry)
    return entry


# ---------------------------------------------------------------------------
# Flow-06: 贷后检查审核通过后联动报表逾期率更新
# ---------------------------------------------------------------------------
def flow_06_review_to_report(review_id: int) -> dict[str, Any] | None:
    """贷后检查(review_report)「已审核」后联动报表统计(report)的逾期率更新。

    触发条件：review_report 状态变更为"已审核"。
    执行步骤：
      1. 读取贷后检查记录，获取风险变化数据。
      2. 遍历所有 report 表记录，更新逾期率计算。
      3. 新生成一份统计报表记录。
    返回：更新结果摘要，若检查单不存在则返回 None。
    """
    review = _get_store().find("review_report", review_id)
    if review is None:
        return None
    # 计算当前逾期率
    repayment_rows = _get_store().rows("repayment")
    total_repay = len(repayment_rows)
    overdue_count = sum(1 for r in repayment_rows if r.get("status") == "逾期中")
    overdue_rate = f"{(overdue_count / total_repay * 100):.1f}%" if total_repay > 0 else "0%"
    # 更新已有报表
    report_rows = _get_store().rows("report")
    for r in report_rows:
        r["逾期率"] = overdue_rate
    # 生成新的报表记录
    new_report = {
        "id": _next_id("report"),
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "报表名称": f"贷后联动报表-{_today()}",
        "统计周期": f"月度-{_today()[:7]}",
        "放款总额": str(total_repay),
        "还款总额": str(sum(float(r.get("应还金额", 0)) for r in repayment_rows)),
        "逾期率": overdue_rate,
        "坏账率": "0%",
        "生成日期": _today(),
        "备注说明": f"由贷后检查#{review_id}审核通过自动联动更新",
    }
    report_rows.append(new_report)
    return {"overdue_rate": overdue_rate, "new_report_id": new_report["id"]}


# ---------------------------------------------------------------------------
# Flow-07: 违约记录联动黑名单和授信额度冻结
# ---------------------------------------------------------------------------
def flow_07_default_to_blacklist_credit_freeze(repayment_id: int) -> dict[str, Any] | None:
    """还款违约联动黑名单管理(blacklist)列入和授信额度(credit_line)冻结。

    触发条件：repayment 状态为"逾期中"且逾期天数超过阈值。
    执行步骤：
      1. 读取还款记录，获取关联客户信息。
      2. 在 blacklist 表创建"待审核"状态黑名单记录。
      3. 冻结关联客户的 credit_line 额度。
    返回：联动结果摘要，若还款不存在则返回 None。
    """
    repayment = _get_store().find("repayment", repayment_id)
    if repayment is None:
        return None
    # 尝试从关联合同中解析客户信息
    linked_contract = repayment.get("关联合同", "")
    applicant_name = f"违约客户-还款#{repayment_id}"
    applicant_idno = f"DEFAULT-{repayment_id:04d}"
    # 查找关联的申请和客户信息
    contract_rows = _get_store().rows("contract")
    for c in contract_rows:
        if linked_contract in c.get("合同编号", ""):
            linked_app = c.get("关联申请", "")
            app_rows = _get_store().rows("application")
            for a in app_rows:
                if linked_app in str(a.get("id", "")):
                    applicant_name = a.get("申请人", applicant_name)
                    applicant_idno = a.get("身份证号", applicant_idno)
                    break
            break
    # 列入黑名单
    blacklist_rows = _get_store().rows("blacklist")
    black_entry = {
        "id": _next_id("blacklist"),
        "status": "待审核",
        "pending": True,
        "abnormal": True,
        "人员姓名": applicant_name,
        "身份证号": applicant_idno,
        "列入原因": f"还款记录#{repayment_id}逾期违约",
        "列入日期": _today(),
        "列入来源": "系统自动识别",
        "解除条件": "清偿全部逾期欠款",
        "名单状态": "待审核",
        "备注说明": f"由还款#{repayment_id}违约自动触发列入",
    }
    blacklist_rows.append(black_entry)
    # 冻结授信额度
    credit_line_rows = _get_store().rows("credit_line")
    frozen_count = 0
    for cl in credit_line_rows:
        if cl.get("status") == "已生效":
            cl["status"] = "已冻结"
            cl["pending"] = False
            cl["abnormal"] = True
            cl["额度状态"] = "冻结中"
            cl["备注说明"] = f"因还款#{repayment_id}违约联动冻结"
            frozen_count += 1
    return {
        "blacklist_entry_id": black_entry["id"],
        "frozen_credit_lines": frozen_count,
    }


# ---------------------------------------------------------------------------
# 聚合入口：根据模块和动作自动触发关联数据流
# ---------------------------------------------------------------------------
DATA_FLOW_REGISTRY: dict[tuple[str, str], Any] = {
    # (module, target_status): flow_function
    ("application", "受理中"): flow_01_apply_to_risk_assess,
    ("risk_assess", "已复核"): flow_02_risk_to_approval,
    ("approval", "已通过"): flow_03_approval_to_contract_collateral,
    ("contract", "已生效"): flow_04_contract_to_repayment,
    ("repayment", "逾期中"): flow_05_repayment_to_collection,
    ("review_report", "已审核"): flow_06_review_to_report,
}


def run_flow_for_action(
    module: str,
    entry_id: int,
    new_status: str,
    request_id: str | None = None,
) -> list[dict[str, Any]]:
    """执行与模块、新状态匹配的所有数据流，返回各流产物列表。"""
    results: list[dict[str, Any]] = []
    key = (module, new_status)
    flow_fn = DATA_FLOW_REGISTRY.get(key)
    if flow_fn:
        # 风评 -> 审批的派发需要请求号做幂等键，其他流没有这个参数。
        if flow_fn is flow_02_risk_to_approval:
            result = flow_fn(entry_id, request_id=request_id)
        else:
            result = flow_fn(entry_id)
        if result is not None:
            results.append({"flow": flow_fn.__name__, "result": result})
    return results


def run_flow_07_default_to_blacklist_credit_freeze(repayment_id: int) -> dict[str, Any] | None:
    """独立调用：违约联动黑名单和授信冻结。"""
    return flow_07_default_to_blacklist_credit_freeze(repayment_id)


# ---------------------------------------------------------------------------
# 接续原上报：审批台在风评回执迟到 / 草稿缺失时凭原请求继续处理一次
# ---------------------------------------------------------------------------
def resume_risk_dispatch(
    risk_id: int,
    request_id: str | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """接续一次风评上报派发，返回真正可办理的审批草稿。

    - 已有派发台账：接续同一实际派发（派发编号保持不变），不新建审批。
    - 派发在、审批草稿缺失：沿用原派发编号补建，不新开派发。
    - 尚无派发且原上报已复核：按原请求补建派发与草稿。
    - 尚无派发且原上报未确认：完成原提交（置为已复核）后再派发一次，
      保证「上报的责任」不丢，且只产生一份可办理的审批。

    审批台只拿到确已生成的审批草稿；风评原任务未经确认前不会被当成审批待办。
    """
    store = _get_store()
    with store.dispatch_lock:
        risk = store.find("risk_assess", risk_id)
        if risk is None:
            return None, f"评估单 {risk_id} 不存在或已归档"

        dispatch = _find_dispatch(risk_id, request_id)
        if dispatch is not None:
            approval = store.find("approval", int(dispatch.get("approval_id") or 0))
            if approval is None:
                approval = _build_approval_entry(
                    risk_id, risk, str(dispatch["dispatch_no"]))
                store.rows("approval").append(approval)
                dispatch["approval_id"] = approval["id"]
                dispatch["status"] = "已生成"
            _remember_request(dispatch, request_id)
            _stamp_receipt(risk, dispatch, approval)
            return approval, f"已接续派发 {dispatch['dispatch_no']}"

        # 原上报还没确认（草稿/待复核/已退回）：完成原提交后正式派发一次。
        if risk.get("status") != "已复核":
            risk["status"] = "已复核"
            risk["pending"] = False
            risk["abnormal"] = False

        approval = flow_02_risk_to_approval(risk_id, request_id=request_id)
        if approval is None:
            return None, "原上报尚未确认，暂无实际派发草稿"
        dispatch = _find_dispatch(risk_id, request_id)
        receipt = f"已接续派发 {dispatch['dispatch_no']}" if dispatch else "已接续原上报"
        return approval, receipt