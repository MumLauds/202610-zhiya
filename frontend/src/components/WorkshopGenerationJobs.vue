<script setup>
import { ref, watch } from 'vue'
import { describeApiError } from '../api/client'
import {
  generationProgress, getGenerationJob, illustrationFailureLabel, illustrationPageLabel, listGenerationJobs, retryGenerationPage,
} from '../api/storyWorkshop'

const props = defineProps({ accountId: Number })
const emit = defineEmits(['open-draft'])
const page = ref(1)
const retry = ref(0)
const jobs = ref([])
const hasMore = ref(false)
const error = ref('')
const opening = ref(null)
let activeRequest

watch(() => props.accountId, () => { page.value = 1 })
watch([() => props.accountId, page, retry], async ([owner, number], _, onCleanup) => {
  let timer
  const controller = new AbortController()
  activeRequest = controller
  onCleanup(() => { clearTimeout(timer); controller.abort() })
  jobs.value = []
  hasMore.value = false
  error.value = ''
  opening.value = null
  if (!owner) return
  async function load() {
    try {
      const data = await listGenerationJobs(number, controller.signal)
      if (controller.signal.aborted) return
      jobs.value = data.items
      hasMore.value = data.hasMore
      if (jobs.value.some(job => job.status === 'RUNNING' || job.phase === 'IMAGE')) timer = setTimeout(load, 2000)
    } catch (cause) {
      if (!controller.signal.aborted) error.value = describeApiError(cause)
    }
  }
  await load()
}, { immediate: true })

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
  <section v-if="jobs.length || error || page > 1" class="generation-jobs" aria-labelledby="creation-jobs-title">
    <h2 id="creation-jobs-title">生成任务</h2>
    <p v-if="error" role="alert">{{ error }} <button type="button" class="secondary" @click="retry++">重新查询</button></p>
    <ul>
      <li v-for="job in jobs" :key="job.jobId"><span>任务 #{{ job.jobId }} · {{ generationProgress(job) }}<template v-if="job.errorCode"> · {{ job.errorCode }}</template></span>
        <button v-if="job.reviewable" type="button" class="secondary" :disabled="Boolean(opening) || job.phase === 'IMAGE'"
          @click="open(job.jobId)">查看草稿</button>
        <ul v-if="job.pages?.some(item => !['TEMPLATE', 'NONE'].includes(item.status))" class="generation-pages">
          <li v-for="item in job.pages" :key="item.pageNumber">
            <span>第 {{ item.pageNumber }} 页 · {{ illustrationPageLabel[item.status] }}<template v-if="item.reason"> · {{ illustrationFailureLabel[item.reason] || item.reason }}</template></span>
            <button v-if="item.retryable" type="button" class="secondary" :disabled="Boolean(opening)"
              @click="retryPage(job.jobId, item.pageNumber)">重画第 {{ item.pageNumber }} 页</button>
          </li>
        </ul>
      </li>
    </ul>
    <div v-if="page > 1 || hasMore">
      <button type="button" class="secondary" :disabled="page === 1" @click="page--">上一页</button>
      第 {{ page }} 页
      <button type="button" class="secondary" :disabled="!hasMore" @click="page++">下一页</button>
    </div>
  </section>
</template>

<style scoped>
.generation-jobs { margin: 1rem 0; padding: 1rem; border: 1px solid var(--line, #dedac9); border-radius: 16px; background: var(--paper, #fffdf8); }
.generation-jobs h2 { margin: 0; font-size: 1.1rem; color: var(--ink, #24372d); }
.generation-jobs ul { list-style: none; padding: 0; margin: .4rem 0 0; }
.generation-jobs li { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; justify-content: space-between; padding: .35rem 0; }
.generation-jobs li + li { border-top: 1px solid var(--line, #dedac9); }
.generation-jobs button { min-height: 44px; padding: .35rem .85rem; border: 1px solid var(--line, #dedac9); border-radius: 9px; background: var(--paper, #fffdf8); color: var(--leaf, #466b51); }
.generation-jobs .generation-pages { flex-basis: 100%; padding-left: .8rem; color: var(--ink, #24372d); }
</style>
