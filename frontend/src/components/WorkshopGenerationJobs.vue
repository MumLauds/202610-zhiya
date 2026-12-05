<script setup>
import YayaLoading from './YayaLoading.vue'
import { ref, watch } from 'vue'
import AccountIcon from './AccountIcon.vue'
import { historyTime } from '../data/readingHistory'
import { describeApiError } from '../api/client'
import {
  generationProgress, getGenerationJob, illustrationFailureLabel, illustrationPageLabel, listGenerationJobs, retryGenerationPage,
} from '../api/storyWorkshop'

const props = defineProps({ accountId: Number })
const emit = defineEmits(['open-draft'])
const page = ref(1)
const expanded = ref(false)
const latest = ref(null)
const total = ref(null)
const retry = ref(0)
const jobs = ref([])
const hasMore = ref(false)
const loading = ref(false)
const error = ref('')
const opening = ref(null)
let activeRequest

watch(() => props.accountId, () => {
  page.value = 1
  expanded.value = false
  latest.value = null
  total.value = null
})
watch([() => props.accountId, page, retry], async ([owner, number], _, onCleanup) => {
  let timer
  const controller = new AbortController()
  activeRequest = controller
  onCleanup(() => { clearTimeout(timer); controller.abort() })
  jobs.value = []
  hasMore.value = false
  error.value = ''
  opening.value = null
  loading.value = false
  if (!owner) return
  async function load() {
    loading.value = true
    try {
      const data = await listGenerationJobs(number, controller.signal)
      if (controller.signal.aborted) return
      jobs.value = data.items
      hasMore.value = data.hasMore
      total.value = data.total ?? (number === 1 && !data.hasMore ? data.items.length : null)
      if (number === 1) latest.value = data.items[0]
      if (jobs.value.some(job => job.status === 'RUNNING' || job.phase === 'IMAGE')) timer = setTimeout(load, 2000)
    } catch (cause) {
      if (!controller.signal.aborted) error.value = describeApiError(cause)
    } finally {
      if (!controller.signal.aborted) loading.value = false
    }
  }
  await load()
}, { immediate: true })

function toggleHistory() {
  expanded.value = !expanded.value
  if (!expanded.value) page.value = 1
}

async function open(jobId) {
  const controller = activeRequest
  if (opening.value) return
  opening.value = jobId
  try {
    const job = await getGenerationJob(jobId, controller.signal)
    if (controller.signal.aborted) return
    if (job.result?.status === 'PENDING_REVIEW') emit('open-draft', job.result)
    else error.value = '这份草稿已完成审核，可在创作记录查看。'
  } catch (cause) {
    if (!controller.signal.aborted) error.value = describeApiError(cause)
  } finally {
    if (!controller.signal.aborted) opening.value = null
  }
}

async function retryPage(jobId, pageNumber) {
  const controller = activeRequest
  if (opening.value) return
  opening.value = jobId
  error.value = ''
  try {
    await retryGenerationPage(jobId, pageNumber, controller.signal)
    if (!controller.signal.aborted) retry.value++
  } catch (cause) {
    if (!controller.signal.aborted) error.value = describeApiError(cause)
  } finally {
    if (!controller.signal.aborted) opening.value = null
  }
}
</script>

