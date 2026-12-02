<script setup>
import { computed, ref, watch } from 'vue'
import AccountIcon from './AccountIcon.vue'
import ReadingHistoryGroups from './ReadingHistoryGroups.vue'
import ReadingHistoryTable from './ReadingHistoryTable.vue'
import { apiRequest, describeApiError, mediaUrl } from '../api/client'
import { historyPage, historyStatusLabels, historyTime } from '../data/readingHistory'

const props = defineProps({
  activeProfileId: { type: Number, required: true },
  refreshKey: Number,
  deleting: Boolean,
  request: { type: Function, default: apiRequest },
})
const emit = defineEmits(['open', 'delete'])

const metrics = [
  ['sessions', '共读会话', 'chat', '次'],
  ['finished', '完成会话', 'checkCircle', '次'],
  ['readBooks', '已读绘本', 'book', '本'],
  ['pages', '累计浏览页面', 'layers', '页'],
]
const overview = ref({ pending: true })
const summary = computed(() => overview.value.data)
const bookGroups = ref(null)
const draftQuery = ref('')
const query = ref('')
const status = ref('')
const oldestFirst = ref(false)
const page = ref(1)
const sessions = ref([])
const more = ref(false)
const pending = ref(true)
const error = ref('')
const retryKey = ref(0)
const hours = computed(() => {
  const start = summary.value?.commonStartHour
  const clock = value => String(value).padStart(2, '0') + ':00'
  return Number.isInteger(start) ? `${clock(start)} – ${clock(start + 2)}` : ''
})

function submitSearch() {
  query.value = draftQuery.value.trim()
  page.value = 1
}

function sortSessions() {
  oldestFirst.value = !oldestFirst.value
  page.value = 1
}

watch([() => props.activeProfileId, () => props.refreshKey, status], () => { page.value = 1 })
watch([() => props.activeProfileId, () => props.refreshKey, status, query, oldestFirst, page, retryKey],
  async (_, __, onCleanup) => {
    const controller = new AbortController()
    const { signal } = controller
    onCleanup(() => controller.abort())
    const requestedPage = page.value
    const params = new URLSearchParams({
      childProfileId: props.activeProfileId, page: requestedPage, pageSize: 6, order: oldestFirst.value ? 'asc' : 'desc',
    })
    if (status.value) params.set('status', status.value)
    if (query.value) params.set('query', query.value)
    pending.value = true
    error.value = ''
    sessions.value = []
    more.value = false
    try {
      const result = await props.request(`/reading-history/sessions?${params}`, { signal })
      if (signal.aborted) return
      const data = historyPage(result.data, requestedPage)
      sessions.value = data.items
      more.value = data.hasMore
    } catch (err) {
      if (!signal.aborted) error.value = describeApiError(err)
    } finally {
      if (!signal.aborted) pending.value = false
    }
  }, { immediate: true })
</script>

