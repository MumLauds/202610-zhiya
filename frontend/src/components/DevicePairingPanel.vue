<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { readPairing, issuePairing, revokePairing } from '../api/devicePairing'
import { parsePublicPairing, pairingIsLive } from '../data/devicePairing'
import { describeApiError } from '../api/client'

const props = defineProps({
  sessionId: { type: Number, required: true },
  canSync: { type: Boolean, default: false },
  refresh: { type: Function, required: true },
})
const pairing = ref(null)
const raw = ref('')
const parsed = ref(null)
const confirmed = ref(false)
const busy = ref(false)
const loaded = ref(false)
const uncertain = ref(false)
const message = ref('')
const code = ref(null)
const codePairingId = ref(null)
const expiry = ref('')
const live = computed(() => pairingIsLive(pairing.value))
let timer, codeTimer, controller, active = false, generation = 0
const valid = g => active && generation === g

function clearCode() {
  clearTimeout(codeTimer)
  code.value = null
  codePairingId.value = null
  expiry.value = ''
}
function clearInput() {
  raw.value = ''
  parsed.value = null
  confirmed.value = false
}
function stop() {
  generation += 1
  clearTimeout(timer)
  controller?.abort()
  controller = null
  busy.value = false
  clearCode()
}
function schedule() {
  clearTimeout(timer)
  if (active && !document.hidden && !uncertain.value && live.value)
    timer = setTimeout(() => void query(true), 3000)
}
async function run(action) {
  if (!active || document.hidden || busy.value) return
  const g = generation
  const c = new AbortController()
  controller = c
  busy.value = true
  message.value = ''
  try { await action(g, c.signal) }
  catch (error) {
    if (valid(g) && !c.signal.aborted) {
      uncertain.value = true
      clearCode()
      message.value = error?.code === 'REAUTH_REQUIRED'
        ? '请重新完成家长登录认证后，再查询或撤销设备。'
        : describeApiError(error)
    }
  } finally {
    if (valid(g)) {
      busy.value = false
      controller = null
      schedule()
    }
  }
}
async function query(passive = false) {
  await run(async (g, signal) => {
    const next = await readPairing(props.sessionId, signal)
    if (!valid(g)) return
    pairing.value = next
    loaded.value = true
    uncertain.value = false
    if (next?.status !== 'PENDING' || next.pairingId !== codePairingId.value) clearCode()
    // Sync only an explicitly active pairing; never call a write-recovery method.
    if (passive && next?.status === 'ACTIVE' && props.canSync)
      await props.refresh(signal)
  })
}
async function inspect() {
  parsed.value = null
  confirmed.value = false
  const g = generation, value = raw.value
  try {
    const result = await parsePublicPairing(value)
    if (valid(g) && raw.value === value) parsed.value = result
  } catch (error) { if (valid(g)) message.value = error.message }
}
watch(raw, () => { parsed.value = null; confirmed.value = false })
async function issue() {
  if (!loaded.value || uncertain.value || live.value || !confirmed.value || !parsed.value) return
  const candidate = parsed.value
  await run(async (g, signal) => {
    // Fresh, cryptographically random key only for a new explicit user operation.
    if (!globalThis.crypto?.randomUUID) throw new Error('浏览器不支持安全配对')
    const result = await issuePairing({ readingSessionId: props.sessionId,
      deviceId: candidate.deviceId, deviceCommitment: candidate.deviceCommitment,
      clientRequestId: crypto.randomUUID() }, signal)
    if (!valid(g)) return
    pairing.value = { pairingId: result.pairingId, status: 'PENDING', expiresAt: result.expiresAt }
    codePairingId.value = result.pairingId
    code.value = result.pairingCode
    expiry.value = result.expiresAt
    clearInput()
    codeTimer = setTimeout(clearCode, Math.max(0, Math.min(120000, Date.parse(expiry.value) - Date.now())))
  })
}
async function revoke() {
  if (!live.value || uncertain.value) return
  const id = pairing.value.pairingId
  await run(async (g, signal) => {
    clearCode()
    await revokePairing(id, signal)
    if (!valid(g)) return
    const next = await readPairing(props.sessionId, signal)
    if (!valid(g)) return
    pairing.value = next
    message.value = next?.pairingId !== id && pairingIsLive(next)
      ? '发现另一代次，请核对后再决定是否撤销。' : '原配对已撤销。'
  })
}
function visibility() {
  if (document.hidden) { stop(); uncertain.value = true; clearInput() }
  else void query()
}
watch(() => props.sessionId, () => {
  stop(); pairing.value = null; loaded.value = false; uncertain.value = false; clearInput()
  if (active) void query()
})
onMounted(() => {
  active = true
  document.addEventListener('visibilitychange', visibility)
  void query()
})
onBeforeUnmount(() => {
  active = false; stop(); clearInput()
  document.removeEventListener('visibilitychange', visibility)
})
</script>

<template>
  <section class="device-pairing-panel" aria-label="知芽设备配对">
    <h3>知芽设备</h3>
    <p v-if="pairing" role="status">配对状态：{{ ({PENDING:'等待领取',ACTIVE:'已连接',EXPIRED:'已过期',REVOKED:'已撤销'})[pairing.status] || '待确认' }}</p>
    <p v-if="message" role="alert">{{ message }}</p>
    <p v-if="uncertain">状态未确认，请先查询原配对；不要重复签发或自动撤销另一代次。</p>
    <button type="button" :disabled="busy" @click="query(false)">查询配对状态</button>
    <template v-if="loaded && !live && !uncertain">
      <label>粘贴设备公开配对串
        <input v-model="raw" maxlength="128" autocomplete="off" autocapitalize="off" spellcheck="false" :disabled="busy" />
      </label>
      <button type="button" :disabled="busy || !raw" @click="inspect">核对短纹</button>
      <template v-if="parsed">
        <p>请核对设备屏幕：<strong>{{ parsed.fingerprint }}</strong></p>
        <label><input v-model="confirmed" type="checkbox" /> 确认是面前的设备</label>
        <button type="button" :disabled="busy || !confirmed" @click="issue">签发一次性领取码</button>
      </template>
    </template>
    <div v-if="code" role="status">
      <p>请在设备上输入领取码（不要复制、截图或转发）：</p>
      <strong class="device-claim-code" @copy.prevent @cut.prevent>{{ code }}</strong>
      <p>仅显示本次签发结果，过期或领取后自动清除。</p>
    </div>
    <button v-if="live" type="button" :disabled="busy || uncertain" @click="revoke">撤销此设备</button>
    <p v-if="live">设备退出阅读不会自动结束本次会话；撤销后需重新配对。</p>
  </section>
</template>

<style scoped>
.device-pairing-panel { display:grid; gap:8px; padding:12px; border:1px solid #c9d8ce; border-radius:10px; max-width:100%; }
.device-pairing-panel h3,.device-pairing-panel p { margin:0; }
.device-pairing-panel label { display:flex; gap:8px; flex-wrap:wrap; align-items:center; }
.device-pairing-panel input:not([type=checkbox]) { width:100%; min-width:0; }
.device-pairing-panel button { min-height:36px; }
.device-claim-code { display:block; font-size:1.5rem; letter-spacing:.12em; user-select:none; }
</style>
