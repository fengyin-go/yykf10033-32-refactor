# 信贷审批协作台

客户经理、风控专员和审批主管协同受理贷款申请、执行风险评估、多层审批放款并跟踪贷后管理。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 贷款申请 | `application` | 申请单 | 申请人、身份证号、贷款金额 |
| 风险评估 | `risk_assess` | 评估单 | 关联申请、信用评分、收入负债比 |
| 审批流程 | `approval` | 审批单 | 关联申请、审批节点、审批人员 |
| 合同签订 | `contract` | 合同 | 关联申请、合同编号、借款金额 |
| 放款管理 | `disburse` | 放款单 | 关联合同、放款金额、收款账户 |
| 还款记录 | `repayment` | 还款记录 | 关联合同、应还日期、应还金额 |
| 催收管理 | `collection` | 催收单 | 关联合同、逾期金额、逾期天数 |
| 抵押物管理 | `collateral` | 抵押物 | 关联申请、抵押物类型、评估价值 |
| 客户档案 | `customer_profile` | 客户 | 客户姓名、身份证号、联系电话 |
| 授信额度 | `credit_line` | 额度单 | 关联客户、授信金额、已用额度 |
| 贷后检查 | `review_report` | 检查单 | 关联合同、检查类型、检查结论 |
| 费用管理 | `fee_mgmt` | 费用单 | 关联合同、费用类型、费用金额 |
| 担保管理 | `guarantee` | 担保单 | 关联申请、担保人、担保方式 |
| 渠道管理 | `channel_mgmt` | 渠道单 | 渠道名称、合作类型、引流数量 |
| 产品配置 | `product` | 产品单 | 产品名称、利率区间、期限范围 |
| 提前还款 | `early_settle` | 提前还款单 | 关联合同、剩余本金、申请日期 |
| 罚息管理 | `overdue_penalty` | 罚息单 | 关联合同、逾期本金、罚息天数 |
| 黑名单管理 | `blacklist` | 黑名单 | 人员姓名、身份证号、列入原因 |
| 报表统计 | `report` | 报表 | 报表名称、统计周期、放款总额 |
| 内审稽核 | `internal_audit` | 审计单 | 审计范围、审计日期、抽样笔数 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`；纯前端保留
  `frontend/src/domain/<模块>.ts`，用于承载各模块的业务规则。
- 页面共用的查办操作收敛在`frontend/src/composables/useEntryOps.ts`：查询、导出、
  登记、动作执行统一处理。每个请求结果都归属「起始业务模块 + 本次查询条件」，
  迟到的旧查询不会替换当前页面的结果；切换模块会作废旧查询并清空旧结果。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`
  （附带 `entry`）。既有筛选字段、按钮与回执格式保持不变。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 风评上报 → 审批派发

风评「上报审批」通过后自动生成一份审批草稿，并在 `store.dispatches` 派发台账里
登记**派发编号**（`DSP-xxxx`）。台账不属于任何业务模块，不参与列表筛选与概览。

- **一份上报只派发一份审批**：确认动作是「查重 -> 建草稿 -> 记派发」的复合动作，
  由 `store.dispatch_lock` 串行化；并发确认（含多标签页）只会落到同一实际派发。
- **回执双写**：派发编号同时写到风评原任务（`派发编号/派发审批单/派发状态`）和
  审批待办（`派发编号/来源评估单`），审批人接手时可查看实际派发编号。
- **接续原上报**：`POST /api/risk_assess/{id}/dispatch` 凭原请求号接续同一派发；
  若派发在、草稿缺失则沿用原派发编号补建，不新开派发。
- **审批端只办理确已生成的审批单**：未经确认的风评原任务不会以审批待办身份出现；
  审批按原申请号只能查到已生成的审批草稿。
- 风评上报在请求发出前先把“派发意图”（请求号 + 原上报单号 + 原申请号）写入
  `localStorage`（`frontend/src/data/dispatch-intent.ts`），刷新或换标签页都不丢责任；
  上报成功后清除，失败则保留，供审批台接续。

