<script setup>
import { onBeforeUnmount, reactive, ref, watch } from 'vue'
import { apiRequest, describeApiError, mediaUrl } from '../api/client'

const props = defineProps({
  profiles: { type: Array, default: () => [] },
  activeProfileId: { type: Number, default: null },
  request: { type: Function, default: apiRequest },
  refreshKey: { type: Number, default: 0 },
})
const emit = defineEmits(['open'])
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
const date = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
let controller

function query(nextPage) {
  const params = new URLSearchParams({ page: nextPage, pageSize: 12 })
  if (profile.value) params.set('childProfileId', profile.value)
  if (status.value) params.set('status', status.value)
  return params
}

function readPage(data, expectedPage) {
  if (data?.page !== expectedPage || !Array.isArray(data.items) || typeof data.hasMore !== 'boolean' ||
      data.items.some(item => !Number.isSafeInteger(item?.storybookId) || !Number.isFinite(Date.parse(item.lastReadAt)))) {
    throw new Error('阅读历史数据不完整，请重新读取。')
  }
  return data
}

async function loadBooks() {
  if (pending.value || !more.value) return
  const { signal } = controller
  pending.value = true
  error.value = ''
  try {
    const nextPage = page.value + 1
    const result = await props.request(`/reading-history/books?${query(nextPage)}`, { signal })
    if (signal.aborted) return
    const data = readPage(result.data, nextPage)
    groups.value = [...groups.value, ...data.items]
    if (data.summary) totals.value = data.summary
    page.value = data.page
    more.value = data.hasMore
  } catch (err) {
    if (!signal.aborted) error.value = describeApiError(err)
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
    const data = readPage(result.data, nextPage)
    row.sessions.push(...data.items)
    row.more = data.hasMore
    row.page = data.page
  } catch (err) {
    if (!signal.aborted) row.error = describeApiError(err)
  } finally {
    if (!signal.aborted) row.loading = false
  }
}

function toggle(id) {
  if (expanded.has(id)) {
    const row = expanded.get(id)
    row.open = !row.open
    return
  }
  expanded.set(id, { open: true, sessions: [], page: 0, more: true, loading: false, error: '' })
  void loadSessions(id)
}

watch(() => props.activeProfileId, id => { profile.value = id }, { immediate: true })
watch([profile, status, () => props.request, () => props.refreshKey], () => {
  controller?.abort()
  controller = new AbortController()
  groups.value = []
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
  <section class="history-groups">
    <header><h2>按绘本查看阅读足迹</h2>
      <div class="filters">
        <label>儿童档案 <select v-model="profile"><option :value="null">全部档案</option>
          <option v-for="p in profiles" :key="p.childProfileId" :value="p.childProfileId">{{ p.nickname || '档案 #' + p.childProfileId }}</option></select></label>
        <label>会话状态 <select v-model="status"><option value="">全部状态</option>
          <option v-for="(label, value) in labels" :key="value" :value="value">{{ label }}</option></select></label>
      </div>
    </header>
    <div v-if="totals" class="summary" aria-live="polite">
      <p><strong>{{ totals.books }}</strong> 本绘本 · {{ totals.sessions }} 次会话 · {{ totals.finished }} 次完成 · {{ totals.pages }} 页浏览 · {{ totals.reports }} 份已完成小结</p>
      <p v-if="totals.topics.length">主题分布（会话次数） · {{ totals.topics.map(t => t.topic + ' ' + t.sessions + ' 次').join('、') }}</p>
      <p v-if="totals.measuredGoalDays">按档案统计，{{ totals.measuredGoalDays }} 个有完整起止记录的阅读日中，{{ totals.goalDaysMet }} 天的会话时长达到当前每日分钟目标。</p>
    </div>
    <p v-if="!pending && !error && !groups.length">当前条件下还没有阅读记录。</p>
    <article v-for="book in groups" :key="book.storybookId">
      <button class="book" type="button" :aria-expanded="Boolean(expanded.get(book.storybookId)?.open)" @click="toggle(book.storybookId)">
        <img v-if="book.coverRef" :src="mediaUrl(book.coverRef,'thumbnail')" alt="" loading="lazy">
        <span><strong>{{ book.title }}</strong><small>{{ book.sessionCount }} 次会话 · {{ book.pageCount }} 页浏览 · 最近 {{ date.format(new Date(book.lastReadAt)) }}</small></span>
        <span aria-hidden="true">{{ expanded.get(book.storybookId)?.open ? '−' : '+' }}</span>
      </button>
      <div v-if="expanded.get(book.storybookId)?.open" class="session-list">
        <section v-for="s in expanded.get(book.storybookId).sessions" :key="s.readingSessionId">
          <strong>{{ s.title }} · 第 {{ s.versionNumber }} 版</strong>
          <p><time :datetime="s.lastReadAt">{{ date.format(new Date(s.lastReadAt)) }}</time> · #{{ s.readingSessionId }} · {{ labels[s.status] }} · {{ s.pageCount }} 页</p>
          <p v-if="s.summary">{{ s.summary }}</p>
          <button v-if="s.status === 'FINISHED' || (s.mode === 'PARENT_CHILD' && ['CREATED','IN_PROGRESS'].includes(s.status))" type="button" @click="emit('open', s)">{{ s.status === 'FINISHED' ? '查看阅读小结' : '继续阅读' }}</button>
        </section>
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
.history-groups { display: grid; gap: 1rem; padding: clamp(1rem, 3vw, 1.65rem); background: #fffcf4; color: #354c40; border: 1px solid #d9dfce; border-radius: 1rem; }
header, .filters { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: .75rem; }
h2, p { margin: 0; }
select, button { color: inherit; font: inherit; }
select, .session-list button, .history-groups > button { padding: .45rem .7rem; border: 1px solid #bbc9bc; border-radius: .5rem; background: white; }
.book { display: flex; gap: .8rem; align-items: center; width: 100%; text-align: left; border: 0; border-top: 1px solid #d9dfce; background: transparent; padding: .8rem 0; cursor: pointer; }
.book > span:first-of-type { flex: 1; }
.book img { object-fit: cover; height: 3.25rem; width: 2.5rem; border-radius: .3rem; }
.book small { display: block; margin-top: .35rem; }
.summary, .session-list, .session-list section { display: grid; gap: .5rem; }
.summary { background: #edf2e5; padding: .8rem; border-radius: .5rem; }
.session-list { border-left: 2px solid #cbd6c1; margin-left: .5rem; padding-left: 1rem; }
.session-list section { padding: .5rem 0; }
.session-list button, .history-groups > button { justify-self: start; cursor: pointer; }
</style>
