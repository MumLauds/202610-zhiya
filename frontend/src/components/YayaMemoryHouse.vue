<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { apiRequest, describeApiError } from '../api/client'
import YayaConsentPanel from './YayaConsentPanel.vue'
import AccountIcon from './AccountIcon.vue'
import { vModalFocus } from './modalFocus'

const props = defineProps({
  profileId: { type: Number, required: true },
  nickname: { type: String, default: '' },
  request: { type: Function, default: apiRequest },
})
const kinds = {
  INTEREST: '兴趣', STORY_PREFERENCE: '绘本偏好', INTERACTION_PREFERENCE: '共读偏好',
  SHARED_EXPERIENCE: '一起读过', OPEN_TOPIC: '下次接着聊',
}
const states = {
  ACTIVE: '芽芽记住了', PENDING_REVIEW: '等待确认', ARCHIVED: '已归档', REJECTED: '已拒绝',
}
const consentLabels = {
  ACTIVE: '记忆已开启', PAUSED: '记忆已暂停', EXPIRED: '授权已过期',
  NOT_GRANTED: '尚未授权', AGENT_CONSENT_REQUIRED: '需要重新确认授权',
}
const settings = ref(null)
const canEnroll = computed(() => settings.value?.enabled && settings.value.deploymentEligible === true)
const canGrant = computed(() => canEnroll.value && settings.value.agentConsentReady
  && !['ACTIVE', 'PAUSED'].includes(settings.value.status))
const statusLabel = computed(() => {
  if (!settings.value) return error.value ? '暂时无法读取设置' : '正在读取设置'
  if (!settings.value.enabled) return '暂未开放'
  if (!canEnroll.value) return '当前档案未参与试运行'
  return consentLabels[settings.value.status]
})
const cards = ref([])
const category = ref('')
const page = ref(1)
const hasMore = ref(false)
const busy = ref(false)
const error = ref('')
const checkRequired = ref(false)
const dialog = ref(null)
const confirmed = ref(false)
const lifetime = new AbortController()
const base = `/child-profiles/${props.profileId}`
const dates = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium' })

async function call(path, options = {}) {
  return props.request(base + path, { cache: 'no-store', signal: lifetime.signal, ...options })
}

async function run(operation) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await operation()
  } catch (cause) {
    if (!lifetime.signal.aborted) {
      error.value = describeApiError(cause)
      checkRequired.value = cause.code === 'REQUEST_OUTCOME_UNKNOWN' || cause.status === 409
    }
  } finally {
    busy.value = false
  }
}

async function load(next = 1) {
  const params = new URLSearchParams({ page: next })
  if (category.value) params.set('type', category.value)
  const { data } = await call(`/memories?${params}`)
  cards.value = data.items
  page.value = data.page
  hasMore.value = data.hasMore
}

function refresh() {
  return run(async () => {
    settings.value = (await call('/memory-settings')).data
    if (settings.value.enabled && settings.value.hasConsent) await load()
    else { cards.value = []; page.value = 1; hasMore.value = false }
    checkRequired.value = false
  })
}

function open(event, action, card = null) {
  event.currentTarget.focus()
  confirmed.value = false
  dialog.value = { action, card, value: card?.value, status: card?.status }
}

function close() {
  if (!busy.value) dialog.value = null
}

function submit() {
  return run(async () => {
    const { action, card, value, status } = dialog.value
    if (action === 'grant') {
      if (!canGrant.value || !confirmed.value || settings.value.noticeVersion !== 'yaya-memory-v1') return
      settings.value = (await call('/memory-consent', {
        method: 'PUT', body: { confirmed: true, noticeVersion: 'yaya-memory-v1' },
      })).data
    } else if (action === 'revoke') {
      settings.value = (await call('/memory-consent', { method: 'DELETE' })).data
      cards.value = []
      page.value = 1
      hasMore.value = false
      category.value = ''
    } else if (action === 'delete') {
      await call(`/memories/${card.memoryId}`, { method: 'DELETE' })
      cards.value = cards.value.filter(item => item.memoryId !== card.memoryId)
    } else {
      const body = { expectedRevision: card.revision, status }
      if (value !== card.value) body.value = value
      const { data } = await call(`/memories/${card.memoryId}`, { method: 'PATCH', body })
      cards.value = cards.value.map(item => item.memoryId === card.memoryId ? data : item)
    }
    dialog.value = null
    if (settings.value.enabled && settings.value.hasConsent) await load()
  })
}

function pause(paused) {
  return run(async () => {
    settings.value = (await call('/memory-settings', { method: 'PATCH', body: { paused } })).data
  })
}

onMounted(refresh)
onUnmounted(() => lifetime.abort())
</script>

