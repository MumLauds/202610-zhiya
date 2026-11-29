<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { apiRequest, describeApiError } from '../api/client'

const props = defineProps({
  profileId: { type: Number, required: true },
  request: { type: Function, default: apiRequest },
})

// Change both the notice and its version whenever the disclosed data handling changes.
const noticeVersion = 'yaya-parent-v1'
const labels = { NOT_GRANTED: '未授权', ACTIVE: '已授权', EXPIRED: '已过期' }
const dateFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
const lifetime = new AbortController()
const consent = ref(null)
const confirmed = ref(false)
const pending = ref(false)
const error = ref('')

async function submit(method = 'GET') {
  if (pending.value || (method === 'PUT' && (!confirmed.value || consent.value?.noticeVersion !== noticeVersion))) return
  pending.value = true
  error.value = ''
  try {
    const { data } = await props.request(`/child-profiles/${props.profileId}/yaya-consent`, {
      method,
      cache: 'no-store',
      signal: lifetime.signal,
      body: method === 'PUT' ? { confirmed: true, noticeVersion } : undefined,
    })
    consent.value = data
  } catch (cause) {
    if (!lifetime.signal.aborted) {
      consent.value = null
      error.value = describeApiError(cause)
    }
  } finally {
    confirmed.value = false
    pending.value = false
  }
}

onMounted(() => submit())
onUnmounted(() => lifetime.abort())
</script>

<template>
  <section class="yaya-consent" aria-label="芽芽智能共读授权">
    <h2>芽芽智能共读授权</h2>
    <p>在亲子共读中，芽芽会将经安全筛查的这次提问或回答、已读绘本片段，以及必要的芽芽回应发送给阿里云百炼（北京），由 Qwen3.8-Flash 生成共读回应。</p>
    <p>百炼可能按服务协议留存调用数据。授权到期或撤回后，芽芽停止后续发送，基础阅读仍可继续。</p>
    <a href="https://help.aliyun.com/zh/model-studio/privacy-notice" target="_blank" rel="noopener noreferrer">查看阿里云百炼隐私说明（新窗口）</a>

    <p v-if="pending && !consent" role="status">正在查询授权状态…</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="consent">
      <p role="status">当前状态：<strong>{{ labels[consent.status] }}</strong></p>
      <p>授权有效期：{{ consent.durationDays }} 天，到期后可重新授权。</p>
      <p v-if="consent.expiresAt">{{ consent.status === 'EXPIRED' ? '已到期：' : '有效至：' }}{{ dateFormat.format(consent.expiresAt) }}</p>
      <p v-if="!consent.deploymentEligible">此档案的智能回应暂未开通。</p>
      <form v-if="consent.status !== 'ACTIVE' && consent.noticeVersion === noticeVersion" @submit.prevent="submit('PUT')">
        <label><input v-model="confirmed" type="checkbox" :disabled="pending"> 我已阅读说明，同意为此档案开启芽芽智能共读授权。</label>
        <button type="submit" :disabled="!confirmed || pending">确认授权</button>
      </form>
      <button v-else-if="consent.status === 'ACTIVE'" type="button" :disabled="pending" @click="submit('DELETE')">撤回授权</button>
      <p v-else role="alert">授权说明已更新，请刷新页面后再授权。</p>
    </template>
    <button v-if="!pending" class="consent-refresh" type="button" @click="submit()">刷新状态</button>
  </section>
</template>

<style scoped>
.yaya-consent { display: grid; gap: .7rem; padding: 1rem; border: 1px solid #d8dfd4; border-radius: 1rem; background: #fffdf8; color: #263b31; }
.yaya-consent h2, .yaya-consent p { margin: 0; }
.yaya-consent h2 { font-size: 1.1rem; }
.yaya-consent a { color: #275d44; text-decoration: underline; }
.yaya-consent form { display: grid; gap: .7rem; }
.yaya-consent label { display: flex; align-items: baseline; gap: .5rem; }
.yaya-consent input { accent-color: #355f49; }
.yaya-consent button { justify-self: start; padding: .55rem .85rem; border: 1px solid currentColor; border-radius: .55rem; background: transparent; color: #275d44; cursor: pointer; }
.yaya-consent button:disabled { opacity: .5; cursor: default; }
.yaya-consent .consent-refresh { border-color: transparent; text-decoration: underline; }
</style>
