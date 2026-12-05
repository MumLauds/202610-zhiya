<script setup>
import YayaLoading from './YayaLoading.vue'
import { ref, watch } from 'vue'
import { getReviewDraft, listCreations } from '../api/storyWorkshop'
import { describeApiError, mediaUrl } from '../api/client'
import AccountIcon from './AccountIcon.vue'

const props = defineProps({
  accountId: Number, currentDraftId: Number, approvedVersionId: Number,
  reviewDisabled: Boolean, creationDisabled: Boolean,
  emptyMessage: { type: String, default: '还没有创作绘本。' },
})
const emit = defineEmits(['open-draft', 'start-creation'])
const filters = [
  { value: '', label: '全部' },
  { value: 'PENDING_REVIEW', label: '待审核' },
  { value: 'APPROVED_PRIVATE', label: '已完成' },
]
const expanded = ref(false)
const status = ref('')
const page = ref(1)
const retry = ref(0)
const items = ref([])
const unavailableCovers = ref(new Set())
const creationStatusLabels = { DRAFT: '未送审', APPROVED_PRIVATE: '已完成' }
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
  unavailableCovers.value.clear()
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
  expanded.value = false
}
</script>

<template>
  <section class="creations" aria-labelledby="workshop-creations-title">
    <div class="creations-heading">
      <h2 id="workshop-creations-title">我的创作</h2>
      <button v-if="items.length > 3 || hasMore || page > 1 || expanded" class="creation-expand" type="button" :aria-expanded="expanded"
        @click="expanded = !expanded; page = 1">{{ expanded ? '收起' : '查看全部' }}</button>
    </div>
    <div class="creation-filters" aria-label="按创作状态筛选">
      <button v-for="filter in filters" :key="filter.value" type="button" :aria-pressed="status === filter.value"
        @click="chooseStatus(filter.value)">{{ filter.label }}</button>
    </div>
    <YayaLoading v-if="loading" label="正在读取你的创作…" />
    <div v-else-if="error" role="alert"><p>{{ error }}</p><button type="button" class="secondary" @click="retry++">重试</button></div>
    <p v-else-if="!items.length" class="creations-empty"><AccountIcon name="book" />
      {{ status ? `暂无${filters.find(filter => filter.value === status).label}的绘本。` : emptyMessage }}
    </p>
    <ul v-if="!loading && !error && items.length" class="creation-list">
      <li v-for="item in expanded ? items : items.slice(0, 3)" :key="item.storyVersionId" class="creation-card" :data-status="item.status">
        <div class="creation-art" aria-hidden="true">
          <img v-if="item.coverRef && !unavailableCovers.has(item.coverRef)" :src="mediaUrl(item.coverRef, 'thumbnail')" alt=""
            loading="lazy" @error="unavailableCovers.add(item.coverRef)">
          <AccountIcon v-else name="book" />
        </div>
        <div class="creation-caption">
          <strong :title="item.title">{{ item.title }}</strong>
          <button v-if="item.status === 'PENDING_REVIEW'" type="button" class="creation-status"
            :disabled="reviewDisabled || !!openingId" @click="openDraft(item.storyVersionId)">
            {{ openingId === item.storyVersionId ? '正在打开…' : '继续审核' }}
          </button>
          <small v-else class="creation-status">{{ creationStatusLabels[item.status] }}</small>
        </div>
      </li>
    </ul>
    <p v-if="reviewError" role="alert">{{ reviewError }}</p>
    <div v-if="expanded && (page > 1 || hasMore)" class="creations-pages">
      <button class="secondary" type="button" :disabled="loading || page === 1" @click="page--">上一页</button>
      <button class="secondary" type="button" :disabled="loading || !hasMore" @click="page++">下一页</button>
    </div>
    <div v-if="!loading && !error" class="creation-actions">
      <button type="button" class="creation-new" :disabled="creationDisabled" @click="emit('start-creation')">
        <AccountIcon name="plus" />新建创作
      </button>
    </div>
  </section>
</template>

<style scoped>
.creations { display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden; padding: clamp(18px, 2vw, 26px); border: 1px solid var(--studio-border); border-radius: 22px; background: rgba(255, 253, 248, .94); color: var(--studio-ink); box-shadow: var(--studio-shadow); }
.creations-heading, .creation-filters, .creations-pages { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.creations-heading { flex: none; justify-content: space-between; gap: 10px; padding-bottom: 15px; border-bottom: 1px solid var(--studio-border); }
.creations h2 { margin: 0; color: var(--brown); font: 650 22px/1.3 var(--font-story); }
.creation-expand { min-height: 30px; border: 1px solid transparent; border-radius: 999px; background: var(--studio-green-soft); color: var(--studio-green-deep); padding: 4px 10px; font-size: 13px; font-weight: 600; }
.creation-expand:hover { background: var(--studio-hover); }
.creation-filters { flex: none; margin-top: 12px; gap: 7px; }
.creation-filters button { min-height: 34px; padding: 5px 12px; border: 1px solid transparent; border-radius: 999px; color: var(--brown); background: #f5ead9; font-size: 12px; transition: background-color .16s ease, transform .16s ease; }
.creation-filters button:hover { background: #edddc8; transform: translateY(-1px); }
.creation-filters button[aria-pressed='true'] { color: #fff; background: var(--studio-green); }
.creations-empty { display: flex; flex: 1; align-items: center; justify-content: center; gap: 8px; padding-block: 18px; color: var(--studio-muted); font-size: 13px; text-align: center; }
.creation-list { display: grid; flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; margin: 0; padding: 0 4px 0 0; list-style: none; scrollbar-gutter: stable; }
.creation-card { display: grid; align-items: center; grid-template-columns: clamp(64px, 6vw, 86px) minmax(0, 1fr); gap: 12px; padding-block: 10px; border-bottom: 1px solid var(--studio-border); }
.creation-art { display: grid; place-items: center; aspect-ratio: 4/3; background: #f1efdf; color: var(--studio-green-deep); border-radius: 4px; overflow: hidden; }
.creation-art img { display: block; width: 100%; height: 100%; object-fit: contain; }
.creation-caption { display: grid; justify-items: start; align-content: center; gap: 6px; }
.creation-caption strong { overflow-wrap: anywhere; color: var(--studio-ink); font: 600 1rem/1.4 var(--font-story); }
.creation-status { flex: none; padding: 4px 8px; border: 0; border-radius: 999px; background: #3c443e; color: #fff; font-size: 11px; font-weight: 650; white-space: nowrap; }
[data-status='PENDING_REVIEW'] .creation-status { background: #f7dbac; color: #71450d; }
[data-status='APPROVED_PRIVATE'] .creation-status { background: var(--studio-green); }
.creation-actions { display: flex; flex: none; align-items: center; gap: 8px; margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--studio-border); }
.creation-new { width: 100%; min-height: 44px; display: flex; align-items: center; justify-content: center; gap: 6px; border: 1px dashed #bfcdb7; border-radius: 14px; background: rgba(241, 245, 239, .62); color: var(--studio-green-deep); font-weight: 650; transition: background-color .16s ease, border-color .16s ease; }
.creation-new:hover:not(:disabled) { border-color: var(--studio-green); background: var(--studio-green-soft); }
.creations-pages { flex: none; margin-top: 10px; }
</style>
