<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { vModalFocus } from '../../components/modalFocus'
import { adminAges, adminDate, adminStatuses } from '../../data/adminSections'
import { useAdminResource } from './useAdminResource'

const props = defineProps({ section: { type: String, required: true } })
const tab = ref({ users: 'users', agent: 'agents', system: 'system/health' }[props.section] || 'consents')
const tabs = {
  users: [['users', '家长账号'], ['child-profiles', '儿童档案']],
  agent: [['agents', '运行与配置'], ['diagnostics', '调用诊断'], ['agents/usage', '用量与费用']],
  system: [['system/health', '服务健康'], ['deployments', '部署回执'], ['events', '异常事件'], ['audit-events', '操作审计']],
}
const columns = {
  users: [['guardianId', '家长 ID'], ['accountLabel', '脱敏账号'], ['createdAt', '注册时间'], ['profiles', '儿童档案'], ['readingSessions', '阅读会话']],
  'child-profiles': [['profileId', '档案 ID'], ['guardianId', '家长 ID'], ['ageBand', '年龄段'], ['interestCount', '兴趣标签数量'],
    ['minutes', '每日目标（分钟）'], ['createdAt', '创建时间']],
  consents: [['profileId', '档案 ID'], ['guardianId', '家长 ID'], ['status', '授权状态'], ['grantedAt', '授权时间'],
    ['expiresAt', '到期时间'], ['deploymentEligible', '出站名单'], ['verifiedAt', '核验时间']],
  'audit-events': [['adminId', '管理员 ID'], ['action', '操作'], ['resourceType', '资源类型'], ['resourceId', '资源 ID'],
    ['requestId', 'Request ID'], ['occurredAt', '时间'], ['outcome', '结果']],
  'agents/usage': [['day', '日期'], ['reservations', '预算预留记录'], ['priced', '已计价记录'], ['estimatedCostMicros', '估算费用']],
}

const page = ref(1)
const pageSize = 20
const draft = reactive({ query: '', guardianId: '', ageBand: '', since: '', until: '', requestId: '' })
const applied = ref({})
const params = computed(() => columns[tab.value] && tab.value !== 'agents/usage' ? { ...applied.value, page: page.value, pageSize } : {})
const { data, loading, error, reload } = useAdminResource(
  () => ['diagnostics', 'deployments', 'events'].includes(tab.value) ? null : tab.value, params,
)
const daily = ref(null)
const detail = useAdminResource(() => daily.value ? 'consents/' + daily.value : null, ref({}))
const profileDetails = detail.data
const detailLoading = detail.loading
const detailError = detail.error

const staticStatus = ref('NOT_CHECKED')
const receipt = ref(null)
const receiptLoading = ref(true)
const checks = new AbortController()

onMounted(async () => {
  if (props.section !== 'system') return
  await Promise.allSettled([
    fetch('/assets/account-yaya.webp', { method: 'HEAD', cache: 'no-store', signal: checks.signal }).then(response => {
      staticStatus.value = response.ok && response.headers.get('content-type')?.startsWith('image/') ? 'AVAILABLE' : 'UNAVAILABLE'
    }).catch(() => { staticStatus.value = 'UNAVAILABLE' }),
    fetch('/_deployment/current.json', { cache: 'no-store', signal: checks.signal }).then(async response => {
      if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) return
      const value = await response.json()
      if (!/^[a-f0-9]{40}$/.test(value?.revision)) return
      receipt.value = { revision: value.revision, previous: /^[a-f0-9]{40}$/.test(value.previous) ? value.previous : null,
        run: typeof value.run === 'string' && /^\d+-\d+$/.test(value.run) ? value.run : null }
    }).catch(() => {}).finally(() => { receiptLoading.value = false }),
  ])
})
onUnmounted(() => checks.abort())

function changeTab(value) {
  tab.value = value
  page.value = 1
  applied.value = {}
  for (const key in draft) draft[key] = ''
}

function filter() {
  page.value = 1
  if (tab.value === 'users') {
    applied.value = { query: draft.query.trim(), since: draft.since ? Date.parse(draft.since + 'T00:00:00') : null,
      until: draft.until ? Date.parse(draft.until + 'T00:00:00') + 86_400_000 : null }
  } else if (tab.value === 'audit-events') applied.value = { requestId: draft.requestId.trim() }
  else applied.value = { guardianId: draft.guardianId, ...(tab.value === 'child-profiles' ? { ageBand: draft.ageBand } : {}) }
}

