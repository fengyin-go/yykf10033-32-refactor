/**
 * 工作台共用的查办操作：查询、导出、登记、动作执行。
 *
 * 页面只负责渲染，不直接拼接口。每个请求的结果都归属于「起始业务模块」和
 * 「发起这次查询的条件」；迟到的旧查询不能替换当前页面的结果。
 */
import { ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  runAction,
  resumeDispatch,
} from '@/api/backend-service'
import type { ActionResult, EntryRow, PageResult } from '@/data/types'

/** 一次请求的归属：起始业务模块 + 发起时的查询条件。 */
export type RequestScope = {
  module: string
  filters: Record<string, string>
}

export function normalizeFilters(filters: Record<string, string>): Record<string, string> {
  return Object.fromEntries(
    Object.entries(filters)
      .map(([key, value]) => [key, String(value ?? '')] as const)
      .filter(([, value]) => value !== ''),
  )
}

export function sameScope(a: RequestScope, b: RequestScope): boolean {
  if (a.module !== b.module) return false
  const left = normalizeFilters(a.filters)
  const right = normalizeFilters(b.filters)
  const keys = new Set([...Object.keys(left), ...Object.keys(right)])
  for (const key of keys) {
    if ((left[key] ?? '') !== (right[key] ?? '')) return false
  }
  return true
}

/**
 * 查询结果只归属于发起它的模块与条件。用自增序号标记每次查询，
 * 只有最新一次查询、且模块与条件仍与当前页一致时才允许写入结果。
 */
export function useEntryQuery(scope: () => RequestScope) {
  const rows = ref<EntryRow[]>([])
  const total = ref(0)
  const errorMessage = ref('')
  const loading = ref(false)
  /** 最近一次真正提交的查询归属，与输入框里尚未提交的内容无关。 */
  const activeScope = ref<RequestScope>({ module: scope().module, filters: {} })

  let ticket = 0

  async function reload(filters?: Record<string, string>): Promise<PageResult | null> {
    const requestScope: RequestScope = {
      module: scope().module,
      filters: normalizeFilters(filters ?? scope().filters),
    }
    activeScope.value = requestScope
    const current = ++ticket
    loading.value = true
    errorMessage.value = ''
    try {
      const payload = await listEntries(requestScope.module, requestScope.filters)
      if (current !== ticket) return null
      if (requestScope.module !== scope().module) return null
      rows.value = payload.items
      total.value = payload.total
      return payload
    } catch (error) {
      if (current === ticket) {
        errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
      }
      return null
    } finally {
      if (current === ticket) loading.value = false
    }
  }

  /** 切换模块/条件时先作废旧序号并清空旧结果，避免串页。 */
  function reset() {
    ticket += 1
    rows.value = []
    total.value = 0
    loading.value = false
    errorMessage.value = ''
  }

  return { rows, total, errorMessage, loading, activeScope, reload, reset }
}

/** 导出一律带起始模块与当前条件；导出回执不改动列表。 */
export function useEntryExport() {
  const errorMessage = ref('')

  async function exportRows(module: string, filters: Record<string, string>) {
    errorMessage.value = ''
    try {
      await downloadEntries(module, normalizeFilters(filters))
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '导出失败'
    }
  }

  return { errorMessage, exportRows }
}

/** 登记回执：保留原有 { ok, message } 语义。 */
export function useEntryCreate() {
  const creating = ref(false)
  const errorMessage = ref('')

  async function submit(
    module: string,
    values: Record<string, string>,
  ): Promise<ActionResult> {
    creating.value = true
    errorMessage.value = ''
    try {
      const result = await createEntry(module, values)
      if (!result.ok) throw new Error(result.message)
      return result
    } catch (error) {
      const message = error instanceof Error ? error.message : '登记失败'
      errorMessage.value = message
      return { ok: false, message }
    } finally {
      creating.value = false
    }
  }

  return { creating, errorMessage, submit }
}

/**
 * 动作执行的归属处理：动作永远落在发起它的模块上。
 *
 * - 风评「上报审批」在请求前先由调用方准备派发意图（请求号 + 原上报单号），
 *   这里只负责把请求号带下去；成功后清除意图，失败则保留以便接续。
 * - 审批台的「接续原上报」是独立的归属动作，返回同一实际派发的审批草稿。
 */
export function useEntryAction() {
  const errorMessage = ref('')
  const actionScope = ref<RequestScope | null>(null)

  async function dispatch(
    module: string,
    entryId: number,
    action: string,
    options: {
      filters?: Record<string, string>
      requestId?: string
      onSuccess?: (result: ActionResult) => void
      onFinally?: () => void
    } = {},
  ): Promise<ActionResult | null> {
    const requestScope: RequestScope = {
      module,
      filters: normalizeFilters(options.filters ?? {}),
    }
    actionScope.value = requestScope
    errorMessage.value = ''
    try {
      const result = await runAction(module, entryId, action, options.requestId)
      if (!result.ok) throw new Error(result.message)
      options.onSuccess?.(result)
      return result
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '操作失败'
      return null
    } finally {
      options.onFinally?.()
    }
  }

  async function resume(
    riskId: number,
    requestId?: string,
  ): Promise<ActionResult | null> {
    errorMessage.value = ''
    try {
      const result = await resumeDispatch(riskId, requestId)
      if (!result.ok) throw new Error(result.message)
      return result
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '接续失败'
      return null
    }
  }

  return { errorMessage, actionScope, dispatch, resume }
}
