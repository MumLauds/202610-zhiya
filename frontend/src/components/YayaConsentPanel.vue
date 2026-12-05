<script setup>
import YayaLoading from './YayaLoading.vue'
import { computed, onMounted, onUnmounted, ref, useId, watchEffect } from 'vue'
import { apiRequest, describeApiError } from '../api/client'
import { vModalFocus } from './modalFocus'
import AccountIcon from './AccountIcon.vue'
import { useOnboarding } from '../composables/useOnboarding'
import YayaGuideBubble from './onboarding/YayaGuideBubble.vue'

const props = defineProps({
  profileId: { type: Number, required: true },
  request: { type: Function, default: apiRequest },
  compact: Boolean,
  guided: Boolean,
})

const emit = defineEmits(['changed'])

// Change both the notice and its version whenever the disclosed data handling changes.
const noticeVersion = 'yaya-parent-v2'
const labels = { NOT_GRANTED: '未授权', EXPIRED: '已过期' }
const dateFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
const shortDate = new Intl.DateTimeFormat('sv-SE', { dateStyle: 'short' })
const lifetime = new AbortController()
const consent = ref(null)
const expiryDate = computed(() => consent.value?.expiresAt == null ? null : new Date(consent.value.expiresAt))
const needsReview = computed(() => consent.value?.status === 'REVIEW_REQUIRED'
  || (consent.value?.status === 'ACTIVE' && (consent.value.grantedAt == null
    || consent.value.grantedNoticeVersion !== consent.value.noticeVersion)))
const active = computed(() => consent.value?.status === 'ACTIVE' && !needsReview.value)
const canConfirm = computed(() => consent.value?.noticeVersion === noticeVersion
  && (needsReview.value || ['NOT_GRANTED', 'EXPIRED'].includes(consent.value.status)))
const state = computed(() => needsReview.value ? 'REVIEW_REQUIRED' : consent.value?.status)
const stateLabel = computed(() => {
  if (needsReview.value) return '请阅读当前说明，重新确认智能共读授权'
  if (active.value) return consent.value.deploymentEligible === true
    ? '已授权，可使用芽芽在线回应'
    : '授权已完成，当前账号暂未开通在线回应'
  return labels[state.value] || '暂时无法确认'
})
const dialogTitle = useId()
const detailsId = useId()
const detailsOpen = ref(false)
const noticeOpen = ref(false)
const confirmed = ref(false)
const pending = ref(false)
const error = ref('')
const flow = useOnboarding()
const targetId = useId()
const guiding = computed(() => props.guided && flow?.consenting.value && flow.overlay.value !== 'guide')
watchEffect(() => {
  if (guiding.value && !pending.value && active.value && consent.value?.deploymentEligible === true) {
    flow.continueToBooks()
  }
})

function openNotice(event) {
  // Pointer activation does not focus buttons in every browser.
  event.currentTarget.focus({ preventScroll: true })
  noticeOpen.value = true
}

function closeNotice() {
  if (pending.value) return
  noticeOpen.value = false
  confirmed.value = false
}

async function submit(method = 'GET') {
  if (pending.value || (method === 'PUT' && (!noticeOpen.value || !confirmed.value || !canConfirm.value))) return
  pending.value = true
  error.value = ''
  const verify = method !== 'GET' && guiding.value
  try {
    const path = `/child-profiles/${props.profileId}/yaya-consent`
    const options = { cache: 'no-store', signal: lifetime.signal }
    const result = await props.request(path, {
      ...options,
      method,
      body: method === 'PUT' ? { confirmed: true, noticeVersion } : undefined,
    })
    if (lifetime.signal.aborted) return
    if (method !== 'GET') {
      if (verify) consent.value = null
      emit('changed')
    }
    const verified = verify ? await props.request(path, { ...options, method: 'GET' }) : result
    if (!lifetime.signal.aborted) consent.value = verified.data
  } catch (cause) {
    if (!lifetime.signal.aborted) {
      consent.value = null
      error.value = describeApiError(cause)
    }
  } finally {
    confirmed.value = false
    pending.value = false
    if (method === 'PUT') closeNotice()
  }
}

onMounted(() => submit())
onUnmounted(() => lifetime.abort())
</script>