<template>
  <section class="growth-overview" aria-label="成长记录总览">
    <div class="stats-grid">
      <article v-for="[key, label, icon, unit] in metrics" :key="key" class="stat-card">
        <AccountIcon :name="icon" />
        <div><span>{{ label }}</span><div class="growth-metric-value"><strong>{{ summary?.[key] ?? '—' }}</strong> {{ unit }}</div></div>
      </article>
    </div>
    <p v-if="overview.pending" class="family-helper" role="status">正在读取成长统计…</p>
    <p v-else-if="overview.error" class="account-data-error" role="alert">
      {{ overview.error }} <button class="secondary" type="button" @click="bookGroups?.reload()">重试统计</button>
    </p>
    <div v-if="summary" class="family-growth-panels">
      <section class="account-card family-growth-highlight">
        <div class="account-card-head"><h2><AccountIcon name="star" />阅读亮点</h2></div>
        <dl v-if="summary.lastReadAt" class="growth-facts">
          <div><dt>近 7 天完成</dt><dd>{{ summary.finishedLast7Days }} 次</dd></div>
          <div><dt>近 30 天阅读</dt><dd>{{ summary.readingLast30Days }} 次</dd></div>
          <div v-if="hours"><dt>常读时段</dt><dd>{{ hours }}</dd></div>
          <div><dt>最近阅读</dt><dd><time :datetime="summary.lastReadAt">{{ historyTime(summary.lastReadAt) }}</time></dd></div>
          <div v-if="summary.measuredGoalDays"><dt>每日目标达标</dt><dd>{{ summary.goalDaysMet }} / {{ summary.measuredGoalDays }} 个完整记录日</dd></div>
        </dl>
        <p v-else class="family-helper">继续阅读，积累更多阅读足迹后即可查看。</p>
      </section>
      <section class="account-card">
        <div class="account-card-head"><h2><AccountIcon name="bars" />会话分布</h2></div>
        <ul class="family-bars">
          <li v-for="(label, value) in historyStatusLabels" :key="value" :data-reading-status="value">
            <span>{{ label }}</span><progress :max="Math.max(summary.sessions, 1)" :value="summary.statusCounts[value] || 0" :aria-label="label" />
            <span>{{ summary.statusCounts[value] || 0 }} 次</span>
            <span>{{ summary.sessions ? Math.round((summary.statusCounts[value] || 0) * 1000 / summary.sessions) / 10 : 0 }}%</span>
          </li>
        </ul>
        <p v-if="summary.topics?.length">主题分布（会话次数） · {{ summary.topics.map(t => t.topic + ' ' + t.sessions + ' 次').join('、') }}</p>
      </section>
      <section class="account-card growth-favorites">
        <div class="account-card-head"><h2><AccountIcon name="book" />常读绘本</h2></div>
        <ol v-if="summary.topBooks.length" class="family-ranked-books">
          <li v-for="(book, index) in summary.topBooks" :key="book.storybookId">
            <button type="button" class="growth-rank" @click="bookGroups?.focusBook(book)">
              <span class="family-book-rank">{{ index + 1 }}</span>
              <img :src="book.coverRef ? mediaUrl(book.coverRef, 'thumbnail') : '/assets/image-placeholder.svg'" alt="" loading="lazy">
              <span class="growth-rank-title"><strong>{{ book.title }}</strong>
                <progress :max="summary.topBooks[0].readCount" :value="book.readCount" :aria-label="book.title" /></span>
              <span>{{ book.readCount }} 次</span>
            </button>
          </li>
        </ol>
        <p v-else class="family-helper">开始阅读后，这里会显示常读的绘本。</p>
      </section>
    </div>
  </section>

  <section class="account-card family-growth-history" aria-labelledby="growth-timeline-title">
    <div class="account-card-head">
      <h2 id="growth-timeline-title"><AccountIcon name="calendar" />阅读足迹</h2>
      <p class="family-helper">阅读时间按北京时间显示</p>
    </div>
    <form class="growth-filters" aria-label="筛选阅读足迹" @submit.prevent="submitSearch">
      <label>绘本标题 <input v-model="draftQuery" type="search" maxlength="120" placeholder="搜索绘本标题"></label>
      <button class="secondary" type="submit">搜索</button>
      <label>会话状态 <select v-model="status">
        <option value="">全部状态</option>
        <option v-for="(label, value) in historyStatusLabels" :key="value" :value="value">{{ label }}</option>
      </select></label>
      <button class="secondary growth-mobile-sort" type="button" @click="sortSessions">
        {{ oldestFirst ? '最早时间优先' : '最近时间优先' }}
      </button>
    </form>
    <p v-if="pending" class="family-helper" role="status">正在读取阅读记录…</p>
    <p v-else-if="error" class="account-data-error" role="alert">
      {{ error }} <button class="secondary" type="button" @click="retryKey++">重试</button>
    </p>
    <ReadingHistoryTable v-else-if="sessions.length" :sessions="sessions" :oldest-first="oldestFirst"
      :deleting="deleting" @sort="sortSessions" @open="emit('open', $event)" @delete="emit('delete', $event)" />
    <p v-else class="family-helper">{{ query || status ? '暂无匹配的阅读记录。' : '这个档案还没有阅读记录。' }}</p>
    <nav v-if="page > 1 || more" class="growth-pagination" aria-label="阅读足迹分页">
      <button class="secondary" type="button" :disabled="pending || page <= 1" @click="page--">上一页</button>
      <span>第 {{ page }} 页</span>
      <button class="secondary" type="button" :disabled="pending || !more" @click="page++">下一页</button>
    </nav>
  </section>

  <ReadingHistoryGroups ref="bookGroups" growth :active-profile-id="activeProfileId" :refresh-key="refreshKey"
    :request="request" :deleting="deleting" @overview="overview = $event" @open="emit('open', $event)" @delete="emit('delete', $event)" />
</template>

<style scoped>
.growth-overview { display: grid; gap: .7rem; min-width: 0; }
.growth-overview .stats-grid { gap: 0; padding-block: 10px; border-block: 1px solid var(--family-line); }
.growth-overview .stat-card { min-height: 76px; padding: 10px 14px; border: 0; border-radius: 0; background: transparent; box-shadow: none; }
.growth-overview .stat-card::before, .growth-overview .stat-card::after { content: none; }
.growth-facts { display: grid; gap: .75rem; margin: 0; }
.growth-facts > div { display: flex; align-items: baseline; flex-wrap: wrap; justify-content: space-between; gap: .25rem .7rem; }
.growth-facts dt { color: var(--family-muted); }
.growth-facts dd { margin: 0; font-weight: 650; }
.growth-favorites { grid-column: 1 / -1; }
.growth-metric-value { display: flex; align-items: baseline; gap: .35rem; }
.growth-rank { display: grid; grid-template-columns: 24px 46px minmax(0, 1fr) auto; gap: .55rem;
  align-items: center; width: 100%; padding: .22rem 0; border: 0; background: transparent; text-align: left; color: inherit; cursor: pointer; }
.growth-rank:hover strong { text-decoration: underline; text-underline-offset: .2em; }
.growth-rank img { width: 46px; height: 32px; }
.growth-rank-title { display: grid; gap: .15rem; min-width: 0; overflow-wrap: anywhere; }
.growth-rank-title progress { width: 100%; }
.family-ranked-books > li { display: block; }
.growth-filters, .growth-pagination { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; }
.growth-filters { margin-bottom: .7rem; }
.growth-filters label { display: inline-flex; align-items: center; flex-wrap: wrap; gap: .4rem; min-width: 0; }
.growth-filters input, .growth-filters select { max-width: 100%; padding: .45rem .6rem; border: 1px solid #d9d5c7;
  border-radius: .55rem; background: #fffcf7; color: inherit; font: inherit; }
.growth-pagination { justify-content: flex-end; margin-top: .7rem; }
.growth-filters > .growth-mobile-sort.secondary { display: none; }
@media (min-width: 901px) {
  .family-ranked-books { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 0 20px; }
  .family-ranked-books li + li { border-top: 0; }
}
@media (max-width: 900px) {
  .growth-overview .family-growth-panels { grid-template-columns: 1fr; }
  .growth-rank { min-height: 42px; }
  .growth-filters input { width: min(140px, 40vw); }
  .growth-filters > .growth-mobile-sort.secondary { display: inline-flex; }
}
</style>
