<script setup>
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue'
import AccountIcon from './AccountIcon.vue'
import ReadingHistoryTable from './ReadingHistoryTable.vue'
import { apiRequest, describeApiError, mediaUrl } from '../api/client'
import { historyPage, historyTime } from '../data/readingHistory'

const props = defineProps({
  profiles: { type: Array, default: () => [] },
  activeProfileId: { type: Number, default: null },
  request: { type: Function, default: apiRequest },
  refreshKey: { type: Number, default: 0 },
  growth: Boolean,
  deleting: Boolean,
})
const emit = defineEmits(['open', 'delete', 'overview'])
const labels = { CREATED: '未开始', IN_PROGRESS: '进行中', FINISHED: '已完成', INTERRUPTED: '已中断' }
const profile = ref(null)
const status = ref('')
const groups = ref([])
const totals = ref(null)
const page = ref(0)
const more = ref(true)
const pending = ref(false)
const error = ref('')
const expanded = reactive(new Map())
const featuredBook = ref(null)
const groupList = ref(null)
const visibleGroups = computed(() => {
  const book = featuredBook.value
  if (!book || groups.value.some(group => group.storybookId === book.storybookId)) return groups.value
  return [...groups.value, book].sort((a, b) => Date.parse(b.lastReadAt) - Date.parse(a.lastReadAt) || b.storybookId - a.storybookId)
})
const date = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
let controller

function query(nextPage) {
  const params = new URLSearchParams({ page: nextPage, pageSize: 12 })
  if (profile.value) params.set('childProfileId', profile.value)
  if (status.value) params.set('status', status.value)
  return params
}

async function loadBooks() {
  if (pending.value || !more.value) return
  const { signal } = controller
  pending.value = true
  error.value = ''
  try {
    const nextPage = page.value + 1
    const params = query(nextPage)
    if (props.growth && nextPage === 1) {
      params.set('growth', 'true')
      emit('overview', { pending: true })
    }
    const result = await props.request(`/reading-history/books?${params}`, { signal })
    if (signal.aborted) return
    const data = historyPage(result.data, nextPage)
    if (props.growth && nextPage === 1 && !data.summary?.statusCounts) throw new Error('成长统计暂不可用，请重试。')
    groups.value = [...groups.value, ...data.items]
    if (data.summary) totals.value = data.summary
    page.value = data.page
    more.value = data.hasMore
    if (props.growth && data.summary) emit('overview', { data: data.summary })
  } catch (err) {
    if (!signal.aborted) {
      error.value = describeApiError(err)
      if (props.growth && page.value === 0) emit('overview', { error: error.value })
    }
  } finally {
    if (!signal.aborted) pending.value = false
  }
}

async function loadSessions(id) {
  const row = expanded.get(id)
  if (!row || row.loading || !row.more) return
  const { signal } = controller
  row.loading = true
  row.error = ''
  try {
    const nextPage = row.page + 1
    const result = await props.request(`/reading-history/books/${id}/sessions?${query(nextPage)}`, { signal })
    if (signal.aborted) return
    const data = historyPage(result.data, nextPage)
    row.sessions.push(...data.items)
    row.more = data.hasMore
    row.page = data.page
  } catch (err) {
    if (!signal.aborted) row.error = describeApiError(err)
  } finally {
    if (!signal.aborted) row.loading = false
  }
}

function toggle(id, open = !expanded.get(id)?.open) {
  if (expanded.has(id)) {
    const row = expanded.get(id)
    row.open = open
    return
  }
  if (!open) return
  expanded.set(id, { open: true, sessions: [], page: 0, more: true, loading: false, error: '' })
  void loadSessions(id)
}

async function focusBook(book) {
  featuredBook.value = book
  toggle(book.storybookId, true)
  await nextTick()
  const target = groupList.value?.querySelector(`[data-storybook-id="${book.storybookId}"] .book`)
  target?.focus({ preventScroll: true })
  target?.scrollIntoView?.({ block: 'nearest' })
}

defineExpose({ focusBook, reload: loadBooks })