<template>
  <section class="memory-house" :aria-busy="busy">
    <div class="account-card memory-intro">
      <div>
        <span class="memory-status"><AccountIcon name="sprout" />{{ statusLabel }}</span>
        <h2>{{ canEnroll && !settings.hasConsent ? '让芽芽记住孩子的阅读小发现' : (nickname || '孩子') + '的共读记忆' }}</h2>
        <p v-if="settings?.enabled === false || (canEnroll && !settings.hasConsent)">芽芽可以记住孩子喜欢的故事、感兴趣的主题，以及希望下次继续聊的话题。</p>
        <template v-if="settings?.enabled === false">
          <p>长期记忆目前尚未开放。<template v-if="settings.agentConsentReady">这个档案已完成智能共读授权。</template>开放后，仍需由家长为当前儿童档案单独确认长期记忆授权。</p>
          <p>正常绘本阅读和智能共读不受影响。</p>
        </template>
        <p v-if="canEnroll && !settings.hasConsent">记忆仅用于这个档案的共读。授权最长 {{ settings.durationDays }} 天，到期停止使用。</p>
        <p v-if="canEnroll && settings.hasConsent">你可以查看、修改或删除这个档案的记忆。撤销授权会清空记忆。</p>
        <p v-if="settings?.enabled && !canEnroll && !settings.hasConsent">当前档案暂不能开启长期记忆，正常共读不受影响。</p>
        <p v-if="settings?.enabled && !canEnroll && settings.hasConsent">当前档案的记忆暂不用于后续共读。你仍可查看、修改或删除记忆，也可以撤销授权。正常共读不受影响。</p>
        <template v-if="canEnroll && !settings.agentConsentReady">
          <p>请先为这个档案确认智能共读授权。完成后，你可以单独决定是否保存长期记忆。</p>
          <YayaConsentPanel :profile-id="profileId" :request="request" @changed="refresh" />
        </template>
        <p v-if="canEnroll && settings.status === 'AGENT_CONSENT_REQUIRED' && settings.agentConsentReady">智能共读授权已更新，请为当前档案重新确认长期记忆授权。</p>
        <p v-if="canEnroll && settings.hasConsent && settings.expiresAt">本次授权有效至 {{ dates.format(settings.expiresAt) }}。</p>
        <p v-if="settings?.hasConsent && !settings.enabled">记忆功能已关闭，您仍可撤销已有授权并删除记忆。</p>
        <div v-if="canEnroll || settings?.hasConsent" class="memory-actions">
          <button v-if="canGrant"
                  class="primary" type="button" :disabled="busy || checkRequired" @click="open($event, 'grant')">查看授权说明并开启</button>
          <button v-if="canEnroll && ['ACTIVE', 'PAUSED'].includes(settings.status)" class="secondary" type="button"
                  :disabled="busy || checkRequired" @click="pause(settings.status === 'ACTIVE')">{{ settings.status === 'ACTIVE' ? '暂停记忆' : '恢复记忆' }}</button>
          <button v-if="settings.hasConsent" class="secondary memory-danger" type="button"
                  :disabled="busy || checkRequired" @click="open($event, 'revoke')">撤销并删除全部</button>
        </div>
      </div>
      <img src="/assets/yaya-memory-reading.webp" alt="" width="312" height="448">
    </div>
    <p v-if="error && !dialog" class="account-data-error" role="alert">{{ error }} <button class="secondary" type="button" @click="refresh">重新读取</button></p>
    <template v-if="settings?.enabled && settings.hasConsent">
      <label class="memory-filter">记忆类别
        <select v-model="category" :disabled="busy || checkRequired" @change="run(() => load())">
          <option value="">全部类别</option>
          <option v-for="(label, type) in kinds" :key="type" :value="type">{{ label }}</option>
        </select>
      </label>
      <p v-if="!cards.length && !busy" class="account-card" role="status">这里还没有符合条件的记忆。</p>
      <div class="memory-cards">
        <article v-for="card in cards" :key="card.memoryId" class="account-card memory-card">
          <div class="memory-card-label"><span>{{ kinds[card.type] }}</span><strong :data-status="card.status">{{ states[card.status] }}</strong></div>
          <h3>{{ card.value }}</h3>
          <small>最近更新 {{ dates.format(card.updatedAt) }}</small>
          <details>
            <summary>共读来源（{{ card.evidenceCount }}）</summary>
            <ul>
              <li v-for="source in card.sources" :key="source.eventId">
                《{{ source.title }}》第 {{ source.pageNumber }} 页 · {{ dates.format(source.observedAt) }}
              </li>
            </ul>
            <small v-if="card.sources.length < card.evidenceCount">显示最近 {{ card.sources.length }} 条来源。</small>
          </details>
          <div class="memory-actions">
            <button class="secondary" type="button" :disabled="busy || checkRequired" @click="open($event, 'edit', card)">修改或审核</button>
            <button class="secondary memory-danger" type="button" :disabled="busy || checkRequired" @click="open($event, 'delete', card)">删除</button>
          </div>
        </article>
      </div>
      <div v-if="page > 1 || hasMore" class="memory-actions">
        <button class="secondary" type="button" :disabled="busy || checkRequired || page === 1" @click="run(() => load(page - 1))">上一页</button>
        <span>第 {{ page }} 页</span>
        <button class="secondary" type="button" :disabled="busy || checkRequired || !hasMore" @click="run(() => load(page + 1))">下一页</button>
      </div>
    </template>
    <Teleport to="body">
      <div v-if="dialog" class="modal-backdrop" @click.self="close">
        <form v-modal-focus="close" class="modal-card confirm-card memory-dialog" role="dialog" aria-modal="true"
              aria-labelledby="memory-dialog-title" @submit.prevent="submit">
          <h2 id="memory-dialog-title" tabindex="-1" data-modal-initial-focus>{{ { grant: '长期记忆授权', revoke: '撤销并删除全部记忆？', edit: '修改或审核记忆', delete: '删除这条记忆？' }[dialog.action] }}</h2>
          <template v-if="dialog.action === 'grant'">
            <p>独立授权最长 {{ settings.durationDays }} 天，并在芽芽智能共读授权到期时失效。授权后的合格共读输入可能由千问提取阅读兴趣、偏好或下次话题。</p>
            <p>暂停会停止提取和使用，撤销会删除已保存的记忆和来源关联。原有阅读记录仍可在成长记录查看。</p>
            <label><input v-model="confirmed" type="checkbox"> 我已阅读并同意为当前儿童档案开启记忆。</label>
          </template>
          <template v-else-if="dialog.action === 'edit'">
            <label>记忆内容 <input v-model.trim="dialog.value" maxlength="60" required :readonly="dialog.card.type === 'SHARED_EXPERIENCE'"></label>
            <label>状态
              <select v-model="dialog.status">
                <option v-for="(label, state) in states" :key="state" :value="state">{{ label }}</option>
              </select>
            </label>
          </template>
          <p v-else-if="dialog.action === 'revoke'">撤销后，芽芽将停止为这个儿童档案提取和使用长期记忆，并删除已经保存的记忆及其来源关联。正常阅读历史会保留。</p>
          <p v-else>{{ dialog.card.value }}</p>
          <p v-if="error" role="alert">{{ error }}</p>
          <div class="memory-actions">
            <button class="secondary" type="button" :disabled="busy" @click="close">取消</button>
            <button class="primary" type="submit" :disabled="busy || checkRequired || (dialog.action === 'grant' && !confirmed)">确认{{ { grant: '授权', revoke: '撤销', edit: '保存', delete: '删除' }[dialog.action] }}</button>
          </div>
        </form>
      </div>
    </Teleport>
  </section>
