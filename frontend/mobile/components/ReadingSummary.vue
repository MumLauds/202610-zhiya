<script setup>
import { onBeforeUnmount, ref } from 'vue'
import ReadingReportContent from '../../src/components/ReadingReportContent.vue'
import GuideEntry from '../../src/components/onboarding/GuideEntry.vue'
const props = defineProps({
  book: { type: Object, required: true },
  session: { type: Object, required: true },
  report: { type: Object, default: null },
  sessionApi: { type: Object, default: null },
  showGuide: Boolean,
})
const emit = defineEmits(['exit', 'update:report'])
const refreshing = ref(false)
const refreshError = ref('')
const controller = new AbortController()
onBeforeUnmount(() => controller.abort())

async function refreshReport() {
  if (refreshing.value || !props.sessionApi || (props.report && props.report.status !== 'PENDING')) return
  refreshing.value = true
  refreshError.value = ''
  try {
    const id = props.session.readingSessionId
    const { data } = await props.sessionApi.get(id, { signal: controller.signal })
    if (controller.signal.aborted) return
    if (data?.session?.readingSessionId !== id) throw new Error('未能读回当前会话的小结，请重试。')
    emit('update:report', data.report ?? null)
  } catch (error) {
    if (!controller.signal.aborted) refreshError.value = error.message || '刷新小结失败，请重试。'
  } finally {
    refreshing.value = false
  }
}
</script>

<template>
  <section class="summary-panel">
    <header class="summary-title">
      <GuideEntry v-if="showGuide" compact />
      <p class="eyebrow">本次阅读已结束</p>
      <h1>阅读小结</h1>
      <p>芽芽为你整理了这次共读的美好时光</p>
    </header>
    <ReadingReportContent :book="book" :session="session" :report="report" />
    <p v-if="refreshError" class="inline-error" role="alert">{{ refreshError }}</p>
    <div class="summary-actions">
      <button v-if="sessionApi && (!report || report.status === 'PENDING')" type="button" class="button button-ghost" :disabled="refreshing" @click="refreshReport">
        {{ refreshing ? '正在刷新…' : '刷新小结' }}
      </button>
      <button class="button button-primary" type="button" @click="$emit('exit')">返回绘本馆</button>
    </div>
  </section>
</template>
