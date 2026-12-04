<script setup>
import { computed, ref, watch } from 'vue'
import AccountIcon from './AccountIcon.vue'
import ProfileAvatar from './ProfileAvatar.vue'
import YayaLoading from './YayaLoading.vue'
import { apiRequest, mediaUrl } from '../api/client'
import { ageLabels } from '../data/bookMetadata'
import { historyPage, historyStatusLabels, historyTime } from '../data/readingHistory'

const props = defineProps({
  auth: { type: Object, required: true },
  guardianAvatar: String,
  profiles: { type: Array, required: true },
  childAvatars: { type: Object, required: true },
  activeProfile: Object,
  profilesLoading: Boolean,
  profilesError: String,
  plan: { type: Object, required: true },
  progress: { type: Object, required: true },
  refreshKey: Number,
  deleting: Boolean,
  canResume: { type: Function, required: true },
})
const emit = defineEmits(['navigate', 'select-profile', 'add-profile', 'open', 'detail', 'delete'])
const summary = ref(null)
const recentBooks = ref([])
const history = ref(null)
const summaryError = ref(false)
const historyError = ref(false)
const retry = ref(0)
const profileId = computed(() => props.activeProfile?.childProfileId)
const shortDate = new Intl.DateTimeFormat('zh-CN', { month: 'long', day: 'numeric', timeZone: 'Asia/Shanghai' })
const weekDate = new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric' })
const weekDays = ['一', '二', '三', '四', '五', '六', '日']
const placeholder = '/assets/image-placeholder.svg'

watch([() => props.auth.authenticated, () => props.auth.accountId, profileId, () => props.refreshKey, retry],
  ([authenticated, accountId, childProfileId, refreshKey], previous, onCleanup) => {
    if (!authenticated || accountId !== previous?.[1] || childProfileId !== previous?.[2] || refreshKey !== previous?.[3]) {
      summary.value = history.value = null
      recentBooks.value = []
    }
    summaryError.value = historyError.value = false
    if (!authenticated || !childProfileId) return

    const controller = new AbortController()
    onCleanup(() => controller.abort())
    const { signal } = controller
    const scope = new URLSearchParams({ childProfileId, page: 1, pageSize: 4 })
    apiRequest(`/reading-history/books?${scope}&growth=true`, { signal })
      .then(result => {
        const data = historyPage(result.data, 1)
        if (!Array.isArray(data.summary?.topBooks)) throw new Error('统计缺少常读绘本')
        if (!signal.aborted) {
          summary.value = data.summary
          recentBooks.value = data.items
        }
      })
      .catch(() => {
        if (signal.aborted) return
        summary.value = null
        recentBooks.value = []
        summaryError.value = true
      })
    apiRequest(`/reading-history/sessions?${scope}`, { signal })
      .then(result => {
        const data = historyPage(result.data, 1)
        if (data.items.some(item => item.childProfileId !== childProfileId)) throw new Error('阅读档案不一致')
        if (!signal.aborted) history.value = data.items
      })
      .catch(() => {
        if (signal.aborted) return
        history.value = null
        historyError.value = true
      })
  }, { immediate: true })

const shelf = computed(() => {
  const recent = (history.value || []).filter(session => session.pageCount > 0 || session.startedAt)
  const byBook = new Map()
  for (const session of recent) {
    if (!byBook.has(session.storybookId)) byBook.set(session.storybookId, { ...session, session })
  }
  for (const book of summary.value?.topBooks || []) {
    byBook.set(book.storybookId, { ...book, ...byBook.get(book.storybookId) })
  }
  for (const book of recentBooks.value) {
    if (!byBook.has(book.storybookId) && book.readCount > 0) byBook.set(book.storybookId, book)
  }
  return [...byBook.values()].slice(0, 4)
})
const latestRead = computed(() => history.value?.find(session => session.pageCount > 0 || session.startedAt))
const resumable = computed(() => history.value?.find(props.canResume))
const highlights = computed(() => summary.value ? [
  ['book', '累计已读绘本', summary.value.readBooks, '本'],
  ['checkCircle', '近 7 天完成', summary.value.finishedLast7Days, '次'],
  ['layers', '累计浏览页面', summary.value.pages, '页'],
] : [])
const stats = computed(() => summary.value ? [
  ['chat', '近 30 天阅读会话', summary.value.readingLast30Days],
  ['checkCircle', '累计完成会话', summary.value.finished],
  ['book', '已有阅读小结', summary.value.reports],
] : [])

function showBook(book) {
  if (book.session && props.canResume(book.session)) emit('open', book.session)
  else emit('detail', book.storyVersionId)
}
function continueReading() {
  if (resumable.value) emit('open', resumable.value)
  else emit('navigate', 'library')
}
function cover(book, variant) {
  return book.coverRef ? mediaUrl(book.coverRef, variant) : placeholder
}
</script>