function format(field, value) {
  if (field.endsWith('At')) return adminDate(value)
  if (field === 'ageBand') return adminAges[value] || '—'
  if (field === 'deploymentEligible') return value ? '允许' : '未列入'
  if (field === 'estimatedCostMicros') return value == null ? '—' : '¥' + (value / 1_000_000).toFixed(6)
  return adminStatuses[value] || value || (value === 0 ? 0 : '—')
}
</script>

<template>
  <section>
    <p v-if="section === 'users'" class="management-muted">按管理员权限查询必要资料。账号脱敏，账号启停状态目前无记录。</p>
    <p v-if="section === 'consent'" class="management-muted">核对芽芽出站名单、家长授权和最新儿童阅读授权。绘本来源、证据状态依赖具体会话。</p>
    <nav v-if="tabs[section]" class="admin-tabs" aria-label="模块分类">
      <button v-for="[key, label] in tabs[section]" :key="key" type="button"
              :class="{ active: tab === key }" :aria-pressed="tab === key" @click="changeTab(key)">{{ label }}</button>
    </nav>

    <section v-if="tab === 'diagnostics' || tab === 'events'" class="management-panel">
      <h2>{{ tab === 'diagnostics' ? '模型调用诊断暂未接入' : '异常事件暂未接入' }}</h2>
      <p v-if="tab === 'diagnostics'">创作工坊的 model_response_diagnostic 当前写入服务日志，尚无可查询的脱敏诊断库。</p>
      <p v-else>运行异常暂未集中持久化。可在操作审计中按 Request ID 查找管理记录。</p>
    </section>
    <section v-else-if="tab === 'deployments'" class="management-panel">
      <h2>当前发布回执</h2>
      <p v-if="receiptLoading" role="status">正在读取…</p>
      <dl v-else-if="receipt" class="management-facts">
        <dt>Git commit SHA</dt><dd>{{ receipt.revision }}</dd>
        <dt>上一版本</dt><dd>{{ receipt.previous || '—' }}</dd>
        <dt>发布运行编号</dt><dd>{{ receipt.run || '—' }}</dd>
      </dl>
      <p v-else>当前环境暂未提供公开发布回执。</p>
    </section>
    <template v-else>
      <form v-if="['users', 'child-profiles', 'consents', 'audit-events'].includes(tab)" class="management-filters" @submit.prevent="filter">
        <template v-if="tab === 'users'">
          <label>账号或 ID<input v-model="draft.query" maxlength="64" placeholder="输入 ID 或完整脱敏账号"></label>
          <label>注册起日<input v-model="draft.since" type="date"></label>
          <label>注册止日<input v-model="draft.until" type="date" :min="draft.since || undefined"></label>
        </template>
        <label v-else-if="tab === 'audit-events'">Request ID<input v-model="draft.requestId" maxlength="64"></label>
        <template v-else>
          <label>家长 ID<input v-model="draft.guardianId" type="number" min="1" max="9007199254740991" step="1"></label>
          <label v-if="tab === 'child-profiles'">年龄段
            <select v-model="draft.ageBand"><option value="">全部</option><option v-for="(label, key) in adminAges" :key="key" :value="key">{{ label }}</option></select>
          </label>
        </template>
        <button class="secondary" type="submit">查询</button>
      </form>
      <p v-if="loading" class="management-panel" role="status">正在读取…</p>
      <div v-else-if="error" class="management-panel" role="alert">{{ error }} <button class="secondary" type="button" @click="reload">重试</button></div>
      <template v-else-if="data">
        <section v-if="tab === 'agents' || tab === 'system/health'" class="management-panel">
          <template v-if="tab === 'system/health'">
            <h2>服务健康</h2>
            <dl class="management-facts">
              <dt>FastAPI</dt><dd>{{ adminStatuses[data.api] }}</dd>
              <dt>SQLite</dt><dd>{{ adminStatuses[data.database] }}</dd>
              <dt>媒体根目录</dt><dd>{{ adminStatuses[data.media] }}</dd>
              <dt>前端静态资源</dt><dd>{{ adminStatuses[staticStatus] }}</dd>
            </dl>
          </template>
          <h2>AI 服务配置</h2>
          <div class="management-scroll" role="region" aria-label="服务配置列表" tabindex="0">
            <table class="management-table">
              <thead><tr><th>服务</th><th>配置</th><th>模型</th><th>模式</th><th>Token 上限</th><th>超时（秒）</th><th>并发</th><th>可用性</th></tr></thead>
              <tbody><tr v-for="service in data.services" :key="service.name">
                <th scope="row">{{ service.name }}</th><td>{{ service.configured ? '已配置' : '配置缺失' }}</td>
                <td>{{ service.model || '—' }}</td><td>{{ service.mode || '—' }}</td><td>{{ service.maxTokens ?? '—' }}</td>
                <td>{{ service.timeoutSeconds ?? '—' }}</td><td>{{ service.concurrency ?? '—' }}</td><td>{{ adminStatuses[service.availability] }}</td>
              </tr></tbody>
            </table>
          </div>
        </section>
        <template v-else>
          <p v-if="tab === 'agents/usage'" class="management-muted">估算费用按芽芽预算账本汇总：已结算的调用计入结算额，未取得结算金额的调用计入预留额。供应商 Token 用量与成功率暂未接入。</p>
          <section v-if="!data.items.length" class="management-panel" role="status">{{ data.status === 'NOT_CONNECTED' ? '暂未接入' : '暂无记录' }}</section>
          <div v-else class="management-scroll" role="region" aria-label="查询结果" tabindex="0">
            <table class="management-table">
              <thead><tr><th v-for="[key, label] in columns[tab]" :key="key" scope="col">{{ label }}</th><th v-if="tab === 'consents'" scope="col">操作</th></tr></thead>
              <tbody><tr v-for="row in data.items" :key="row.id ?? row.profileId ?? row.guardianId ?? row.day">
                <td v-for="[key] in columns[tab]" :key="key">
                  <span v-if="key === 'status' || key === 'outcome'" class="management-badge" :data-status="row[key]">{{ format(key, row[key]) }}</span>
                  <template v-else>{{ format(key, row[key]) }}</template>
                </td>
                <td v-if="tab === 'consents'"><button class="secondary" type="button" @click="daily = row.profileId">核验授权</button></td>
              </tr></tbody>
            </table>
          </div>
          <div v-if="tab !== 'agents/usage'" class="management-pagination">
            <button class="secondary" type="button" :disabled="page === 1" @click="page -= 1">上一页</button>
            <span>第 {{ page }} 页</span>
            <button class="secondary" type="button" :disabled="data.items.length < pageSize" @click="page += 1">下一页</button>
          </div>
        </template>
      </template>
    </template>

    <div v-if="daily" class="modal-backdrop" @click.self="daily = null">
      <section v-modal-focus="() => daily = null" class="modal-card" role="dialog" aria-modal="true" aria-labelledby="management-consent-title">
        <div class="modal-head"><h2 id="management-consent-title">档案 #{{ daily }} 授权核验</h2>
          <button class="modal-close" type="button" aria-label="关闭" @click="daily = null">×</button>
        </div>
        <p v-if="detailLoading" role="status">正在核验…</p>
        <p v-else-if="detailError" role="alert">{{ detailError }}</p>
        <template v-else-if="profileDetails">
          <dl class="management-facts">
            <dt>芽芽授权</dt><dd>{{ adminStatuses[profileDetails.status] }}</dd>
            <dt>家长加入部署</dt><dd>{{ profileDetails.enrolled ? '已加入' : '未加入' }}</dd>
            <dt>档案出站名单</dt><dd>{{ profileDetails.deploymentEligible ? '允许' : '未列入' }}</dd>
            <dt>核验时间</dt><dd>{{ adminDate(profileDetails.verifiedAt) }}</dd>
            <dt>检查结果</dt><dd>{{ profileDetails.diagnosis.join(' · ') || '暂无可判定的异常' }}</dd>
            <template v-if="profileDetails.childReadingGrant">
              <dt>儿童阅读授权范围</dt><dd>{{ profileDetails.childReadingGrant.books }} 个绘本版本</dd>
              <dt>签发时间</dt><dd>{{ adminDate(profileDetails.childReadingGrant.issuedAt) }}</dd>
              <dt>到期时间</dt><dd>{{ adminDate(profileDetails.childReadingGrant.expiresAt) }}</dd>
              <dt>撤回时间</dt><dd>{{ adminDate(profileDetails.childReadingGrant.revokedAt) }}</dd>
            </template>
            <template v-else><dt>儿童阅读授权</dt><dd>暂无记录</dd></template>
          </dl>
        </template>
      </section>
    </div>
  </section>
</template>
