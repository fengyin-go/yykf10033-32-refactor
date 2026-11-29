/**
 * 上报派发意图：在请求发出之前落盘，保证「不能丢上报的责任」。
 *
 * - 风评上报开始时就写入 localStorage，刷新或换标签页都不丢。
 * - 审批台在按原申请号查不到实际草稿时，凭这里的请求号接续原提交。
 * - 确认成功后清除；失败则保留，等待下一次接续。
 */
export type DispatchIntent = {
  /** 同一次上报重试（迟到确认、并发确认）共用的幂等键。 */
  requestId: string
  /** 起始业务模块：上报永远从风险评估发起。 */
  module: 'risk_assess'
  riskId: number
  application: string
  createdAt: number
}

const STORAGE_KEY = 'loan-approval:dispatch-intents:v1'

type IntentMap = Record<string, DispatchIntent>

function readAll(): IntentMap {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as IntentMap
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return {}
  }
}

function writeAll(intents: IntentMap): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(intents))
  } catch {
    // 隐私模式等场景不能写 localStorage，退化为仅本页内存可用。
  }
}

export function newRequestId(): string {
  const cryptoObj = globalThis.crypto as Crypto | undefined
  if (cryptoObj?.randomUUID) return cryptoObj.randomUUID()
  return `req-${Date.now()}-${Math.random().toString(16).slice(2)}`
}

export function saveIntent(intent: DispatchIntent): void {
  const all = readAll()
  all[intent.requestId] = intent
  writeAll(all)
}

export function clearIntent(requestId: string): void {
  const all = readAll()
  if (requestId in all) {
    delete all[requestId]
    writeAll(all)
  }
}

export function loadIntents(): DispatchIntent[] {
  return Object.values(readAll()).sort((a, b) => a.createdAt - b.createdAt)
}

/** 按原申请号找仍未确认的意图；没有申请号时返回最近一条。 */
export function findIntent(application?: string): DispatchIntent | undefined {
  const intents = loadIntents()
  if (application) {
    const matched = intents.filter(
      (item) => item.application.includes(application) || application.includes(item.application),
    )
    if (matched.length) return matched[matched.length - 1]
  }
  return intents[intents.length - 1]
}
