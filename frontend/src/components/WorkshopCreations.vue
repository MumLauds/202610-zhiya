<script setup>
import { ref, watch } from 'vue'
import { getReviewDraft, listCreations } from '../api/storyWorkshop'
import { describeApiError } from '../api/client'
import AccountIcon from './AccountIcon.vue'

const props = defineProps({
  accountId: Number, currentDraftId: Number, approvedVersionId: Number,
  reviewDisabled: Boolean, creationDisabled: Boolean,
})
const emit = defineEmits(['open-draft', 'start-creation'])
const filters = [
  { value: '', label: '全部' },
  { value: 'DRAFT', label: '创作中' },
  { value: 'PENDING_REVIEW', label: '待审核' },
  { value: 'APPROVED_PRIVATE', label: '已完成' },
]
const status = ref('')
const page = ref(1)
const retry = ref(0)
const items = ref([])
const hasMore = ref(false)
const loading = ref(false)
const error = ref('')
const openingId = ref(null)
const reviewError = ref('')
let listController

watch([status, page, retry, () => props.accountId, () => props.currentDraftId, () => props.approvedVersionId], async (_, __, onCleanup) => {
  const controller = new AbortController()
  listController = controller
  openingId.value = null
  reviewError.value = ''
  onCleanup(() => controller.abort())
  items.value = []
  hasMore.value = false
  error.value = ''
  loading.value = true
  try {
    const result = await listCreations({ status: status.value, page: page.value, signal: controller.signal })
    if (controller.signal.aborted) return
    items.value = result.items
    hasMore.value = result.hasMore
  } catch (failure) {
    if (!controller.signal.aborted) error.value = describeApiError(failure)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })

async function openDraft(id) {
  if (openingId.value || props.reviewDisabled) return
  const { signal } = listController
  openingId.value = id
  reviewError.value = ''
  try {
    const draft = await getReviewDraft(id, signal)
    if (!signal.aborted && !props.reviewDisabled) emit('open-draft', draft)
  } catch (failure) {
    if (!signal.aborted) reviewError.value = describeApiError(failure)
  } finally {
    if (!signal.aborted) openingId.value = null
  }
}

function chooseStatus(value) {
  status.value = value
  page.value = 1
}
</script>

<template>
  <section class="creations" aria-labelledby="workshop-creations-title">
    <div class="creations-heading">
      <h2 id="workshop-creations-title">我的创作</h2>
      <div class="creation-filters" aria-label="按创作状态筛选">
        <button v-for="filter in filters" :key="filter.value" type="button" :aria-pressed="status === filter.value"
          @click="chooseStatus(filter.value)">{{ filter.label }}</button>
      </div>
    </div>
    <p v-if="loading" role="status">正在读取你的创作…</p>
    <div v-else-if="error" role="alert"><p>{{ error }}</p><button type="button" class="secondary" @click="retry++">重试</button></div>
    <p v-else-if="!items.length" class="creations-empty"><AccountIcon name="book" />暂无{{ status ? filters.find(filter => filter.value === status)?.label : '' }}的绘本。</p>
    <ul v-if="!loading && !error" class="creation-list">
      <li v-for="item in items" :key="item.storyVersionId" class="creation-card">
        <span class="creation-art" aria-hidden="true"><AccountIcon name="book" /></span>
        <strong>{{ item.title }}</strong>
        <small>第 {{ item.versionNumber }} 版 · {{ item.ageMin }}–{{ item.ageMax }} 岁</small>
        <button v-if="item.status === 'PENDING_REVIEW'" type="button" class="secondary" :disabled="reviewDisabled || !!openingId"
          @click="openDraft(item.storyVersionId)">{{ openingId === item.storyVersionId ? '正在打开…' : '继续审核' }}</button>
        <small v-else>{{ filters.find(filter => filter.value === item.status)?.label }}</small>
      </li>
      <li><button type="button" class="creation-new" :disabled="creationDisabled" @click="emit('start-creation')">
        <AccountIcon name="plus" />新建创作
      </button></li>
    </ul>
    <p v-if="reviewError" role="alert">{{ reviewError }}</p>
    <div v-if="page > 1 || hasMore" class="creations-pages">
      <button class="secondary" type="button" :disabled="loading || page === 1" @click="page--">上一页</button>
      <button class="secondary" type="button" :disabled="loading || !hasMore" @click="page++">下一页</button>
    </div>
  </section>
</template>

<style scoped>
.creations { margin-block: clamp(22px, 3vw, 38px) 0; min-width: 0; color: var(--ink); }
.creations-heading, .creation-filters, .creations-pages { display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: center; }
.creations h2 { margin: 0; font-family: var(--font-story); font-size: 26px; }
.creation-filters { gap: 4px; }
.creation-filters button { border: 1px solid transparent; border-radius: 999px; padding: 7px 12px; color: var(--ink); background: transparent; }
.creation-filters button[aria-pressed='true'] { color: var(--leaf-deep); background: #e3edde; }
.creations-empty { display: flex; align-items: center; gap: 8px; color: var(--muted); }
.creation-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 190px), 1fr)); gap: 12px; margin: 15px 0 0; padding: 0; list-style: none; }
.creation-card { display: grid; align-content: start; gap: 5px; padding: 12px; border: 1px solid var(--line); border-radius: 16px; background: #fffdf7; }
.creation-card button { justify-self: start; margin-top: 3px; }
.creation-art { min-height: 58px; display: grid; place-items: center; border-radius: 9px; background: #edf2e6; color: var(--leaf); }
.creation-list strong { overflow-wrap: anywhere; }
.creation-list small { color: var(--muted); }
.creation-new { width: 100%; min-height: 108px; height: 100%; display: grid; align-content: center; justify-items: center; gap: 5px; border: 1px dashed #a9bda6; border-radius: 16px; background: #f3f5ec; color: var(--leaf-deep); font-weight: 700; }
.creations-pages { margin-top: 16px; }
</style>