<template>
  <div class="reading-hub">
    <div class="hub-row hub-row--family">
      <section class="account-card hub-parent" aria-labelledby="hub-parent-title">
        <ProfileAvatar class="hub-parent-avatar" :avatar="guardianAvatar" :nickname="auth.nickname" />
        <div class="hub-parent-copy">
          <h2 id="hub-parent-title">家长账户</h2>
          <strong>{{ auth.nickname || '知芽家长' }}</strong>
          <span v-if="auth.accountId">账号 ID {{ auth.accountId }}</span>
        </div>
        <button class="secondary hub-link" type="button" @click="emit('navigate', 'account/profile')">编辑资料 <AccountIcon name="chevron" /></button>
      </section>
      <section class="account-card hub-children" aria-labelledby="hub-children-title">
        <div class="account-card-head">
          <h2 id="hub-children-title"><AccountIcon name="sprout" />我的孩子</h2>
          <button class="secondary hub-link" type="button" @click="emit('navigate', 'account/children')">管理儿童档案 <AccountIcon name="chevron" /></button>
        </div>
        <YayaLoading v-if="profilesLoading && !profiles.length" label="正在读取儿童档案…" />
        <div v-else class="hub-children-actions">
          <div v-if="profiles.length" class="hub-children-list">
            <button v-for="profile in profiles" :key="profile.childProfileId" class="hub-child" type="button"
                    :aria-pressed="profile.childProfileId === profileId" @click="profile.childProfileId !== profileId && emit('select-profile', profile.childProfileId)">
              <ProfileAvatar class="hub-child-avatar" kind="child" :avatar="childAvatars[profile.childProfileId]" :nickname="profile.nickname" />
              <span><strong>{{ profile.nickname || '未命名宝贝' }}</strong><small>{{ ageLabels[profile.ageBand] || '年龄段暂缺' }}</small></span>
              <AccountIcon v-if="profile.childProfileId === profileId" class="hub-child-check" name="checkCircle" />
            </button>
          </div>
          <p v-else class="hub-state">还没有儿童档案。</p>
          <button class="hub-add-child" type="button" aria-haspopup="dialog"
                  :disabled="!auth.authenticated || profilesLoading || Boolean(profilesError)" @click="emit('add-profile')">
            <AccountIcon name="plus" />添加儿童
          </button>
        </div>
      </section>
    </div>

    <div class="hub-row">
      <section class="account-card hub-highlights" aria-labelledby="hub-highlights-title">
        <div class="account-card-head">
          <h2 id="hub-highlights-title"><AccountIcon name="book" />阅读亮点</h2>
          <span v-if="activeProfile?.nickname" class="hub-heading-note">{{ activeProfile.nickname }}</span>
        </div>
        <dl v-if="summary" class="hub-open-book">
          <div v-for="[icon, label, value, unit] in highlights" :key="label">
            <AccountIcon :name="icon" /><dt>{{ label }}</dt><dd><strong>{{ value }}</strong> {{ unit }}</dd>
          </div>
        </dl>
        <p v-else-if="summaryError" class="hub-state" role="alert">阅读统计暂未更新。 <button class="text-button" type="button" @click="retry++">重新读取</button></p>
        <YayaLoading v-else-if="profileId" label="正在读取阅读亮点…" />
        <p v-else class="hub-state">选择儿童档案后查看阅读亮点。</p>
      </section>
      <section class="account-card hub-stats" aria-labelledby="hub-stats-title">
        <div class="account-card-head"><h2 id="hub-stats-title"><AccountIcon name="bars" />阅读统计</h2></div>
        <dl v-if="summary" class="hub-stat-list">
          <div v-for="[icon, label, value] in stats" :key="label">
            <dt><AccountIcon :name="icon" />{{ label }}</dt><dd>{{ value }} 次</dd>
            <progress :max="Math.max(summary.sessions, 1)" :value="value" :aria-label="label + '占全部会话的比例'" />
          </div>
        </dl>
        <p v-else-if="summaryError" class="hub-state">阅读统计暂不可用。</p>
        <YayaLoading v-else-if="profileId" label="正在读取会话统计…" />
        <p v-else class="hub-state">选择儿童档案后查看会话统计。</p>
      </section>
    </div>

    <div class="hub-row hub-row--shelf">
      <section class="account-card hub-shelf" aria-labelledby="hub-shelf-title">
        <div class="account-card-head">
          <h2 id="hub-shelf-title"><AccountIcon name="book" />我的书架</h2>
          <button class="secondary hub-link" type="button" @click="emit('navigate', 'account/shelf')">查看全部书架 <AccountIcon name="chevron" /></button>
        </div>
        <ul v-if="shelf.length" class="hub-books" aria-label="最近阅读与常读绘本">
          <li v-for="book in shelf" :key="book.storybookId">
            <button class="hub-cover" type="button" @click="showBook(book)">
              <img :src="cover(book, 'thumbnail')" alt="">
              <strong>{{ book.title }}</strong>
              <small v-if="book.session">{{ historyStatusLabels[book.session.status] }}</small>
              <small v-else>阅读 {{ book.readCount }} 次</small>
            </button>
          </li>
        </ul>
        <YayaLoading v-else-if="profileId && !history && !historyError" label="正在读取绘本…" />
        <p v-else class="hub-state">{{ historyError ? '阅读绘本暂未更新。' : '读过的绘本会出现在这里。' }}</p>
      </section>
      <section class="account-card hub-growth" aria-labelledby="hub-growth-title">
        <div class="account-card-head">
          <h2 id="hub-growth-title"><AccountIcon name="sprout" />成长记录</h2>
          <button class="secondary hub-link" type="button" @click="emit('navigate', 'account/growth')">查看成长记录 <AccountIcon name="chevron" /></button>
        </div>
        <article v-if="latestRead" class="hub-growth-entry">
          <img :src="cover(latestRead, 'thumbnail')" alt="">
          <div>
            <time :datetime="latestRead.lastReadAt">{{ shortDate.format(new Date(latestRead.lastReadAt)) }}</time>
            <h3>{{ latestRead.title }}</h3>
            <p>{{ historyStatusLabels[latestRead.status] }} · 已浏览 {{ latestRead.pageCount }} 页</p>
            <button v-if="latestRead.status === 'FINISHED'" type="button" class="text-button"
                    @click="emit('open', latestRead)">查看阅读小结 <AccountIcon name="chevron" /></button>
          </div>
        </article>
        <p v-else-if="historyError || !profileId || history" class="hub-state"> {{ historyError ? '成长记录暂未更新。' : '共读后，这里会显示最新的阅读记录。' }}</p>
        <YayaLoading v-else label="正在读取成长记录…" />
      </section>
    </div>

    <div class="hub-row hub-row--footprint">
      <section class="account-card hub-footprint" aria-labelledby="hub-footprint-title">
        <div class="account-card-head">
          <h2 id="hub-footprint-title"><AccountIcon name="clock" />阅读足迹</h2>
          <button class="secondary hub-link" type="button" @click="emit('navigate', 'account/growth')">查看全部记录 <AccountIcon name="chevron" /></button>
        </div>
        <ol v-if="history?.length" class="hub-sessions">
          <li v-for="session in history.slice(0, 3)" :key="session.readingSessionId" class="hub-session">
            <img :src="cover(session, 'thumbnail')" alt="">
            <div class="hub-session-copy">
              <time :datetime="session.lastReadAt">{{ historyTime(session.lastReadAt) }}</time>
              <strong>{{ session.title }}</strong>
              <span>{{ historyStatusLabels[session.status] }} · {{ session.pageCount }} 页</span>
            </div>
            <div class="hub-session-actions">
              <button v-if="session.status === 'FINISHED' || canResume(session)" class="secondary" type="button" @click="emit('open', session)">
                {{ session.status === 'FINISHED' ? '查看小结' : '继续阅读' }}
              </button>
              <button class="danger" type="button" :disabled="deleting" @click="emit('delete', session)">删除记录</button>
            </div>
          </li>
        </ol>
        <p v-else-if="historyError" class="hub-state" role="alert">阅读记录暂未更新。 <button class="text-button" type="button" @click="retry++">重新读取</button></p>
        <YayaLoading v-else-if="profileId && !history" label="正在读取阅读记录…" />
        <p v-else class="hub-state">{{ profileId ? '这个档案还没有阅读记录。' : '选择儿童档案后查看阅读记录。' }}</p>
      </section>
      <section class="account-card hub-plan" aria-labelledby="hub-plan-title">
        <div class="account-card-head">
          <h2 id="hub-plan-title"><AccountIcon name="calendar" />阅读计划</h2>
          <button class="secondary hub-link" type="button" @click="emit('navigate', 'account/plan')">查看／调整计划 <AccountIcon name="chevron" /></button>
        </div>
        <template v-if="profileId">
          <div class="hub-plan-week"><span>本周 <time :datetime="progress.week[0].key">{{ weekDate.format(progress.week[0].date) }}</time> – <time :datetime="progress.week[6].key">{{ weekDate.format(progress.week[6].date) }}</time></span><strong>{{ progress.weekly }} / {{ plan.weekly }} 天</strong></div>
          <progress :max="plan.weekly" :value="progress.weekly" aria-label="本周已阅读天数" />
          <ol class="hub-week">
            <li v-for="(day, index) in progress.week" :key="day.key" :class="{ 'hub-day-read': day.read }" :aria-current="day.today ? 'date' : undefined">
              <span :class="{ 'sr-only': day.read }">周{{ weekDays[index] }}</span><AccountIcon v-if="day.read" name="check" /><span class="sr-only">，{{ day.read ? '已阅读' : '待阅读' }}</span>
            </li>
          </ol>
          <p class="hub-plan-today">今天已读 <strong>{{ progress.minutes }} / {{ plan.minutes }}</strong> 分钟，读完 <strong>{{ progress.books }} / {{ plan.books }}</strong> 本。</p>
          <button class="primary hub-continue" type="button" @click="continueReading">{{ resumable ? '继续阅读' : '去绘本馆' }} <AccountIcon name="chevron" /></button>
        </template>
        <p v-else class="hub-state">选择儿童档案后设置阅读计划。</p>
      </section>
    </div>
  </div>
</template>

<style src="./AccountOverview.css"></style>