</template>

<style scoped>
.memory-house { display: grid; gap: 18px; }
.memory-intro { display: flex; justify-content: space-between; align-items: center; gap: .75rem; background: #f4f2e3; }
.memory-intro img { inline-size: clamp(3.5rem, 15vw, 7rem); block-size: auto; flex: none; }
.memory-intro h2, .memory-card h3 { margin-block: .45rem; overflow-wrap: anywhere; }
.memory-intro p { max-inline-size: 54ch; }
.memory-status, .memory-card-label, .memory-actions { display: flex; align-items: center; gap: .5rem; flex-wrap: wrap; }
.memory-status svg { inline-size: 1.25rem; }
.memory-filter, .memory-dialog label { display: flex; align-items: center; gap: .65rem; flex-wrap: wrap; }
.memory-filter select, .memory-dialog select, .memory-dialog input:not([type="checkbox"]) {
  min-height: 42px; border: 1px solid #b7beaa; border-radius: 12px; padding: .55rem .7rem; color: inherit; background: var(--family-paper);
}
.memory-dialog input:not([type="checkbox"]) { flex: 1; min-inline-size: 0; }
.memory-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(18rem, 100%), 1fr)); gap: .85rem; }
.memory-card-label { justify-content: space-between; font-size: .875rem; }
.memory-card-label strong { padding: .25rem .65rem; border-radius: 999px; background: #e5edda; color: #315239; }
.memory-card-label strong[data-status="PENDING_REVIEW"] { background: #faebc6; color: #674718; }
.memory-card-label strong[data-status="ARCHIVED"], .memory-card-label strong[data-status="REJECTED"] { background: #ede8e0; color: #574c42; }
.memory-card details { margin-block: .8rem; }
.memory-card details li { margin-block: .25rem; }
.memory-card summary { cursor: pointer; }
.memory-actions :is(button, span) { min-block-size: 2.6rem; align-content: center; }
.memory-danger { color: #9a3728; }
.memory-dialog { display: grid; gap: .85rem; max-block-size: 90dvh; overflow-y: auto; }
</style>