<template>
  <section class="yaya-consent" :class="{ 'yaya-consent--compact': compact }" :data-consent-state="state" aria-label="芽芽智能共读授权">
    <h3 v-if="compact"><AccountIcon name="sprout" /> 芽芽智能共读</h3>
    <h2 v-else>芽芽智能共读授权</h2>
    <YayaLoading v-if="pending && !consent" label="正在查询授权状态…" />
    <p v-if="consent" class="consent-state" :data-state="state" role="status">
      <span v-if="!compact">当前状态：</span><AccountIcon v-else :name="active ? 'check' : 'info'" /><strong>{{ stateLabel }}</strong>
    </p>
    <p v-else-if="compact && !pending" class="consent-state" role="status"><AccountIcon name="info" /> 暂时无法确认</p>
    <p v-if="compact && expiryDate && !needsReview" class="consent-summary">
      {{ consent.status === 'EXPIRED' ? '已到期：' : '有效至：' }}<time :datetime="expiryDate.toISOString()">{{ shortDate.format(expiryDate) }}</time>
    </p>
    <p v-else-if="compact && !consent && !pending" class="consent-summary">请展开授权管理，查看详情并刷新状态。</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <YayaGuideBubble v-if="guiding && !pending && !noticeOpen" title="和芽芽聊聊故事" :anchor="`[data-guide-id='${targetId}']`"
      :dismiss="active ? '去选绘本' : '暂时跳过'" @dismiss="flow.continueToBooks">
      <template v-if="active">授权已完成，在线回应是否可用以这里的状态为准。现在可以去选绘本了。</template>
      <template v-else>和芽芽在线聊故事需要为这个档案授权，可随时撤回。基础阅读随时可用，长期记忆需要另行授权。</template>
    </YayaGuideBubble>
    <button v-if="compact" class="consent-manage" type="button" data-guide="profile-yaya-consent" :data-guide-id="targetId"
      :aria-expanded="detailsOpen" :aria-controls="detailsId" @click="detailsOpen = !detailsOpen">
      {{ detailsOpen ? '收起授权管理' : '管理授权' }} <AccountIcon :name="detailsOpen ? 'down' : 'chevron'" />
    </button>
    <div v-if="!compact || detailsOpen" :id="detailsId" class="consent-details">
      <template v-if="consent">
        <p v-if="needsReview && expiryDate">补确认后保留原到期时间。</p>
        <p v-else-if="canConfirm">新授权有效期：{{ consent.durationDays }} 天，到期后可重新授权。</p>
        <p v-if="expiryDate">{{ consent.status === 'EXPIRED' ? '已到期：' : '有效至：' }}{{ dateFormat.format(expiryDate) }}</p>
      </template>
      <div class="consent-actions">
        <button type="button" :class="{ 'consent-primary': canConfirm }" :disabled="pending"
                aria-haspopup="dialog" @click="openNotice">
          {{ canConfirm ? '了解并授权' : '查看授权说明' }}
        </button>
        <button v-if="active || needsReview" type="button" :disabled="pending" @click="submit('DELETE')">撤回授权</button>
      </div>
      <button v-if="!pending" class="consent-refresh" type="button" @click="submit()">刷新状态</button>
    </div>
  </section>

  <Teleport to="body">
    <div v-if="noticeOpen" class="consent-backdrop" @click.self="closeNotice">
      <section v-modal-focus="closeNotice" class="consent-dialog" role="dialog" aria-modal="true" :aria-labelledby="dialogTitle">
        <h2 :id="dialogTitle" tabindex="-1" data-modal-initial-focus>芽芽智能共读授权说明</h2>
        <div class="consent-notice">
          <p>本授权仅适用于芽芽 2.0 的亲子共读文字回应。</p>
          <dl>
            <div><dt>服务商</dt><dd>阿里云百炼</dd></div>
            <div><dt>服务地域</dt><dd>北京</dd></div>
            <div><dt>模型</dt><dd>Qwen3.8-Flash</dd></div>
          </dl>
          <h3>会发送哪些内容</h3>
          <p>为生成共读回应，芽芽 2.0 会发送经过安全筛查的本次提问或回答、已读绘本片段及必要的芽芽回应。百炼可能按服务协议留存调用数据。</p>
          <h3>到期与撤回</h3>
          <p v-if="needsReview && expiryDate">本次补确认保留原到期时间。</p>
          <p v-else-if="consent">新授权有效期为 {{ consent.durationDays }} 天。你可以随时在档案页撤回。</p>
          <p v-else>你可以随时在档案页撤回授权。</p>
          <p>到期或撤回后，芽芽 2.0 停止接受新的文字模型调用。已获准的请求可能继续完成，基础阅读仍可继续。旧版共读模型沿用原有设置。</p>
          <a href="https://help.aliyun.com/zh/model-studio/privacy-notice" target="_blank" rel="noopener noreferrer">查看阿里云百炼隐私说明（新窗口）</a>
        </div>
        <form v-if="canConfirm" class="consent-dialog-footer" @submit.prevent="submit('PUT')">
          <label><input v-model="confirmed" type="checkbox" :disabled="pending"> 我已阅读说明，同意为此档案开启芽芽智能共读授权。</label>
          <div class="consent-actions">
            <button type="button" :disabled="pending" @click="closeNotice">取消</button>
            <button type="submit" class="consent-primary" :disabled="!confirmed || pending">
              {{ pending ? '正在提交…' : '确认授权' }}
            </button>
          </div>
        </form>
        <div v-else class="consent-dialog-footer">
          <p v-if="!consent">暂时无法确认授权状态。请关闭说明并刷新状态后再操作。</p>
          <p v-else-if="needsReview">{{ stateLabel }}</p>
          <p v-else-if="consent.noticeVersion !== noticeVersion" role="alert">授权说明已更新，请刷新页面后再授权。</p>
          <div class="consent-actions"><button type="button" @click="closeNotice">关闭</button></div>
        </div>
      </section>
    </div>
  </Teleport>
