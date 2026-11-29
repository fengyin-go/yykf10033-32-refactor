<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <!-- 接续原上报：审批端按原申请号查不到实际草稿时可凭原请求继续处理一次 -->
    <section v-if="canResume" class="resume-bar" data-testid="resume-panel">
      <span class="resume-hint">
        按原申请号未找到可办理的审批草稿，可凭原上报请求继续处理一次：
      </span>
      <button
        class="btn"
        data-testid="resume-dispatch"
        type="button"
        :disabled="resuming"
        @click="resumeOriginalDispatch"
      >
        {{ resuming ? '接续中…' : '接续原上报' }}
      </button>
      <span v-if="resumeMessage" class="resume-msg" data-testid="resume-message">{{ resumeMessage }}</span>
    </section>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <span
              v-if="row['派发编号']"
              class="dispatch-no"
              :data-testid="`dispatch-${row.id}`"
            >
              派发编号：{{ row['派发编号'] }}
            </span>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 跨模块联动展示 -->
    <section v-if="crossFlowData.tips.length" class="cross-module-section">
      <h3>跨模块联动</h3>
      <div class="cross-module-hint">
        <p v-for="tip in crossFlowData.tips" :key="tip.id" class="flow-tip">
          <span class="flow-arrow">{{ crossFlowData.fromLabel }}</span>
          <span class="flow-label">{{ tip.label }}</span>
          <span class="flow-count">已触发{{ tip.count }}条关联数据</span>
        </p>
      </div>
      <div class="cross-module-grid">
        <article
          v-for="target in crossFlowData.targets"
          :key="target.key"
          class="cross-card"
          :class="{ active: target.count > 0 }"
        >
          <span class="cross-name">{{ target.name }}</span>
          <strong class="cross-value">{{ target.count }}条</strong>
          <small class="cross-desc">{{ target.desc }}</small>
        </article>
      </div>
    </section>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="displayError" class="error-text">{{ displayError }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import { moduleMeta } from '@/api/backend-service'
import {
  useEntryAction,
  useEntryCreate,
  useEntryExport,
  useEntryQuery,
} from '@/composables/useEntryOps'
import {
  clearIntent,
  findIntent,
  newRequestId,
  saveIntent,
} from '@/data/dispatch-intent'
import type { EntryRow } from '@/data/types'

// 跨模块联动关系映射
const CROSS_FLOW_MAP: Record<string, { label: string; targets: Array<{ key: string; name: string; desc: string }> }> = {
  application: {
    label: '受理申请后自动创建风评草稿',
    targets: [{ key: 'risk_assess', name: '风险评估', desc: '受理后自动生成风险评估草稿' }],
  },
  risk_assess: {
    label: '复核通过后自动创建审批流程',
    targets: [{ key: 'approval', name: '审批流程', desc: '风评通过后创建审批流程' }],
  },
  approval: {
    label: '审批通过后触发合同和抵押物关联',
    targets: [
      { key: 'contract', name: '合同签订', desc: '审批通过后自动创建合同' },
      { key: 'collateral', name: '抵押物管理', desc: '审批通过后自动关联抵押物' },
    ],
  },
  contract: {
    label: '合同生效后生成还款计划',
    targets: [{ key: 'repayment', name: '还款记录', desc: '合同生效后生成12期还款计划' }],
  },
  repayment: {
    label: '逾期后触发催收管理',
    targets: [{ key: 'collection', name: '催收管理', desc: '还款逾期自动创建催收单' }],
  },
  review_report: {
    label: '审核通过后联动报表逾期率',
    targets: [{ key: 'report', name: '报表统计', desc: '贷后检查联动逾期率更新' }],
  },
}

const props = defineProps<{ moduleKey: string }>()
const meta = computed(() => moduleMeta(props.moduleKey))
const filters = ref<Record<string, string>>({})
const showCreate = ref(false)
const createValues = ref<Record<string, string>>({})

// 查询结果归属：起始业务模块 + 本次查询条件；迟到结果不会落地。
const query = useEntryQuery(() => ({ module: props.moduleKey, filters: filters.value }))
const rows = query.rows
const total = query.total
const exporter = useEntryExport()
const create = useEntryCreate()
const actions = useEntryAction()
const creating = create.creating

const filterFields = computed(() => meta.value.fields.slice(0, 3))

const displayError = computed(
  () => query.errorMessage.value || create.errorMessage.value || exporter.errorMessage.value,
)

const stats = computed(() => [
  { label: meta.value.metrics[0], value: total.value },
  {
    label: meta.value.metrics[1],
    value: rows.value.filter((row) => row.status === meta.value.statuses[1]).length,
  },
  {
    label: meta.value.metrics[2],
    value: rows.value.filter(
      (row) => row.status === meta.value.statuses[meta.value.statuses.length - 1],
    ).length,
  },
])
const statusSummary = computed(() =>
  meta.value.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

// 接续原上报：只在审批台、按原申请号没查到可办理草稿时出现。
// 用「已提交的查询条件」判断，而不是输入框里尚未查询的内容。
const resuming = ref(false)
const resumeMessage = ref('')
const resumeApplication = computed(
  () => query.activeScope.value.filters['关联申请']?.trim() ?? '',
)
const canResume = computed(() => {
  if (props.moduleKey !== 'approval') return false
  if (!resumeApplication.value) return false
  // 已按该申请号查到待办理（草稿）的审批单，就不需要接续。
  return !rows.value.some(
    (row) =>
      String(row['关联申请'] ?? '') === resumeApplication.value
      && String(row.status) === '草稿',
  )
})

// 跨模块联动数据
const crossFlowData = computed(() => {
  const flow = CROSS_FLOW_MAP[props.moduleKey]
  if (!flow) return { tips: [], targets: [], fromLabel: '' }
  const fromLabel = `${meta.value.name} → ${flow.label}`
  return {
    fromLabel,
    tips: [
      {
        id: 1,
        label: flow.label,
        count: rows.value.filter((row) => {
          const triggers: Record<string, string> = {
            application: '受理中',
            risk_assess: '已复核',
            approval: '已通过',
            contract: '已生效',
            repayment: '逾期中',
            review_report: '已审核',
          }
          return row.status === (triggers[props.moduleKey] || '')
        }).length,
      },
    ],
    targets: flow.targets.map((target) => ({
      ...target,
      count: 0, // 实际数量需通过API查询
    })),
  }
})

/**
 * 动作归属：动作只落在发起它的模块上（由后端按请求的模块 key 分派）。
 * 审批端只办理确已生成的审批单；风评原任务未确认时不会以审批待办身份出现，
 * 这条约束由后端派发台账保证，按钮清单与既有行为保持原样。
 */

function resetFilters() {
  filters.value = {}
  query.reset()
  void reload()
}

async function exportRows() {
  await exporter.exportRows(meta.value.key, filters.value)
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.value.fields.map((field) => [field, '']))
  showCreate.value = true
}

async function submitCreate() {
  const result = await create.submit(meta.value.key, createValues.value)
  if (!result.ok) return
  showCreate.value = false
  await reload()
}

async function runAction(action: string, row: EntryRow) {
  const module = meta.value.key
  // 风评「上报审批」在请求发出前先落盘意图，迟到/并发时凭同一请求号接续。
  const requestId = module === 'risk_assess' && action === '上报审批'
    ? ensureReportIntent(row)
    : undefined
  const result = await actions.dispatch(module, Number(row.id), action, {
    filters: filters.value,
    requestId,
    onSuccess: () => {
      if (requestId) clearIntent(requestId)
    },
  })
  if (result) await reload()
}

/** 上报意图：同一风险单复用已有请求号，避免重复上报开出多份审批。 */
function ensureReportIntent(row: EntryRow): string {
  const application = String(row['关联申请'] ?? '')
  const existing = findIntent(application)
  if (existing && existing.riskId === Number(row.id)) return existing.requestId
  const intent = {
    requestId: newRequestId(),
    module: 'risk_assess' as const,
    riskId: Number(row.id),
    application,
    createdAt: Date.now(),
  }
  saveIntent(intent)
  return intent.requestId
}

/** 接续原上报：凭原请求号从风评侧取回同一实际派发的审批草稿。 */
async function resumeOriginalDispatch() {
  resuming.value = true
  resumeMessage.value = ''
  try {
    const intent = findIntent(resumeApplication.value)
    if (!intent) throw new Error('找不到该申请号的原上报请求，无法接续')
    const result = await actions.resume(intent.riskId, intent.requestId)
    if (!result) throw new Error(actions.errorMessage.value || '接续失败')
    resumeMessage.value = result.message
    clearIntent(intent.requestId)
    // 接续成功后按同一条件重新查询，确认审批草稿已出现。
    await reload()
  } catch (error) {
    resumeMessage.value = error instanceof Error ? error.message : '接续失败'
  } finally {
    resuming.value = false
  }
}

async function reload() {
  // 查询条件按当前输入提交；输入未变时等同刷新当前页。
  return query.reload(filters.value)
}

watch(
  () => props.moduleKey,
  () => {
    // 切换模块：作废旧查询、清空旧结果，再按新模块重新查询。
    filters.value = {}
    query.reset()
    showCreate.value = false
    resumeMessage.value = ''
    void reload()
  },
)

onMounted(reload)
</script>
