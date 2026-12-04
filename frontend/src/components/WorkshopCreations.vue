<script setup>
import YayaLoading from './YayaLoading.vue'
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
}
</script>

<template>
  <section class="creations" aria-labelledby="workshop-creations-title">
    <div class="creations-heading">
      <h2 id="workshop-creations-title">我的创作</h2>
      <button v-if="items.length > 3 || hasMore || page > 1" class="creation-expand" type="button" :aria-expanded="expanded"
          @click="expanded = !expanded; page = 1">{{ expanded ? '收起' : '查看全部' }}</button>
    </div>
    <div class="creation-filters" aria-label="按创作状态筛选">
      <button v-for="filter in filters" :key="filter.value" type="button" :aria-pressed="status === filter.value"
        @click="chooseStatus(filter.value)">{{ filter.label }}</button>
    </div>
    <YayaLoading v-if="loading" label="正在读取你的创作…" />
    <div v-else-if="error" role="alert"><p>{{ error }}</p><button type="button" class="secondary" @click="retry++">重试</button></div>
    <p v-else-if="!items.length" class="creations-empty"><AccountIcon name="book" />
      {{ status ? `暂无${filters.find(filter => filter.value === status).label}的绘本。` : '还没有创作绘本。' }}
    </p>
    <ul v-if="!loading && !error" class="creation-list">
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
      <li><button type="button" class="creation-new" :disabled="creationDisabled" @click="emit('start-creation')">
        <AccountIcon name="plus" />新建创作
      </button></li>
    </ul>
    <p v-if="reviewError" role="alert">{{ reviewError }}</p>
    <div v-if="expanded && (page > 1 || hasMore)" class="creations-pages">
      <button class="secondary" type="button" :disabled="loading || page === 1" @click="page--">上一页</button>
      <button class="secondary" type="button" :disabled="loading || !hasMore" @click="page++">下一页</button>
    </div>
  </section>
</template>

<style scoped>
.creations { min-width: 0; padding: clamp(16px, 2vw, 26px); border: 1px solid var(--studio-border); border-radius: 12px; background: #fffdf7; color: var(--studio-ink); }
.creations-heading, .creation-filters, .creations-pages { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.creations-heading { justify-content: space-between; gap: 10px; padding-bottom: 14px; border-bottom: 1px solid var(--studio-border); }
.creations h2 { margin: 0; font: 750 21px/1.3 var(--font-story); }
.creation-expand { border: 0; background: transparent; color: var(--studio-green-deep); padding: 8px 0 8px 8px; }
.creation-filters { margin-top: 10px; }
.creation-filters button { padding: 5px 7px; border: 0; border-radius: 4px; color: var(--studio-muted); background: transparent; }
.creation-filters button[aria-pressed='true'] { color: var(--studio-green-deep); background: var(--studio-green-soft); }
.creations-empty { display: flex; align-items: center; gap: 8px; padding-block: 16px; color: var(--studio-muted); }
.creation-list { display: grid; margin: 0; padding: 0; list-style: none; }
.creation-card { display: grid; align-items: center; grid-template-columns: clamp(64px, 6vw, 86px) minmax(0, 1fr); gap: 12px; padding-block: 13px; border-bottom: 1px solid var(--studio-border); }
.creation-art { display: grid; place-items: center; aspect-ratio: 4/3; background: #f1efdf; color: var(--studio-green-deep); border-radius: 4px; overflow: hidden; }
.creation-art img { display: block; width: 100%; height: 100%; object-fit: contain; }
.creation-caption { display: grid; justify-items: start; align-content: center; gap: 6px; }
.creation-caption strong { overflow-wrap: anywhere; color: var(--studio-ink); font: 700 1rem/1.4 var(--font-story); }
.creation-status { flex: none; padding: 3px 5px; border: 0; border-radius: 5px; background: #3c443e; color: #fff; font-size: 11px; font-weight: 700; white-space: nowrap; }
[data-status='PENDING_REVIEW'] .creation-status { background: #f7dbac; color: #71450d; }
[data-status='APPROVED_PRIVATE'] .creation-status { background: var(--studio-green); }
.creation-new { margin-top: 12px; width: 100%; min-height: 44px; display: flex; align-items: center; justify-content: center; gap: 6px; border: 1px dashed #c2d0b9; border-radius: 6px; background: transparent; color: var(--studio-green-deep); font-weight: 650; }
.creations-pages { margin-top: 16px; }
</style>