watch(() => props.activeProfileId, id => { profile.value = id }, { immediate: true })
watch([profile, status, () => props.request, () => props.refreshKey], () => {
  controller?.abort()
  controller = new AbortController()
  groups.value = []
  featuredBook.value = null
  expanded.clear()
  page.value = 0
  more.value = true
  totals.value = null
  pending.value = false
  void loadBooks()
}, { immediate: true })
onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <section ref="groupList" class="history-groups" :class="{ 'history-groups--growth': growth }">
    <header>
      <div v-if="growth" class="growth-group-heading">
        <h2><AccountIcon name="book" />按绘本分组查看</h2>
        <p>把同一本绘本的阅读记录整理在一起，方便查看每次阅读的变化。</p>
      </div>
      <h2 v-else>按绘本查看阅读足迹</h2>
      <div v-if="!growth" class="filters">
        <label>儿童档案 <select v-model="profile"><option :value="null">全部档案</option>
          <option v-for="p in profiles" :key="p.childProfileId" :value="p.childProfileId">{{ p.nickname || '档案 #' + p.childProfileId }}</option></select></label>
        <label>会话状态 <select v-model="status"><option value="">全部状态</option>
          <option v-for="(label, value) in labels" :key="value" :value="value">{{ label }}</option></select></label>
      </div>
      <div v-else-if="visibleGroups.length" class="growth-group-actions">
        <small v-if="totals">共 {{ totals.books }} 本绘本，{{ totals.sessions }} 次会话</small>
        <button class="secondary" type="button" @click="visibleGroups.forEach(book => toggle(book.storybookId, true))">展开已加载</button>
        <button class="secondary" type="button" @click="visibleGroups.forEach(book => toggle(book.storybookId, false))">折叠全部</button>
      </div>
    </header>
    <div v-if="totals && !growth" class="summary" aria-live="polite">
      <p><strong>{{ totals.books }}</strong> 本绘本 · {{ totals.sessions }} 次会话 · {{ totals.finished }} 次完成 · {{ totals.pages }} 页浏览 · {{ totals.reports }} 份已完成小结</p>
      <p v-if="totals.topics.length">主题分布（会话次数） · {{ totals.topics.map(t => t.topic + ' ' + t.sessions + ' 次').join('、') }}</p>
      <p v-if="totals.measuredGoalDays">按档案统计，{{ totals.measuredGoalDays }} 个有完整起止记录的阅读日中，{{ totals.goalDaysMet }} 天的会话时长达到当前每日分钟目标。</p>
    </div>
    <p v-if="!pending && !error && !groups.length">当前条件下还没有阅读记录。</p>
    <article v-for="book in visibleGroups" :key="book.storybookId" :data-storybook-id="book.storybookId">
      <button v-if="growth" class="book book--growth" type="button" :aria-expanded="Boolean(expanded.get(book.storybookId)?.open)" @click="toggle(book.storybookId)">
        <img :src="book.coverRef ? mediaUrl(book.coverRef, 'thumbnail') : '/assets/image-placeholder.svg'" alt="" loading="lazy">
        <strong>{{ book.title }}</strong>
        <span class="book-metrics">
          <span>总会话 <b>{{ book.sessionCount }}</b> 次</span>
          <span>已完成 <b>{{ book.finishedCount }}</b> 次</span>
          <span>阅读中 <b>{{ book.inProgressCount }}</b> 次</span>
          <span class="book-last-read">最近会话活动 <time :datetime="book.lastReadAt">{{ historyTime(book.lastReadAt) }}</time></span>
        </span>
        <AccountIcon name="chevron" :class="{ 'book-expanded': expanded.get(book.storybookId)?.open }" />
      </button>
      <button v-else class="book" type="button" :aria-expanded="Boolean(expanded.get(book.storybookId)?.open)" @click="toggle(book.storybookId)">
        <img v-if="book.coverRef" :src="mediaUrl(book.coverRef,'thumbnail')" alt="" loading="lazy">
        <span><strong>{{ book.title }}</strong><small>{{ book.sessionCount }} 次会话 · {{ book.pageCount }} 页浏览 · 最近 {{ date.format(new Date(book.lastReadAt)) }}</small></span>
        <span aria-hidden="true">{{ expanded.get(book.storybookId)?.open ? '−' : '+' }}</span>
      </button>
      <div v-if="expanded.get(book.storybookId)?.open" class="session-list" :class="{ 'session-list--growth': growth }">
        <ReadingHistoryTable v-if="growth && expanded.get(book.storybookId).sessions.length"
          grouped :sessions="expanded.get(book.storybookId).sessions" :deleting="deleting"
          @open="emit('open', $event)" @delete="emit('delete', $event)" />
        <template v-if="!growth"><section v-for="s in expanded.get(book.storybookId).sessions" :key="s.readingSessionId">
          <strong>{{ s.title }} · 第 {{ s.versionNumber }} 版</strong>
          <p><time :datetime="s.lastReadAt">{{ date.format(new Date(s.lastReadAt)) }}</time> · #{{ s.readingSessionId }} · {{ labels[s.status] }} · {{ s.pageCount }} 页</p>
          <p v-if="s.summary">{{ s.summary }}</p>
          <button v-if="s.status === 'FINISHED' || (s.mode === 'PARENT_CHILD' && ['CREATED','IN_PROGRESS'].includes(s.status))" type="button" @click="emit('open', s)">{{ s.status === 'FINISHED' ? '查看阅读小结' : '继续阅读' }}</button>
        </section></template>
        <p v-if="!expanded.get(book.storybookId).more && !expanded.get(book.storybookId).sessions.length">该绘本暂时没有阅读记录。</p>
        <p v-if="expanded.get(book.storybookId).error" role="alert">{{ expanded.get(book.storybookId).error }}</p>
        <button v-if="expanded.get(book.storybookId).more" type="button" :disabled="expanded.get(book.storybookId).loading" @click="loadSessions(book.storybookId)">
          {{ expanded.get(book.storybookId).loading ? '正在读取…' : expanded.get(book.storybookId).error ? '重试' : '更多会话' }}
        </button>
      </div>
    </article>
    <p v-if="error" role="alert">{{ error }}</p>
    <button v-if="more" type="button" :disabled="pending" @click="loadBooks">{{ pending ? '正在读取…' : error ? '重试' : '更多绘本' }}</button>
  </section>