<template>
  <section class="generation-jobs" aria-labelledby="creation-jobs-title">
    <h2 id="creation-jobs-title">
      <button type="button" class="history-toggle" :aria-expanded="expanded" aria-controls="workshop-history" @click="toggleHistory">
        <span class="history-title"><AccountIcon name="clock" />生成记录 <small v-if="total != null">共 {{ total }} 条</small></span>
        <span class="history-action">{{ expanded ? '收起记录' : '查看记录' }} <AccountIcon :name="expanded ? 'down' : 'chevron'" /></span>
        <small v-if="latest" class="latest-job">最新任务 #{{ latest.jobId }} · {{ generationProgress(latest) }}
          <template v-if="latest.startedAt"> · {{ latest.completedAt ? '结束于' : '提交于' }} {{ historyTime(new Date(latest.completedAt || latest.startedAt).toISOString()) }}</template>
        </small>
      </button>
    </h2>
    <p v-if="error" role="alert">{{ error }} <button type="button" class="secondary" @click="retry++">重新查询</button></p>
    <div v-if="expanded" id="workshop-history">
      <YayaLoading v-if="loading && !jobs.length" label="正在读取生成记录…" />
      <p v-if="total === 0">还没有生成记录。</p>
      <details v-for="job in jobs" :key="job.jobId" class="job-row">
        <summary>任务 #{{ job.jobId }} · {{ generationProgress(job) }}
          <small v-if="job.errorCode">{{ job.errorMessage || job.errorCode }}</small>
        </summary>
        <p v-if="job.startedAt">提交于 {{ historyTime(new Date(job.startedAt).toISOString()) }}</p>
        <p v-if="job.completedAt">结束于 {{ historyTime(new Date(job.completedAt).toISOString()) }}</p>
        <p v-if="job.errorCode">错误码 · {{ job.errorCode }}</p>
        <button v-if="job.reviewable" type="button" class="secondary" :disabled="Boolean(opening) || job.phase === 'IMAGE'"
          @click="open(job.jobId)">查看草稿</button>
        <details v-if="job.pages?.some(item => !['TEMPLATE', 'NONE'].includes(item.status))" class="page-detail">
          <summary>逐页插画 · {{ job.pages.length }} 页</summary>
          <ul>
            <li v-for="item in job.pages" :key="item.pageNumber">
              <span>第 {{ item.pageNumber }} 页 · {{ illustrationPageLabel[item.status] }}<template v-if="item.reason"> · {{ illustrationFailureLabel[item.reason] || item.reason }}</template></span>
              <button v-if="item.retryable" type="button" class="secondary" :disabled="Boolean(opening)"
                @click="retryPage(job.jobId, item.pageNumber)">重画第 {{ item.pageNumber }} 页</button>
            </li>
          </ul>
        </details>
      </details>
      <nav v-if="page > 1 || hasMore" aria-label="生成记录分页">
        <button type="button" class="secondary" :disabled="page === 1" @click="page--">上一页</button>
        第 {{ page }} 页
        <button type="button" class="secondary" :disabled="!hasMore" @click="page++">下一页</button>
      </nav>
    </div>
  </section>
</template>

<style scoped>
.generation-jobs { padding: 0 clamp(16px, 2vw, 24px); border: 1px solid var(--studio-border); border-radius: 18px; background: rgba(255, 253, 248, .88); box-shadow: 0 4px 14px rgba(73, 47, 25, .05); }
.history-toggle { display: grid; grid-template-columns: 1fr auto; width: 100%; padding: 16px 0; align-items: center; gap: 6px; border: 0; background: transparent; color: var(--studio-ink); text-align: left; }
.history-title, .history-action { display: inline-flex; align-items: center; gap: 8px; }
.history-title { font: 650 1.18rem var(--font-story); }
.history-action, .history-toggle small { font: 500 .82rem/1.5 var(--font-ui); color: var(--studio-muted); }
.history-action { padding: 5px 10px; border-radius: 999px; color: var(--studio-green-deep); background: var(--studio-green-soft); }
.latest-job { grid-column: 1 / -1; }
.job-row, .page-detail { padding: 4px 0; border-top: 1px solid var(--studio-border); }
summary { cursor: pointer; padding: 12px 0; font-weight: 650; }
.job-row small { color: #854a2a; }
.page-detail { margin-inline-start: 12px; }
.job-row p, .generation-jobs > p, #workshop-history > p { padding-block: 8px; }
.generation-jobs ul { padding: 0; margin: 0; list-style: none; }
.generation-jobs li, .generation-jobs nav { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; padding: 6px 0; }
.generation-jobs nav { justify-content: flex-end; }
</style>
