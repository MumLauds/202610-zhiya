<script setup>
import { ref, watch } from 'vue'
import { getReviewDraft, listCreations } from '../api/storyWorkshop'
import { describeApiError, mediaUrl } from '../api/client'
import AccountIcon from './AccountIcon.vue'

const props = defineProps({
  accountId: Number, currentDraftId: Number, approvedVersionId: Number,
  reviewDisabled: Boolean, creationDisabled: Boolean,
})
const emit = defineEmits(['open-draft', 'start-creation'])
const filters = [
  { value: '', label: '全部' },
  { value: 'PENDING_REVIEW', label: '待审核' },
  { value: 'APPROVED_PRIVATE', label: '已完成' },
]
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
    <p v-else-if="!items.length" class="creations-empty"><AccountIcon name="book" />
      {{ status ? `暂无${filters.find(filter => filter.value === status).label}的绘本。` : '还没有创作绘本。' }}
    </p>
    <ul v-if="!loading && !error" class="creation-list">
      <li v-for="item in items" :key="item.storyVersionId" class="creation-card" :data-status="item.status">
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
.creations { margin-block: clamp(24px, 3.7vw, 44px) 0; min-width: 0; color: var(--studio-ink); }
.creations-heading, .creation-filters, .creations-pages { display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: center; }
.creations h2 { margin: 0; font: 800 21px/1.25 var(--font-ui); }
.creation-filters { gap: 4px; }
.creation-filters button { border: 1px solid transparent; border-radius: 6px; padding: 6px 9px; color: var(--studio-muted); background: transparent; }
.creation-filters button[aria-pressed='true'] { color: var(--studio-green-deep); background: var(--studio-green-soft); }
.creations-empty { display: flex; align-items: center; gap: 8px; margin-top: 12px; color: var(--studio-muted); }
.creation-list { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin: 15px 0 0; padding: 0; list-style: none; }
.creation-card { display: grid; align-content: start; gap: 7px; padding: 9px; border: 1px solid var(--studio-border); border-radius: 10px; background: var(--studio-white); box-shadow: 0 2px 6px #1a190e0c; }
.creation-card[data-status='PENDING_REVIEW'] { border-color: #edce9c; }
.creation-card[data-status='DRAFT'] { border-color: #9ab5c8; }
.creation-art { display: grid; place-items: center; overflow: hidden; aspect-ratio: 2.5; border-radius: 6px; background: #eff1e6; color: var(--studio-green-deep); }
.creation-art img { display: block; width: 100%; height: 100%; object-fit: cover; }
.creation-caption { display: flex; align-items: center; justify-content: space-between; min-width: 0; gap: 5px; }
.creation-caption strong { min-width: 0; overflow: hidden; color: var(--studio-ink); font-size: 13px; text-overflow: ellipsis; white-space: nowrap; }
.creation-status { flex: none; padding: 3px 5px; border: 0; border-radius: 5px; background: #3c443e; color: #fff; font-size: 11px; font-weight: 700; white-space: nowrap; }
[data-status='PENDING_REVIEW'] .creation-status { background: #f7dbac; color: #71450d; }
[data-status='APPROVED_PRIVATE'] .creation-status { background: var(--studio-green); }
.creation-new { width: 100%; min-height: 105px; height: 100%; display: grid; align-content: center; justify-items: center; gap: 5px; border: 1px dashed #c2d0b9; border-radius: 10px; background: #f4f5ed; color: var(--studio-green-deep); font-weight: 750; }
.creations-pages { margin-top: 16px; }
@media (max-width: 720px) {
  .creation-list { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
