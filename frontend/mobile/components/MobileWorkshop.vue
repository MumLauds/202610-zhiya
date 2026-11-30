<script setup>
import { nextTick, ref, watch } from 'vue'
import WorkshopPage from '../../src/pages/WorkshopPage.vue'
import { zhiya, zhiyaActions } from '../../src/stores/useZhiya'

const props = defineProps({ request: { type: Function, required: true }, activeProfile: Object, sourceSessionId: Number })
const emit = defineEmits(['start-story', 'continue-story', 'navigate'])
const status = ref('checking')
const retry = ref(0)
const section = ref(null)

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
  if (current === 'ready') void zhiyaActions.syncWorkshopSource(sourceId)
})

watch(() => zhiya.workshop.draft?.storyVersionId, async () => {
  if (zhiya.workshop.generationStatus !== 'review') return
  await nextTick()
  section.value?.scrollIntoView?.({ block: 'start' })
})

function openShelf() {
  window.location.assign('/?entry=mobile#account/shelf')
}
</script>

<template>
  <div ref="section">
    <WorkshopPage v-if="status === 'ready'" embedded :workshop="zhiya.workshop" :auth="zhiya.auth"
      :active-profile="activeProfile" :source-session-id="sourceSessionId" :generate-action="zhiyaActions.generateWorkshopDraft"
      :retry-generation-action="zhiyaActions.retryWorkshopGeneration" :reset-action="zhiyaActions.resetWorkshopDraft"
      :approve-action="zhiyaActions.approveWorkshopDraft" :restore-draft-action="zhiyaActions.restoreWorkshopDraft"
      :open-shelf-action="openShelf"
      :continue-reading-action="() => zhiyaActions.switchWorkshopContinuation(id => emit('continue-story', id))"
      @start-story="version => emit('start-story', version.storyVersionId)" @navigate="tab => emit('navigate', tab)" />
    <p v-else-if="status === 'checking'" role="status">正在打开创作工坊…</p>
    <section v-else-if="status === 'sign-in'" class="info-panel">
      <h1>创作工坊</h1>
      <p>请使用家长账号登录后创作绘本。</p>
      <a class="button button-primary" href="/?entry=mobile&amp;mobileRoute=%23original#auth">登录家长账号</a>
    </section>
    <section v-else class="info-panel">
      <p role="alert">暂时无法打开创作工坊。</p>
      <button class="button button-primary" type="button" @click="retry++">重试</button>
    </section>
  </div>
</template>
