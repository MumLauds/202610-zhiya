<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { apiRequest } from '../api/client'
import { manageDeviceConsent } from '../api/deviceConsents'

const props = defineProps({
  profileId: { type: Number, required: true },
  request: { type: Function, default: apiRequest },
})
const items = [
  { id: 'ask', name: 'AI 绘本问答', description: '当前绘本的指定问题' },
  { id: 'asr', name: '语音识别', description: '短时录音转换为文字' },
  { id: 'tts', name: '语音播报', description: '受控阅读内容转换为语音' },
]
const labels = { NOT_GRANTED: '未授权', REVIEW_REQUIRED: '记录待核对', EXPIRED: '已过期' }
const states = ref(null), pending = ref(false), error = ref(''), confirm = ref(null)
let alive = false, generation = 0, controller
function invalidate() {
  generation += 1
  controller?.abort()
  controller = null
  states.value = null
  pending.value = false
  confirm.value = null
  error.value = ''
}
async function load(operation = null) {
  if (!alive || pending.value || document.hidden) return
  const current = generation
  const c = new AbortController()
  controller = c
  pending.value = true
  error.value = ''
  confirm.value = null
  try {
    const result = await manageDeviceConsent(props.request, props.profileId, c.signal, operation)
    if (alive && current === generation && !c.signal.aborted) states.value = result
  } catch {
    if (alive && current === generation && !c.signal.aborted) {
      states.value = null
      error.value = operation === null
        ? '暂时无法确认设备授权状态，请刷新。'
        : '撤回结果尚未确认，请先刷新状态，不要重复提交。'
    }
  } finally {
    if (alive && current === generation) {
      pending.value = false
      controller = null
    }
  }
}
function revoke(operation) {
  if (confirm.value === operation && states.value && states.value[operation] !== 'NOT_GRANTED')
    void load(operation)
}
function visibility() {
  if (document.hidden) invalidate()
  else void load()
}
watch(() => props.profileId, () => { invalidate(); void load() })
onMounted(() => {
  alive = true
  document.addEventListener('visibilitychange', visibility)
  void load()
})
onBeforeUnmount(() => {
  alive = false
  invalidate()
  document.removeEventListener('visibilitychange', visibility)
})
</script>

<template>
  <section class="device-consents" aria-label="知芽设备功能授权">
    <h3>知芽设备功能授权</h3>
    <p>AI 与语音功能尚未开放。这里仅供核对和撤回独立的设备许可，不会开启在线服务。基础图文阅读不受影响。</p>
    <p v-if="pending" role="status">正在核对授权状态…</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <div v-for="item in items" :key="item.id" class="device-consent-row">
      <div><strong>{{ item.name }}</strong><p>{{ item.description }}</p></div>
      <div class="device-consent-status">
        <span>{{ states ? labels[states[item.id]] : '待确认' }} · 未开放</span>
        <template v-if="states && states[item.id] !== 'NOT_GRANTED'">
          <button v-if="confirm !== item.id" type="button" :disabled="pending" @click="confirm = item.id">撤回{{ item.name }}许可</button>
          <template v-else>
            <button type="button" :disabled="pending" @click="revoke(item.id)">确认撤回</button>
            <button type="button" :disabled="pending" @click="confirm = null">取消</button>
          </template>
        </template>
      </div>
    </div>
    <button type="button" :disabled="pending" @click="load()">刷新设备授权状态</button>
  </section>
</template>

<style scoped>
.device-consents { display:grid; gap:.7rem; padding:1rem; border:1px solid #d8dfd4; border-radius:16px; background:var(--family-paper); color:#263b31; min-width:0; }
.device-consents h3,.device-consents p { margin:0; }
.device-consents p { font-size:.85rem; line-height:1.5; }
.device-consent-row { display:flex; justify-content:space-between; flex-wrap:wrap; gap:.65rem; border-top:1px solid #d8dfd4; padding-top:.7rem; }
.device-consent-status { display:flex; flex-wrap:wrap; gap:.4rem; align-items:center; font-size:.85rem; }
.device-consents button { justify-self:start; min-height:42px; padding:.5rem .9rem; border:1px solid #acc1b1; border-radius:999px; color:#275d44; background:var(--family-paper); }
.device-consents button:disabled { opacity:.5; }
</style>
