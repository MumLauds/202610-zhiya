<script setup>
import { computed, onUnmounted, ref, watch } from 'vue'
import { apiRequest } from '../api/client'
import AccountIcon from './AccountIcon.vue'
import YayaConsentPanel from './YayaConsentPanel.vue'

const props = defineProps({
  profileId: { type: Number, required: true },
  request: { type: Function, default: apiRequest },
  guided: Boolean,
})
const emit = defineEmits(['manage-memory'])
const settings = ref(null)
const failed = ref(false)
let reading

const labels = {
  NOT_GRANTED: '尚未授权', ACTIVE: '记忆已开启', PAUSED: '记忆已暂停',
  EXPIRED: '授权已过期', AGENT_CONSENT_REQUIRED: '等待授权',
}
const status = computed(() => {
  if (failed.value) return '暂时无法读取状态'
  if (!settings.value) return '正在读取状态…'
  if (!settings.value.enabled) return '暂未开放'
  if (settings.value.deploymentEligible !== true) return '当前档案不在试运行范围'
  return labels[settings.value.status] || '暂时无法确认状态'
})
const description = computed(() => {
  const info = settings.value
  if (!info) return ''
  if (!info.enabled) return '长期记忆需要单独授权。正常绘本阅读和智能共读不受影响。'
  if (info.deploymentEligible !== true) return info.hasConsent
    ? '已有记忆暂不用于共读，仍可查看、修改或撤销授权。'
    : '当前档案暂不能开启长期记忆，正常共读不受影响。'
  if (!info.agentConsentReady) return '请先确认智能共读授权，再前往记忆小屋单独确认长期记忆授权。'
  if (info.status === 'AGENT_CONSENT_REQUIRED') return '请前往记忆小屋重新确认长期记忆授权。'
  if (!info.hasConsent) return '可前往记忆小屋单独确认长期记忆授权。'
  return '查看来源、管理记忆或撤销此档案的授权。'
})

async function refresh() {
  reading?.abort()
  const controller = new AbortController()
  reading = controller
  settings.value = null
  failed.value = false
  try {
    const { data } = await props.request(`/child-profiles/${props.profileId}/memory-settings`, {
      cache: 'no-store', signal: controller.signal,
    })
    if (!controller.signal.aborted) settings.value = data
  } catch {
    if (!controller.signal.aborted) failed.value = true
  }
}

watch(() => props.profileId, refresh, { immediate: true })
onUnmounted(() => reading?.abort())
</script>

<template>
  <div class="yaya-profile-permissions">
    <YayaConsentPanel :key="profileId" :profile-id="profileId" :request="request" compact :guided="guided" @changed="refresh" />
    <section class="profile-memory-status" aria-label="芽芽长期记忆">
      <h3><AccountIcon name="sprout" /> 芽芽长期记忆</h3>
      <p :role="failed ? 'alert' : 'status'"><strong>{{ status }}</strong></p>
      <p v-if="description" class="memory-summary">{{ description }}</p>
      <button v-if="failed" type="button" class="text-button" @click="refresh">重新读取</button>
      <button v-else-if="settings" type="button" class="text-button" @click="emit('manage-memory')">
        管理记忆 <AccountIcon name="chevron" />
      </button>
    </section>
  </div>
</template>

<style scoped>
.yaya-profile-permissions { display: grid; gap: .65rem; min-inline-size: 0; }
.profile-memory-status { min-inline-size: 0; border: 1px solid #dedbc9; border-radius: 1rem; padding: .75rem .85rem; background: #f7f4e7; color: #304637; }
.profile-memory-status h3 { display: flex; flex-wrap: wrap; align-items: center; gap: .4rem; margin: 0 0 .35rem; font-size: .95rem; }
.profile-memory-status p { margin: .3rem 0; overflow-wrap: anywhere; }
.memory-summary { font-size: .85rem; }
.profile-memory-status :is(h3, button) svg { inline-size: 1rem; }
.profile-memory-status button { padding-inline: 0; margin-top: .25rem; }
</style>
