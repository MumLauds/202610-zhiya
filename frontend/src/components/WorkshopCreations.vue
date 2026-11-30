<script setup>
import { ref, watch } from 'vue'
import { getReviewDraft, listCreations } from '../api/storyWorkshop'
import { describeApiError } from '../api/client'
import AccountIcon from './AccountIcon.vue'

const props = defineProps({ accountId: Number, currentDraftId: Number, approvedVersionId: Number, reviewDisabled: Boolean })
const emit = defineEmits(['open-draft'])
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
    <h2 id="workshop-creations-title">我的创作</h2>
    <div class="creation-filters" aria-label="按创作状态筛选">
      <button v-for="filter in filters" :key="filter.value" type="button" :aria-pressed="status === filter.value"
        @click="chooseStatus(filter.value)">{{ filter.label }}</button>
    </div>
    <p v-if="loading" role="status">正在读取你的创作…</p>
    <div v-else-if="error" role="alert"><p>{{ error }}</p><button type="button" class="secondary" @click="retry++">重试</button></div>
    <p v-else-if="!items.length" class="creations-empty"><AccountIcon name="book" />暂无{{ status ? filters.find(filter => filter.value === status)?.label : '' }}的绘本。</p>
    <ul v-else class="creation-list">
      <li v-for="item in items" :key="item.storyVersionId">
        <AccountIcon name="book" />
        <div><strong>{{ item.title }}</strong><small>第 {{ item.versionNumber }} 版 · {{ item.ageMin }}–{{ item.ageMax }} 岁</small></div>
        <button v-if="item.status === 'PENDING_REVIEW'" type="button" class="secondary" :disabled="reviewDisabled || !!openingId"
          @click="openDraft(item.storyVersionId)">{{ openingId === item.storyVersionId ? '正在打开…' : '继续审核' }}</button>
        <small v-else>{{ filters.find(filter => filter.value === item.status)?.label }}</small>
      </li>
    </ul>
    <p v-if="reviewError" role="alert">{{ reviewError }}</p>
    <div v-if="page > 1 || hasMore" class="creations-pages">
      <button class="secondary" type="button" :disabled="loading || page === 1" @click="page--">上一页</button>
      <button class="secondary" type="button" :disabled="loading || !hasMore" @click="page++">下一页</button>
    </div>
  </section>
</template>

<style scoped>
.creations { padding: clamp(18px, 3vw, 38px); min-width: 0; min-height: 280px; color: var(--ink); }
.creation-filters, .creations-pages { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.creations h2 { margin: 0; font-family: var(--font-story); font-size: 26px; }
.creation-filters { margin-block: 20px; }
.creation-filters button { border: 1px solid var(--line); border-radius: 999px; padding: 7px 14px; color: var(--ink); background: #fffaf1; }
.creation-filters button[aria-pressed='true'] { color: #fff; background: var(--leaf); border-color: var(--leaf); }
.creations-empty { display: flex; justify-content: center; align-items: center; gap: 8px; padding-block: 30px; color: var(--muted); }
.creation-list { margin: 0; padding: 0; list-style: none; }
.creation-list li { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 10px; padding: 14px 0; border-block-start: 1px solid var(--line); }
.creation-list strong { overflow-wrap: anywhere; }
.creation-list small { display: block; color: var(--muted); }
.creation-list svg { color: var(--brown-soft); }
.creations-pages { margin-top: 16px; }
</style>