</template>

<style scoped>
.history-groups { display: grid; gap: 1rem; padding: clamp(1rem, 3vw, 1.65rem); background: var(--family-paper); color: #354c40; border: 1px solid #d9dfce; border-radius: 20px; box-shadow: var(--family-shadow); }
header, .filters { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: .75rem; }
h2, p { margin: 0; }
select, button { color: inherit; font: inherit; }
select, .session-list button, .history-groups > button { min-height: 42px; padding: .55rem .85rem; border: 1px solid #bbc9bc; border-radius: 999px; background: var(--family-paper); color: inherit; }
.book { display: flex; gap: .8rem; align-items: center; width: 100%; text-align: left; border: 0; border-top: 1px solid #d9dfce; background: transparent; padding: .8rem 0; cursor: pointer; }
.book > span:first-of-type { flex: 1; }
.book img { object-fit: cover; height: 3.25rem; width: 2.5rem; border-radius: .3rem; }
.book small { display: block; margin-top: .35rem; }
.summary, .session-list, .session-list section { display: grid; gap: .5rem; }
.summary { background: #edf2e5; padding: .8rem; border-radius: 12px; }
.session-list { border-left: 2px solid #cbd6c1; margin-left: .5rem; padding-left: 1rem; }
.session-list section { padding: .5rem 0; }
.session-list button, .history-groups > button { justify-self: start; cursor: pointer; }
.history-groups--growth { padding: clamp(.85rem, 2vw, 1.3rem); gap: .65rem; background: var(--family-paper); border-color: #e7ded0; }
.growth-group-heading h2 { display: flex; gap: .55rem; align-items: center; }
.growth-group-heading p { margin-top: .3rem; color: #5e655c; font-size: .85rem; }
.growth-group-actions { display: flex; flex-wrap: wrap; align-items: center; gap: .45rem; }
.history-groups--growth article { border: 1px solid #e4dccf; border-radius: 16px; background: var(--family-paper); }
.book--growth { border: 0; display: grid; grid-template-columns: 68px minmax(95px, 1fr) minmax(0, 3fr) 20px;
  gap: .65rem; min-width: 0; padding: .55rem .75rem; }
.book--growth img { width: 68px; height: 47px; border-radius: .5rem; }
.book--growth strong, .book-metrics { min-width: 0; overflow-wrap: anywhere; }
.book-metrics { display: flex; flex-wrap: wrap; gap: .25rem 1rem; align-items: center; font-size: .85rem; }
.session-list--growth { border: 0; margin: 0; padding: 0 .75rem .6rem; }
.book--growth:focus-visible { outline: 2px solid #497853; outline-offset: -2px; border-radius: 12px; }
.book--growth > svg { rotate: 90deg; }
.book--growth > .book-expanded { rotate: -90deg; }
@media (max-width: 900px) {
  .book--growth { grid-template-columns: 52px minmax(0, 1fr) 17px; }
  .book--growth img { width: 52px; height: 39px; }
  .book--growth > svg { grid-area: 1 / 3; }
  .book-metrics { grid-column: 1 / -1; gap: .25rem .65rem; }
  .book-last-read { flex-basis: 100%; }
}
</style>