</template>

<style scoped>
.yaya-consent { display: grid; gap: .7rem; padding: 1rem; border: 1px solid #d8dfd4; border-radius: 16px; background: var(--family-paper, #fffaf0); color: #263b31; }
.yaya-consent h2, .yaya-consent h3, .yaya-consent p, .consent-dialog h2, .consent-dialog h3,
.consent-dialog p, .consent-notice dl, .consent-notice dd { margin: 0; }
.yaya-consent h2 { font-size: 1.1rem; }
.consent-notice a { color: #275d44; text-decoration: underline; justify-self: start; }
.yaya-consent button, .consent-dialog button { justify-self: start; min-height: 42px; padding: .55rem .9rem; border: 1px solid #acc1b1; border-radius: 999px; background: var(--family-paper, #fffaf0); color: #275d44; cursor: pointer; }
.yaya-consent button:disabled, .consent-dialog button:disabled { opacity: .5; cursor: default; }
.yaya-consent .consent-primary, .consent-dialog .consent-primary { background: #355f49; border-color: #355f49; color: #fff; }
.consent-actions { display: flex; flex-wrap: wrap; gap: .6rem; }
.yaya-consent .consent-refresh { border-color: transparent; text-decoration: underline; }
.consent-details { display: grid; gap: .65rem; min-width: 0; }
.yaya-consent--compact { position: relative; gap: .38rem; background: #f8f1e6; border-color: transparent; padding: .8rem; align-content: start; }
.yaya-consent--compact[data-consent-state="ACTIVE"] { background: #edf2e2; }
.yaya-consent--compact[data-consent-state="EXPIRED"] { background: #fcece3; }
.yaya-consent--compact h3, .yaya-consent--compact .consent-state, .consent-manage { display: flex; align-items: center; gap: .45rem; }
.yaya-consent--compact h3 { font-size: 1rem; }
.yaya-consent--compact h3 svg { color: #6b853f; }
.yaya-consent--compact svg { flex: none; width: 1.15rem; height: 1.15rem; }
.yaya-consent--compact .consent-state {
  width: fit-content; margin-inline-start: 1.6rem; padding: .15rem .55rem; border-radius: 999px;
  background: #f6e3ba; color: #754a13; font-size: .82rem; font-weight: 700;
}
.yaya-consent--compact .consent-state[data-state="ACTIVE"] { color: #2e5a30; background: #dcebc8; }
.yaya-consent--compact .consent-state[data-state="EXPIRED"] { color: #943b2b; background: #f8d5c7; }
.yaya-consent--compact .consent-summary { margin-inline-start: 1.6rem; color: #515a51; font-size: .79rem; line-height: 1.45; }
.yaya-consent--compact .consent-manage { min-height: 2.2rem; margin-inline-start: 1.6rem; padding: .25rem .6rem; border-color: transparent; border-radius: 999px; }
.yaya-consent--compact .consent-manage:hover { background: #fff9; }
.yaya-consent--compact .consent-details { font-size: .85rem; border-top: 1px solid #eadecc; padding-top: .65rem; }
.consent-backdrop { position: fixed; inset: 0; z-index: 1100; display: grid; place-items: center; padding: 1rem; background: #18292080; }
.consent-dialog { width: min(100%, 35rem); max-height: calc(100dvh - 2rem); display: flex; flex-direction: column; overflow: hidden; border-radius: 1.25rem; background: #fffdf8; color: #263b31; box-shadow: 0 12px 40px #15281f30; }
.consent-dialog h2 { padding: 1.25rem 1.25rem .6rem; font-size: 1.25rem; }
.consent-notice { display: grid; gap: .65rem; overflow: auto; overscroll-behavior: contain; padding: 0 1.25rem 1rem; line-height: 1.55; }
.consent-notice h3 { margin-top: .35rem; font-size: 1rem; }
.consent-notice dl { display: grid; gap: .35rem; padding: .75rem; border-radius: .7rem; background: #edf2e8; }
.consent-notice dl div { display: grid; grid-template-columns: 5rem 1fr; }
.consent-notice dt { font-weight: 600; }
.consent-dialog-footer { display: grid; gap: .85rem; padding: 1rem 1.25rem; border-top: 1px solid #d8dfd4; }
.consent-dialog-footer label { display: flex; align-items: flex-start; gap: .5rem; }
.consent-dialog-footer input { flex: none; margin-top: .25em; accent-color: #355f49; }
.consent-dialog-footer .consent-actions { justify-content: flex-end; }

@media (max-width: 600px) {
  .consent-backdrop { place-items: end center; padding: 0; }
  .consent-dialog { max-height: calc(100dvh - 1rem); border-radius: 1.25rem 1.25rem 0 0; }
  .consent-dialog-footer { padding-bottom: max(1rem, env(safe-area-inset-bottom)); }
  .consent-dialog-footer button { flex: 1; }
}
</style>
