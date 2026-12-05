<script setup>
import YayaLoading from '../../src/components/YayaLoading.vue'
import { computed, nextTick, ref, watch } from 'vue'
import { mobileSignInUrl } from '../../src/data/mobileRoute'
import WorkshopPage from '../../src/pages/WorkshopPage.vue'
import { zhiya, zhiyaActions } from '../../src/stores/useZhiya'

const props = defineProps({ request: { type: Function, required: true }, activeProfile: Object,
  profiles: { type: Array, required: true }, sourceSessionId: Number })
const emit = defineEmits(['start-story', 'continue-story', 'navigate'])
const status = ref('checking')
const retry = ref(0)
const section = ref(null)
const signInUrl = computed(() => mobileSignInUrl(props.sourceSessionId ? `#workshop/continue/${props.sourceSessionId}` : '#original'))
const workshop = computed(() => {
  const { continuation } = zhiya.workshop
  if (!continuation) return zhiya.workshop
  const profile = props.profiles.find(item => item.childProfileId === continuation.session.childProfileId)
  return { ...zhiya.workshop, continuation: { ...continuation, profile } }
})

watch([() => props.request, retry], async ([request], _, onCleanup) => {
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  status.value = 'checking'
  try {
    const { data } = await request('/api/v1/auth/sessions/current', { cache: 'no-store', signal: controller.signal })
    if (controller.signal.aborted) return
    zhiyaActions.bindWorkshopGuardian(data)
    status.value = zhiya.auth.authenticated ? 'ready' : 'sign-in'
  } catch (error) {
    if (controller.signal.aborted) return
    if (error.status === 401 || error.status === 403) {
      zhiyaActions.bindWorkshopGuardian(null)
      status.value = 'sign-in'
    } else {
      status.value = 'unavailable'
    }
  }
}, { immediate: true })

watch([status, () => props.sourceSessionId], ([current, sourceId]) => {
  if (current !== 'ready') return
  if (sourceId && ['idle', 'failed'].includes(zhiya.workshop.generationStatus)) {
    void zhiyaActions.loadWorkshopContinuation(sourceId)
  } else {
    void zhiyaActions.syncWorkshopSource(sourceId)
  }
})

watch(() => zhiya.workshop.draft?.storyVersionId, async () => {
  if (zhiya.workshop.generationStatus !== 'review') return
  await nextTick()
  section.value?.scrollIntoView?.({ block: 'start' })
})

function openShelf() {
  window.location.assign('/?entry=mobile#account/shelf')
}

function resetDraft() {
  if (!zhiyaActions.resetWorkshopDraft()) return false
  if (props.sourceSessionId) void zhiyaActions.loadWorkshopContinuation(props.sourceSessionId)
  return true
}
</script>

<template>
  <div ref="section">
    <WorkshopPage v-if="status === 'ready'" embedded :workshop="workshop" :auth="zhiya.auth"
      :active-profile="activeProfile" :requires-profile-choice="profiles.length > 1" :source-session-id="sourceSessionId" :generate-action="zhiyaActions.generateWorkshopDraft"
      :retry-generation-action="zhiyaActions.retryWorkshopGeneration" :reset-action="resetDraft"
      :approve-action="zhiyaActions.approveWorkshopDraft" :restore-draft-action="zhiyaActions.restoreWorkshopDraft"
      :open-shelf-action="openShelf"
      :continue-reading-action="() => zhiyaActions.switchWorkshopContinuation(id => emit('continue-story', id))"
      @start-story="version => emit('start-story', version.storyVersionId)" @navigate="tab => emit('navigate', tab)">
      <template #reading-profile="context"><slot name="reading-profile" v-bind="context" /></template>
    </WorkshopPage>
    <YayaLoading v-else-if="status === 'checking'" label="正在打开创作工坊…" />
    <section v-else-if="status === 'sign-in'" class="info-panel">
      <h1>创作工坊</h1>
      <p>请使用家长账号登录后创作绘本。</p>
      <a class="button button-primary" :href="signInUrl">登录家长账号</a>
    </section>
    <section v-else class="info-panel">
      <p role="alert">暂时无法打开创作工坊。</p>
      <button class="button button-primary" type="button" @click="retry++">重试</button>
    </section>
  </div>
</template>
