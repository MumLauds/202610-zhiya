<script setup>
import ReadingHistoryGroups from '../components/ReadingHistoryGroups.vue'
import { vModalFocus } from '../components/modalFocus'
import AccountIcon from '../components/AccountIcon.vue'
import AccountReadingCard from '../components/AccountReadingCard.vue'
import ProfileAvatar from '../components/ProfileAvatar.vue'
import ProfileAvatarDialog from '../components/ProfileAvatarDialog.vue'
import YayaConsentPanel from '../components/YayaConsentPanel.vue'
import { computed, reactive, ref, watch } from 'vue'
import { describeApiError } from '../api/client'
import { getStoryVersion } from '../api/storybooks'
import { mapApiBook } from '../data/preview'
import { accountSections } from '../data/accountSections'
import { ageLabels } from '../data/bookMetadata'
import { defaultPlan, readPlan, readingProfileKey, useReadingPlanProgress, storePlan } from '../data/readingPlan'
import { countReadPages } from '../data/readingProgress'

const props = defineProps({
  section: { type: String, default: 'overview' },
  auth: { type: Object, required: true },
  guardianAvatar: { type: String, default: '' },
  saveGuardianAvatarAction: Function,
  childAvatars: { type: Object, default: () => ({}) },
  saveChildAvatarAction: Function,
  profiles: { type: Array, default: () => [] },
  profilesError: { type: String, default: '' },
  profilesLoading: { type: Boolean, default: false },
  activeProfileId: { type: Number, default: null },
  sessions: { type: Array, default: () => [] },
  moreSessions: Boolean,
  sessionsError: { type: String, default: '' },
  books: { type: Array, default: () => [] },
  booksLoading: Boolean,
  booksError: { type: String, default: '' },
  moreBooks: Boolean,
  recommendations: { type: Array, default: () => [] },
  recommendationsLoading: Boolean,
  recommendationsError: { type: String, default: '' },
  mobileEntry: Boolean,
  totals: { type: Object, required: true },
  totalsLoaded: { type: Boolean, default: true },
  loading: { type: Boolean, default: false },
  saveProfileAction: { type: Function, required: true },
  deleteProfileAction: { type: Function, default: async () => false },
  deleteSessionAction: { type: Function, default: async () => false },
  checkDeletionAction: { type: Function, default: async () => 'unconfirmed' },
  pendingDeletionChecks: { type: Object, default: () => ({}) },
  reloadAccountDataAction: { type: Function, default: async () => false },
})

const emit = defineEmits(['navigate', 'detail', 'select-profile', 'sign-out', 'reload-sessions', 'more-sessions', 'reload-books', 'more-books', 'reload-recommendations'])
const editing = ref(false)
const focusProfileGoal = ref(false)
const avatarTarget = ref(null)
const avatarMessage = ref('')
const saving = ref(false)
const saveError = ref('')
const deleteTarget = ref(null)
const deleteBusy = ref(false)
const historyRefresh = ref(0)
const deleteError = ref('')
const emptyProfile = { childProfileId: null, nickname: '', ageBand: 'AGE_4_5', interests: '', preferredMinutes: 15 }
const form = reactive({ ...emptyProfile })
const plan = reactive(readPlan(null))
const planMessage = ref('')
const planError = ref(false)
const shelfFilter = ref('all')
const shelfQuery = ref('')
const shelfOrder = ref('recent')
const oldestFirst = ref(false)
const favorites = ref([])
const favoritesError = ref('')

watch(() => props.section, () => {
  avatarTarget.value = null
  avatarMessage.value = ''
})

const avatarChild = computed(() => props.profiles.find(profile => profile.childProfileId === avatarTarget.value?.profileId))
const avatarEditorOpen = computed(() => avatarTarget.value && (avatarTarget.value.profileId
  ? props.section === 'children' && avatarChild.value && props.saveChildAvatarAction
  : props.section === 'profile' && props.saveGuardianAvatarAction))

function openAvatarEditor(profileId = null) {
  avatarMessage.value = ''
  avatarTarget.value = { profileId }
}

function saveAvatar(avatar) {
  if (!avatarTarget.value) return false
  const { profileId } = avatarTarget.value
  return profileId ? props.saveChildAvatarAction?.(profileId, avatar) : props.saveGuardianAvatarAction?.(avatar)
}

function avatarSaved() {
  avatarMessage.value = avatarChild.value
    ? `${avatarChild.value.nickname || '儿童档案'}的头像已保存在当前浏览器。`
    : '头像已保存在当前浏览器。'
  avatarTarget.value = null
}

const sectionInfo = {
  overview: ['个人中心首页', '记录阅读足迹，陪伴孩子在故事中发现更大的世界。'],
  profile: ['个人资料', '查看家长信息与登录账号，安心管理家庭阅读空间。'],
  children: ['儿童档案管理', '管理孩子的阅读信息、兴趣与阅读目标，并设置芽芽智能共读的授权。'],
  shelf: ['我的书架', '把读过的故事和想读的绘本收在一起。'],
  growth: ['成长记录', '回顾家庭的阅读足迹，见证孩子在阅读中的点滴成长。'],
  plan: ['阅读计划', '设定适合孩子的阅读目标，把共读写进每周的日程。'],
}
const shelfFilters = [
  ['all', '全部', 'grid'],
  ['started', '已开始', 'play'],
  ['finished', '已完成', 'check'],
  ['favorites', '收藏', 'heart'],
]
const weekLabels = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const activeProfile = computed(() => {
  if (props.activeProfileId === null) return props.profiles[0] || null
  return props.profiles.find((profile) => profile.childProfileId === props.activeProfileId) || null
})
const planKey = computed(() => readingProfileKey(props.auth.accountId, activeProfile.value?.childProfileId))
const accountTime = ref(new Date())
const planProgress = useReadingPlanProgress(planKey, true, accountTime)
watch([planKey, () => activeProfile.value?.preferredMinutes], ([key, minutes]) => {
  Object.assign(plan, { topics: '' }, readPlan(key, minutes))
  planMessage.value = ''
  planError.value = false
}, { immediate: true })
const profileAction = computed(() => props.profiles.length ? '选择儿童档案' : '添加儿童档案')
const sectionLabel = computed(() => accountSections.find(([key]) => key === props.section)?.[1])
const booksByVersion = computed(() => new Map(props.books.filter(book => book.source !== 'preview').map(book => [book.storyVersionId, book])))
const recentSessions = computed(() => props.sessions.slice(0, 3))
const favoritesKey = computed(() => props.auth.accountId ? `zhiya.accountFavorites.${props.auth.accountId}` : null)
const restoredFavorites = reactive(new Map())
const loadedBooks = computed(() => {
  const books = new Map(props.recommendations.map(({ book }) => [book.storyVersionId, book]))
  for (const [id, book] of booksByVersion.value) books.set(id, book)
  return books
})
watch(favoritesKey, key => {
  restoredFavorites.clear()
  favoritesError.value = ''
  try {
    const ids = key ? JSON.parse(localStorage.getItem(key)) : null
    favorites.value = Array.isArray(ids) ? ids.filter(Number.isSafeInteger) : []
  } catch {
    favorites.value = []
  }
}, { immediate: true })

const viewingFavorites = computed(() => props.section === 'shelf' && shelfFilter.value === 'favorites')
watch([viewingFavorites, favorites, loadedBooks], async ([visible, ids, books], _, onCleanup) => {
  if (!visible) return
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  for (const id of ids) {
    if (books.has(id) || restoredFavorites.has(id)) continue
    try {
      const version = await getStoryVersion(id, { signal: controller.signal })
      if (controller.signal.aborted) return
      restoredFavorites.set(id, mapApiBook(version))
    } catch {
      if (controller.signal.aborted) return
      // Keep the saved ID available to open or remove even if its detail is unavailable.
    }
  }
})

const shelfGroups = computed(() => {
  const order = (a, b) => a.title.localeCompare(b.title, 'zh-CN')
  const query = shelfQuery.value.trim().toLowerCase()
  const matches = row => row.title.toLowerCase().includes(query)
  const makeRow = (book, session = null) => ({ book, session, title: book?.title || sessionTitle(session) })
  const matchingSessions = props.sessions.map(session => makeRow(booksByVersion.value.get(session.storyVersionId), session)).filter(matches)
  const started = matchingSessions.filter(({ session }) => ['IN_PROGRESS', 'INTERRUPTED'].includes(session.status))
  const resumable = started.filter(({ session }) => isResumable(session))
  const recent = matchingSessions.slice(0, 3)
  const otherResumable = resumable.filter(row => !recent.includes(row))
  const finished = matchingSessions.filter(({ session }) => session.status === 'FINISHED')
  const catalogue = [...booksByVersion.value.values()].map(book => makeRow(book)).filter(matches)
  const recommended = props.recommendations.map(({ book }) => makeRow(book)).filter(matches)
  const group = (title, icon, rows) => ({ title, icon, rows: shelfOrder.value === 'title' ? [...rows].sort(order) : rows })
  if (shelfFilter.value === 'started') return [group('继续阅读', 'play', started)]
  if (shelfFilter.value === 'finished') return [group('已完成', 'check', finished)]
  if (shelfFilter.value === 'favorites') {
    const rows = favorites.value.map(id => makeRow(loadedBooks.value.get(id) || restoredFavorites.get(id)
      || { storyVersionId: id, source: 'api', title: `绘本期号 ${id}` }))
    return [group('本机收藏', 'heart', rows.filter(matches))]
  }
  if (query) return [group('匹配的阅读记录', 'book', matchingSessions), group('匹配的绘本', 'grid', catalogue)]
  return [
    group('最近阅读', 'book', recent),
    group('继续阅读', 'play', (otherResumable.length ? otherResumable : resumable).slice(0, 3)),
    group('推荐绘本', 'spark', recommended.slice(0, 4)),
    group('可访问绘本', 'grid', catalogue),
  ]
})

const finishedSessions = computed(() => props.sessions.filter(session => session.status === 'FINISHED'))
const savedAccount = computed(() => {
  const account = props.auth.account
  if (/^\+?\d{11,15}$/.test(account || '')) return `${account.slice(0, 3)}••••${account.slice(-4)}`
  if (account?.includes('@')) {
    const [name, domain] = account.split('@')
    return `${name.slice(0, 1)}•••@${domain}`
  }
  return account || '暂未读取'
})
const weekProgress = computed(() => plan.weekly > 0 ? Math.min(100, Math.round(planProgress.value.weekly / plan.weekly * 100)) : 0)
const weekDate = new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric' })
const stats = computed(() => {
  if (props.section === 'growth') return [
    ['共读会话', growthValue('allSessions'), 'chat', '次'],
    ['完成会话', growthValue('finished'), 'checkCircle', '次'],
    ['已读绘本', growthValue('read'), 'book', '本'],
    ['累计浏览页面', growthValue('pages'), 'layers', '页'],
  ]
  if (props.section === 'plan') return [
    ['今日阅读分钟', `${planProgress.value.minutes}/${plan.minutes}`, 'clock', '分钟'],
    ['今日读完绘本', `${planProgress.value.books}/${plan.books}`, 'book', '本'],
    ['本周阅读天数', `${planProgress.value.weekly}/${plan.weekly}`, 'target', '天'],
  ]
  return [
    ['完成亲子共读会话', growthValue('parentFinished'), 'chat'],
    ['访问绘本', growthValue('read'), 'book'],
    ['浏览页面', growthValue('pages'), 'layers'],
    ['当前档案', activeProfile.value ? '已选择' : profileAction.value, 'user'],
  ]
})
const unlistedDeleteIds = computed(() => [...(props.pendingDeletionChecks.session || [])].filter(
  id => !props.sessions.some(session => session.readingSessionId === id),
))
const profileDeletePending = computed(() => deleteBusy.value || props.pendingDeletionChecks.profile?.has(form.childProfileId))
watch(() => props.profiles, profiles => {
  if (editing.value && form.childProfileId !== null && !profiles.some(p => p.childProfileId === form.childProfileId)) {
    editing.value = false
    saveError.value = ''
    Object.assign(form, emptyProfile)
  }
})
const sessionStatusLabels = {
  CREATED: '未开始',
  IN_PROGRESS: '阅读中',
  FINISHED: '已完成',
  INTERRUPTED: '已中断',
}
const sessionStatusIcons = { CREATED: 'clock', IN_PROGRESS: 'play', FINISHED: 'check', INTERRUPTED: 'pause' }
const recordTimeFormat = new Intl.DateTimeFormat('sv-SE', {
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})
const statusCounts = computed(() => Object.entries(sessionStatusLabels).map(([status, label]) => {
  const count = props.sessions.filter(session => session.status === status).length
  return { status, label, count, percent: props.sessions.length ? Math.round(count * 1000 / props.sessions.length) / 10 : 0 }
}))

function recordTime(session) {
  const value = session.startedAt || session.createdAt
  return value && Number.isFinite(Date.parse(value)) ? value : null
}

const growthRows = computed(() => props.sessions.map(session => {
  const date = recordTime(session)
  return {
    session, date, timeLabel: date ? recordTimeFormat.format(new Date(date)) : '—',
    title: sessionTitle(session), cover: sessionCover(session), pages: countReadPages(session),
  }
}))

const sortedGrowthRows = computed(() => [...growthRows.value].sort((a, b) => {
  if (!a.date || !b.date) return Number(Boolean(b.date)) - Number(Boolean(a.date))
  const elapsed = Date.parse(a.date) - Date.parse(b.date)
  return oldestFirst.value ? elapsed : -elapsed
}))

const growthHighlights = computed(() => {
  const byVersion = new Map()
  const byHour = new Map()
  const today = accountTime.value
  const firstDay = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 6)
  let recentFinished = 0
  let datedCompletions = 0
  for (const { session, date, pages, title, cover } of growthRows.value) {
    if (session.status === 'FINISHED' && Number.isFinite(Date.parse(session.endedAt))) {
      const ended = Date.parse(session.endedAt)
      datedCompletions += 1
      if (ended >= firstDay.getTime() && ended <= Date.now()) recentFinished += 1
    }
    if (!pages) continue
    const id = session.storyVersionId
    const book = byVersion.get(id) || { id, title, cover, count: 0 }
    book.count += 1
    byVersion.set(id, book)
    if (date && session.startedAt) {
      const hour = Math.floor(new Date(date).getHours() / 2) * 2
      byHour.set(hour, (byHour.get(hour) || 0) + 1)
    }
  }
  const books = [...byVersion.values()].sort((a, b) => b.count - a.count).slice(0, 3)
  const [peak] = [...byHour].sort((a, b) => b[1] - a[1] || a[0] - b[0])
  const topics = [...new Set(books.flatMap(book => booksByVersion.value.get(book.id)?.topics || []))].slice(0, 3)
  const hour = n => String(n).padStart(2, '0') + ':00'
  return { books, topics, recentFinished: datedCompletions === finishedSessions.value.length ? recentFinished : null,
    readingHours: peak?.[1] > 1 ? `${hour(peak[0])} – ${hour(peak[0] + 2)}` : '' }
})

function growthValue(metric) {
  if (props.loading) return '读取中'
  if (props.sessionsError || !props.totalsLoaded) return '待更新'
  if (metric === 'allSessions') return props.sessions.length
  if (metric === 'finished') return finishedSessions.value.length
  if (metric === 'parentFinished') return finishedSessions.value.filter(session => session.mode === 'PARENT_CHILD').length
  return props.totals[metric] ?? 0
}

function toggleFavorite(book) {
  if (!favoritesKey.value) return
  const id = book.storyVersionId
  const next = favorites.value.includes(id) ? favorites.value.filter(value => value !== id) : [...favorites.value, id]
  try {
    localStorage.setItem(favoritesKey.value, JSON.stringify(next))
    favorites.value = next
    favoritesError.value = ''
  } catch {
    favoritesError.value = '无法更新收藏，请检查浏览器的本地存储权限。'
  }
}

function openNew() {
  if (saving.value) return
  saveError.value = ''
  focusProfileGoal.value = false
  Object.assign(form, emptyProfile)
  editing.value = true
}

function openEdit(profile, focusGoal = false) {
  if (saving.value) return
  saveError.value = ''
  focusProfileGoal.value = focusGoal
  Object.assign(form, {
    childProfileId: profile.childProfileId,
    nickname: profile.nickname || '',
    ageBand: profile.ageBand,
    interests: (profile.interests || []).join('、'),
    preferredMinutes: profile.preferredMinutes,
  })
  editing.value = true
}

async function saveProfile() {
  if (saving.value || profileDeletePending.value) return
  saveError.value = ''
  saving.value = true
  const payload = {
    nickname: form.nickname || null,
    ageBand: form.ageBand,
    interests: form.interests.split(/[、,，]/).map((item) => item.trim()).filter(Boolean),
    preferredMinutes: Number(form.preferredMinutes),
  }
  try {
    await props.saveProfileAction({ id: form.childProfileId, payload })
    editing.value = false
  } catch (error) {
    saveError.value = describeApiError(error)
  } finally {
    saving.value = false
  }
}

function savePlan() {
  if (!planKey.value) return
  planError.value = !storePlan(planKey.value, plan)
  planMessage.value = !planError.value
    ? '计划已保存，首页已使用新的阅读目标。'
    : '未能保存，请检查目标范围和浏览器存储。'
}

function resetPlan() {
  Object.assign(plan, defaultPlan(activeProfile.value?.preferredMinutes), { topics: '' })
  planError.value = false
  planMessage.value = '已恢复默认目标，保存计划后生效。'
}

function sessionTitle(session) {
  return booksByVersion.value.get(session.storyVersionId)?.title || `绘本期号 ${session.storyVersionId}`
}
function sessionCover(session) {
  return booksByVersion.value.get(session.storyVersionId)?.cover || '/assets/image-placeholder.svg'
}

function openSession(session) {
  emit('navigate', `reader/${session.readingSessionId}`)
}

function isResumable(session) {
  return ['CREATED', 'IN_PROGRESS'].includes(session.status) && session.mode === 'PARENT_CHILD'
}

function sessionRecordLabel(session) {
  return `阅读记录 #${session.readingSessionId}`
}

function askDeleteProfile(profile) {
  deleteError.value = ''
  deleteTarget.value = {
    type: 'profile',
    id: profile.childProfileId,
    needsCheck: props.pendingDeletionChecks.profile?.has(profile.childProfileId),
    title: `${profile.nickname || '未命名宝贝'}（档案 #${profile.childProfileId}）`,
  }
}

function askDeleteSession(session) {
  deleteError.value = ''
  deleteTarget.value = {
    type: 'session',
    id: session.readingSessionId,
    needsCheck: props.pendingDeletionChecks.session?.has(session.readingSessionId),
    title: session.storyVersionId ? `${sessionTitle(session)}（${sessionRecordLabel(session)}）` : sessionRecordLabel(session),
  }
}

async function confirmDelete() {
  const target = deleteTarget.value
  if (!target || deleteBusy.value) return
  deleteBusy.value = true
  deleteError.value = ''
  try {
    if (!target.needsCheck) {
      const remove = target.type === 'profile' ? props.deleteProfileAction : props.deleteSessionAction
      const result = target.confirmedUnlisted ? await remove(target.id, true) : await remove(target.id)
      if (result !== 'unconfirmed') {
        if (result) {
          deleteTarget.value = null
          historyRefresh.value++
        }
        return
      }
      target.needsCheck = true
      target.confirmedUnlisted = false
    }
    const result = await props.checkDeletionAction(target.type, target.id)
    if (result === 'absent') {
      deleteTarget.value = null
      historyRefresh.value++
    } else if (result === 'present') {
      target.needsCheck = false
      deleteError.value = '已核对，目标仍在列表中。如需删除，请再次确认。'
    } else if (result === 'unlisted') {
      target.needsCheck = false
      target.confirmedUnlisted = true
      deleteError.value = '已核对，这条记录仍保存在当前账号，但未显示在阅读历史中。如需删除，请再次确认。'
    } else {
      deleteError.value = '删除结果尚未确认，请重新核对。'
    }
  } catch (error) {
    deleteError.value = describeApiError(error)
  } finally {
    deleteBusy.value = false
  }
}
</script>

<template>
  <main class="account-page family-space page-width" :data-account-section="section">
    <div class="account-layout">
      <aside class="account-sidebar">
        <a v-if="mobileEntry" class="family-mobile-return" href="/mobile.html#profile">返回移动阅读端</a>
        <div class="account-person">
          <ProfileAvatar class="account-avatar" :avatar="guardianAvatar" :nickname="auth.nickname" />
          <div>
            <strong>{{ auth.nickname || '知芽家长' }}</strong>
            <small v-if="auth.accountId">账号 ID {{ auth.accountId }}</small>
            <small v-if="auth.account">{{ savedAccount }}</small>
          </div>
        </div>
        <label v-if="profiles.length" class="child-switch" :class="{ 'child-switch--avatar': activeProfile }">
          <span class="sr-only">切换当前儿童档案</span>
          <ProfileAvatar v-if="activeProfile" class="family-switch-avatar" kind="child"
                         :avatar="childAvatars[activeProfile.childProfileId]" :nickname="activeProfile.nickname || '芽'" />
          <select :value="activeProfile?.childProfileId || ''" @change="emit('select-profile', Number($event.target.value))">
            <option value="" disabled>选择儿童档案</option>
            <option v-for="profile in profiles" :key="profile.childProfileId" :value="profile.childProfileId">
              {{ profile.nickname || '宝贝' }} · {{ ageLabels[profile.ageBand] || '年龄段暂缺' }}
            </option>
          </select>
          <AccountIcon name="down" />
        </label>
        <button v-else class="child-switch child-switch-empty" type="button" :disabled="profilesLoading" @click="emit('navigate', 'account/children')">
          {{ profilesLoading ? '正在读取档案…' : profileAction }} <AccountIcon name="chevron" />
        </button>
        <nav class="account-nav" aria-label="个人中心功能">
          <button v-for="[key, label, icon] in accountSections" :key="key" class="account-nav-button" type="button"
                  :class="{ active: section === key }" :aria-current="section === key ? 'page' : undefined"
                  @click="emit('navigate', 'account/' + key)">
            <AccountIcon class="account-nav-icon" :name="icon" />{{ label }}
          </button>
        </nav>
        <div v-if="!['growth', 'children'].includes(section)" class="account-side-note">
          <AccountIcon name="sprout" />
          <p>真实账号、档案与阅读会话由后端提供。<br>收藏和计划暂存于本地。</p>
        </div>
      </aside>

      <section class="account-content" :aria-label="sectionLabel || '个人中心首页'">
        <section class="account-hero" :class="{
          'account-hero--overview': section === 'overview',
          'account-hero--books': ['growth', 'children'].includes(section),
        }">
          <div class="account-hero-copy">
            <p v-if="section === 'overview'" class="family-eyebrow"><AccountIcon name="spark" />欢迎回来，今天也来陪孩子读一本好绘本吧！</p>
            <div v-else-if="!['growth', 'children'].includes(section)" class="family-breadcrumb">
              <button class="text-button" type="button" @click="emit('navigate', 'account/overview')"><AccountIcon name="home" />个人中心</button>
              <span aria-hidden="true">/</span><span>{{ sectionLabel }}</span>
            </div>
            <h1>{{ section === 'overview' ? (activeProfile?.nickname || '孩子') + '的阅读空间' : sectionInfo[section]?.[0] }}</h1>
            <p class="family-hero-description">{{ sectionInfo[section]?.[1] }}</p>
            <div v-if="section === 'overview'" class="family-hero-actions">
              <button class="primary" type="button" @click="emit('navigate', 'account/children')">管理儿童档案 <AccountIcon name="chevron" /></button>
              <span v-if="activeProfile" class="family-current">
                <ProfileAvatar class="family-mini-avatar" kind="child" :avatar="childAvatars[activeProfile.childProfileId]" :nickname="activeProfile.nickname || '芽'" />
                {{ ageLabels[activeProfile.ageBand] || '年龄段暂缺' }}
              </span>
            </div>
            <span v-else-if="section === 'shelf' && activeProfile" class="family-chip family-hero-chip">{{ activeProfile.nickname || '宝贝' }} · {{ ageLabels[activeProfile.ageBand] || '年龄段暂缺' }}</span>
          </div>
        </section>

        <div v-if="profilesError" class="account-data-error" role="alert">
          <span>{{ profilesError }}</span>
          <button class="secondary" type="button" :disabled="profilesLoading" @click="reloadAccountDataAction">
            {{ profilesLoading ? '正在重新读取…' : '重新读取家长资料' }}
          </button>
        </div>
        <div v-if="sessionsError" class="account-data-error" role="alert">
          <span>阅读记录暂未更新。{{ sessionsError }}</span>
          <button class="secondary" type="button" :disabled="loading" @click="emit('reload-sessions')">重新读取阅读记录</button>
        </div>

        <div v-if="['overview', 'plan'].includes(section)" class="stats-grid" :class="{ 'stats-grid--three': section === 'plan' }">
          <article v-for="[label, value, icon, unit] in stats" :key="label" class="stat-card">
            <span class="family-icon-badge"><AccountIcon :name="icon" /></span>
            <div><span>{{ label }}</span><div class="family-stat-value"><strong>{{ value }}</strong><small v-if="unit && !['读取中', '待更新'].includes(value)">{{ unit }}</small></div></div>
            <div v-if="section === 'plan' && icon === 'target'" class="family-meter-label">
              <progress :value="weekProgress" max="100" aria-label="本周阅读目标完成度" /><span>{{ weekProgress }}%</span>
            </div>
          </article>
        </div>
        <p v-if="moreSessions && section === 'overview'" class="family-helper">统计截至已加载的阅读记录。</p>

        <template v-if="section === 'children'">
          <div class="family-profile-heading">
            <h2><AccountIcon name="book" />我的儿童档案 <small v-if="!profilesLoading && !profilesError">（{{ profiles.length }} 个）</small></h2>
            <button class="primary" type="button" :disabled="!auth.authenticated || profilesLoading || Boolean(profilesError)" @click="openNew">
              <AccountIcon name="plus" />新增档案
            </button>
          </div>
          <p v-if="avatarMessage" class="family-avatar-message" role="status">{{ avatarMessage }}</p>
          <p v-if="profilesLoading && !profiles.length" class="account-card" role="status">正在读取儿童档案…</p>
          <div v-else-if="profiles.length" class="child-grid">
            <article v-for="(profile, index) in profiles" :key="profile.childProfileId" class="account-card child-card"
                     :class="{ active: profile.childProfileId === activeProfile?.childProfileId }">
              <span v-if="profile.childProfileId === activeProfile?.childProfileId" class="family-active-ribbon"><AccountIcon name="check" /> 当前使用中</span>
              <div class="family-child-identity">
                <ProfileAvatar class="child-avatar" kind="child" :data-tone="index % 3"
                               :avatar="childAvatars[profile.childProfileId]" :nickname="profile.nickname || '芽'" />
                <div><h2>{{ profile.nickname || '未命名宝贝' }}</h2>
                  <span class="family-chip">{{ ageLabels[profile.ageBand] || '年龄段暂缺' }}</span>
                  <small>档案编号 · #{{ profile.childProfileId }}</small></div>
              </div>
              <div class="family-child-preferences">
                <div>
                  <h3><AccountIcon name="book" />阅读兴趣</h3>
                  <div v-if="profile.interests?.length" class="family-chips">
                    <span v-for="(interest, i) in profile.interests" :key="i" class="family-chip">{{ interest }}</span>
                  </div>
                  <p v-else>尚未填写阅读兴趣</p>
                </div>
                <button class="family-child-goal" type="button" :disabled="saving" @click="openEdit(profile, true)">
                  <AccountIcon name="target" />
                  <span><strong>每日阅读目标</strong>
                    <span v-if="profile.preferredMinutes"><b>{{ profile.preferredMinutes }}</b> 分钟 / 天</span>
                    <span v-else>尚未填写</span>
                  </span>
                  <AccountIcon name="chevron" />
                </button>
              </div>
              <YayaConsentPanel v-if="auth.authenticated" :key="auth.accountId + '-' + profile.childProfileId" :profile-id="profile.childProfileId" compact />
              <div class="card-actions">
                <button class="secondary" type="button" :disabled="saving" @click="openEdit(profile)"><AccountIcon name="edit" />编辑档案</button>
                <button v-if="saveChildAvatarAction" class="secondary" type="button" aria-haspopup="dialog"
                        :aria-label="'为' + (profile.nickname || '档案 #' + profile.childProfileId) + '更换头像'"
                        :disabled="deleteBusy || !!pendingDeletionChecks.profile?.has(profile.childProfileId)"
                        @click="openAvatarEditor(profile.childProfileId)"><AccountIcon name="image" />换头像</button>
                <button v-if="profile.childProfileId !== activeProfile?.childProfileId" class="primary" type="button"
                        @click="emit('select-profile', profile.childProfileId)"><AccountIcon name="switch" />切换使用</button>
                <button class="danger" type="button" :disabled="deleteBusy || (saving && form.childProfileId === profile.childProfileId)" @click="askDeleteProfile(profile)"><AccountIcon name="trash" />删除档案</button>
              </div>
            </article>
          </div>
          <div v-else-if="!profilesError" class="account-card family-empty">
            <AccountIcon name="users" /><h2>还没有儿童档案</h2><p>添加一个档案，就可以记录孩子的阅读进度。</p>
          </div>
          <aside class="account-card family-profile-note">
            <h2><AccountIcon name="info" />儿童档案有什么用？</h2>
            <p>记录每个孩子的年龄、阅读兴趣与每日目标，并分别管理芽芽智能共读授权。知芽会根据档案推荐适合孩子的绘本。</p>
          </aside>
        </template>

        <template v-else-if="section === 'growth'">
          <ReadingHistoryGroups v-if="auth.authenticated" :key="auth.accountId" :profiles="profiles"
            :active-profile-id="activeProfileId" :refresh-key="historyRefresh" @open="openSession" />
          <details class="account-card">
            <summary>逐条管理家庭阅读记录与查看已加载记录的统计</summary>
            <div class="stats-grid">
              <article v-for="[label, value, icon, unit] in stats" :key="label" class="stat-card">
                <AccountIcon :name="icon" /><div>{{ label }} <strong>{{ value }}</strong> {{ unit }}</div>
              </article>
            </div>
          <div v-if="totalsLoaded && !sessionsError && sessions.length" class="family-growth-panels">
            <section class="account-card family-growth-highlight">
              <div class="account-card-head"><h2><AccountIcon name="star" />阅读亮点</h2></div>
              <ul>
                <li v-if="growthHighlights.recentFinished !== null">近 7 天完成 <strong>{{ growthHighlights.recentFinished }}</strong> 次阅读。</li>
                <li v-else>已完成 <strong>{{ finishedSessions.length }}</strong> 次阅读。</li>
                <li v-if="growthHighlights.readingHours">最常阅读的时间段是 <strong>{{ growthHighlights.readingHours }}</strong>。</li>
                <li v-else>已浏览 <strong>{{ totals.pages || 0 }}</strong> 页绘本。</li>
                <li v-if="growthHighlights.topics.length">常读绘本的主题包括{{ growthHighlights.topics.join('、') }}。</li>
              </ul>
            </section>
            <section class="account-card">
              <div class="account-card-head"><h2><AccountIcon name="bars" />会话分布</h2></div>
              <ul class="family-bars">
                <li v-for="{ status, label, count, percent } in statusCounts" :key="status" :data-reading-status="status">
                  <span>{{ label }}</span><progress :max="sessions.length" :value="count" :aria-label="label" />
                  <span>{{ count }} 次</span><span>{{ percent }}%</span>
                </li>
              </ul>
            </section>
            <section class="account-card">
              <div class="account-card-head"><h2><AccountIcon name="book" />常读绘本</h2></div>
              <ol v-if="growthHighlights.books.length" class="family-ranked-books">
                <li v-for="({ id, title, cover, count }, index) in growthHighlights.books" :key="id">
                  <span class="family-book-rank">{{ index + 1 }}</span>
                  <img :src="cover" alt="" loading="lazy">
                  <div><strong>{{ title }}</strong><progress :max="growthHighlights.books[0].count" :value="count" :aria-label="title" /></div>
                  <span><strong>{{ count }}</strong> 次</span>
                </li>
              </ol>
              <p v-else class="family-helper">开始翻页后，这里会显示阅读过的绘本。</p>
            </section>
          </div>
          <section class="account-card family-growth-history">
            <div class="account-card-head">
              <h2><AccountIcon name="calendar" />阅读足迹</h2>
              <p v-if="sessions.length" class="family-history-note"><AccountIcon name="info" />统计基于当前已加载的阅读记录。</p>
            </div>
            <p v-if="loading && !sessions.length" class="family-helper" role="status">正在读取阅读记录…</p>
            <div v-else-if="sessions.length" class="family-history-scroll" tabindex="0" role="region" aria-label="阅读足迹表格">
              <table class="family-history-table">
                <thead><tr>
                  <th scope="col" :aria-sort="oldestFirst ? 'ascending' : 'descending'">
                    <button type="button" class="family-sort-time" @click="oldestFirst = !oldestFirst">
                      阅读时间 <AccountIcon name="arrowDown" :class="{ 'is-ascending': oldestFirst }" />
                    </button>
                  </th>
                  <th scope="col">绘本信息</th><th scope="col">会话编号</th><th scope="col">阅读页数</th><th scope="col">会话状态</th><th scope="col">操作</th>
                </tr></thead>
                <tbody><tr v-for="{ session, date, timeLabel, title, cover, pages } in sortedGrowthRows" :key="session.readingSessionId">
                  <td><time v-if="date" :datetime="date" :title="session.startedAt ? undefined : '会话创建时间'">{{ timeLabel }}</time><span v-else aria-label="时间暂缺">—</span></td>
                  <td><div class="family-history-book"><img :src="cover" alt="" loading="lazy"><strong>{{ title }}</strong></div></td>
                  <td>#{{ session.readingSessionId }}</td>
                  <td>{{ pages }} 页</td>
                  <td><span class="family-chip" :data-reading-status="session.status"><AccountIcon :name="sessionStatusIcons[session.status] || 'info'" />{{ sessionStatusLabels[session.status] || '状态待确认' }}</span></td>
                  <td><div class="family-history-actions">
                    <button v-if="session.status === 'FINISHED'" class="secondary" type="button" @click="openSession(session)">查看小结</button>
                    <button class="danger" type="button" :aria-label="`删除记录 #${session.readingSessionId}`" :disabled="deleteBusy" @click="askDeleteSession(session)">删除记录</button>
                  </div></td>
                </tr></tbody>
              </table>
            </div>
            <div v-else-if="totalsLoaded && !sessionsError && !unlistedDeleteIds.length" class="family-empty">
              <AccountIcon name="book" /><h3>还没有真实阅读记录</h3><p>一起打开一本绘本，留下第一条阅读足迹。</p>
              <button class="primary" type="button" @click="emit('navigate', 'library')">去绘本馆</button>
            </div>
            <button v-if="moreSessions" class="secondary family-load-more" type="button" :disabled="loading" @click="emit('more-sessions')">{{ loading ? '正在加载…' : '加载更多阅读记录' }}</button>
            <div v-for="id in unlistedDeleteIds" :key="id" class="account-data-error">
              <span>阅读记录 #{{ id }} · 删除结果待确认</span>
              <button class="secondary" type="button" :disabled="deleteBusy" @click="askDeleteSession({ readingSessionId: id })">核对删除结果</button>
            </div>
          </section>
          </details>
        </template>

        <template v-else-if="section === 'shelf'">
          <div class="family-shelf-toolbar">
            <div class="family-filter-list" role="group" aria-label="筛选我的书架">
              <button v-for="[key, label, icon] in shelfFilters" :key="key" :class="shelfFilter === key ? 'primary' : 'secondary'"
                      :aria-pressed="shelfFilter === key" type="button" @click="shelfFilter = key"><AccountIcon :name="icon" />{{ label }}</button>
            </div>
            <label class="family-search">
              <AccountIcon name="search" /><span class="sr-only">搜索我的绘本</span>
              <input v-model="shelfQuery" type="search" placeholder="搜索已加载的绘本">
            </label>
            <label class="family-order"><span class="sr-only">绘本排序</span>
              <select v-model="shelfOrder"><option value="recent">默认顺序</option><option value="title">按书名排序</option></select>
            </label>
          </div>
          <p v-if="favoritesError" class="account-data-error" role="alert">{{ favoritesError }}</p>
          <p v-if="shelfFilter === 'favorites'" class="family-helper">收藏保存在当前浏览器，随账号在本机使用。</p>
          <div v-if="booksError" class="account-data-error" role="alert">
            <span>绘本暂未更新。{{ booksError }}</span>
            <button class="secondary" type="button" :disabled="booksLoading" @click="emit('reload-books')">重新读取绘本</button>
          </div>
          <section v-for="group in shelfGroups" :key="group.title" class="account-card family-shelf-section"
                   :class="{ 'family-shelf-section--recommendations': group.title === '推荐绘本' }">
            <div class="account-card-head">
              <h2><AccountIcon :name="group.icon" />{{ group.title }}</h2>
              <button v-if="group.title === '最近阅读' && sessions.length" class="text-button" type="button" @click="emit('navigate', 'account/growth')">查看全部 <AccountIcon name="chevron" /></button>
              <button v-if="group.title === '继续阅读' && shelfFilter === 'all' && group.rows.length" class="text-button" type="button" @click="shelfFilter = 'started'">查看全部 <AccountIcon name="chevron" /></button>
            </div>
            <div v-if="group.rows.length" class="shelf-grid">
              <AccountReadingCard v-for="{ book, session, title } in group.rows" :key="session ? 'session-' + session.readingSessionId : book.storyVersionId"
                                  :book="book" :session="session" :title="title" :status-label="session && sessionStatusLabels[session.status]"
                                  :action="session ? (isResumable(session) ? '继续阅读' : session.status === 'FINISHED' ? '查看小结' : book ? '查看详情' : undefined) : '查看详情'"
                                  :favorite="favorites.includes(book?.storyVersionId)" :can-favorite="Boolean(favoritesKey)"
                                  @favorite="toggleFavorite" @open="session && (isResumable(session) || session.status === 'FINISHED') ? openSession(session) : emit('detail', book)" />
            </div>
            <div v-else-if="group.title === '推荐绘本' && recommendationsError" class="account-data-error" role="alert">
              <span>推荐暂未更新。{{ recommendationsError }}</span>
              <button class="secondary" type="button" :disabled="recommendationsLoading" @click="emit('reload-recommendations')">重试推荐</button>
            </div>
            <p v-else-if="loading || booksLoading || (group.title === '推荐绘本' && recommendationsLoading)" class="family-helper" role="status">正在读取…</p>
            <p v-else class="family-helper">{{ shelfQuery ? '暂无匹配结果。' : group.title === '推荐绘本' && !activeProfile ? '选择儿童档案后查看绘本推荐。' : '这里还没有绘本。' }}</p>
          </section>
          <div v-if="moreSessions || moreBooks" class="family-action-row">
            <button v-if="moreSessions" class="secondary" type="button" :disabled="loading" @click="emit('more-sessions')">{{ loading ? '正在加载…' : '加载更多阅读记录' }}</button>
            <button v-if="moreBooks" class="secondary" type="button" :disabled="booksLoading" @click="emit('more-books')">{{ booksLoading ? '正在加载…' : '加载更多绘本' }}</button>
          </div>
        </template>

        <template v-else-if="section === 'plan'">
          <p v-if="!planKey && !profilesError" class="family-helper">{{ profilesLoading ? '正在读取儿童档案…' : '选择儿童档案后，就可以保存专属阅读计划。' }}</p>
          <form class="account-card plan-form" id="family-reading-plan" @submit.prevent="savePlan">
            <div class="account-card-head"><h2><AccountIcon name="target" />我的阅读计划</h2></div>
            <div class="family-plan-fields">
              <label class="form-field"><span><AccountIcon name="clock" />每天阅读时长</span><input v-model.number="plan.minutes" type="number" min="1" max="60" required><small>1–60 分钟 / 天</small></label>
              <label class="form-field"><span><AccountIcon name="book" />每日绘本数量</span><input v-model.number="plan.books" type="number" min="1" max="5" required><small>1–5 本 / 天</small></label>
              <label class="form-field"><span><AccountIcon name="calendar" />每周阅读天数</span><input v-model.number="plan.weekly" type="number" min="1" max="7" required><small>1–7 天 / 周</small></label>
              <label class="form-field"><span><AccountIcon name="layers" />偏好主题</span><textarea v-model.trim="plan.topics" rows="1" maxlength="120" placeholder="例如：动物、自然"></textarea><small>记录想一起探索的主题</small></label>
            </div>
          </form>
          <section class="account-card">
            <div class="account-card-head"><div><h2><AccountIcon name="calendar" />本周阅读安排</h2><p>周一开始按目标安排，已阅读以本机记录为准。</p></div>
              <span class="family-chip">{{ weekDate.format(planProgress.week[0].date) }} – {{ weekDate.format(planProgress.week[6].date) }}</span>
            </div>
            <ul class="family-week">
              <li v-for="(day, index) in planProgress.week" :key="day.key"
                  :class="{ 'did-read': day.read, 'rest-day': !day.read && index >= plan.weekly }" :aria-current="day.today ? 'date' : undefined">
                <strong>{{ weekLabels[index] }}</strong><time :datetime="day.key">{{ weekDate.format(day.date) }}</time>
                <AccountIcon :name="day.read ? 'check' : index >= plan.weekly ? 'sprout' : 'clock'" />
                <span>{{ day.read ? '已阅读' : index >= plan.weekly ? '休息日' : '待阅读' }}</span>
              </li>
            </ul>
          </section>
          <div class="account-card family-plan-footer">
            <p><AccountIcon name="info" />阅读计划与本机阅读进度保存在当前浏览器。更换设备或清除浏览数据后，需重新设置计划。</p>
            <div class="family-action-row">
              <button class="secondary" type="button" @click="resetPlan"><AccountIcon name="reset" />恢复默认</button>
              <button class="primary" type="submit" form="family-reading-plan" :disabled="!planKey"><AccountIcon name="check" />保存计划</button>
            </div>
            <p v-if="planMessage" class="family-plan-message" :class="{ 'form-error': planError }" :role="planError ? 'alert' : 'status'">{{ planMessage }}</p>
          </div>
        </template>

        <template v-else-if="section === 'profile'">
          <div class="family-profile-grid">
            <div class="family-profile-main">
              <section class="account-card profile-form">
                <div class="account-card-head"><div><h2><AccountIcon name="user" />基本信息</h2><p>家长头像和昵称用于标识当前阅读空间。</p></div></div>
                <div class="family-profile-row">
                  <span>家长头像</span>
                  <div class="family-profile-avatar-actions">
                    <ProfileAvatar class="account-avatar" :avatar="guardianAvatar" :nickname="auth.nickname" />
                    <button v-if="saveGuardianAvatarAction" class="secondary" type="button" aria-haspopup="dialog"
                            :disabled="auth.status === 'signing-out'" @click="openAvatarEditor()">
                      <AccountIcon name="edit" />更换头像
                    </button>
                  </div>
                </div>
                <p v-if="avatarMessage" class="family-avatar-message" role="status">{{ avatarMessage }}</p>
                <label class="family-profile-row"><span>家长昵称</span><input :value="auth.nickname" readonly></label>
              </section>
              <section class="account-card profile-form">
                <div class="account-card-head"><div><h2><AccountIcon name="card" />账号信息</h2><p>查看当前登录的家长账号。</p></div></div>
                <div class="family-profile-row"><span>账号 ID</span><strong>{{ auth.accountId || '暂未读取' }}</strong></div>
                <label class="family-profile-row"><span>登录账号</span><input :value="savedAccount" readonly></label>
              </section>
            </div>
            <section class="account-card profile-form family-security">
              <div class="account-card-head"><div><h2><AccountIcon name="shield" />登录与安全</h2><p>在共用设备上阅读后，可以退出当前账号。</p></div></div>
              <button class="danger" type="button" :disabled="auth.status === 'signing-out'" @click="emit('sign-out')">
                <AccountIcon name="logout" />{{ auth.status === 'signing-out' ? '正在退出…' : '退出登录' }}
              </button>
            </section>
          </div>
        </template>

        <section v-else class="account-card family-recent">
          <div class="account-card-head"><h2><AccountIcon name="book" />最近阅读</h2><button class="text-button" type="button" @click="emit('navigate', 'account/growth')">查看全部 <AccountIcon name="chevron" /></button></div>
          <div v-if="recentSessions.length" class="family-reading-timeline">
            <AccountReadingCard v-for="session in recentSessions" :key="session.readingSessionId"
                                :book="booksByVersion.get(session.storyVersionId)" :title="sessionTitle(session)" :session="session"
                                :status-label="sessionStatusLabels[session.status] || '状态待确认'"
                                :action="isResumable(session) ? '继续阅读' : session.status === 'FINISHED' ? '查看小结' : undefined"
                                @open="openSession(session)" />
          </div>
          <p v-else-if="loading || (!totalsLoaded && !sessionsError)" class="family-helper" role="status">正在读取阅读记录…</p>
          <div v-else-if="!sessionsError" class="family-empty"><AccountIcon name="book" /><h3>还没有阅读记录</h3><p>一起打开一本绘本，开始亲子共读。</p>
            <button class="primary" type="button" @click="emit('navigate', 'library')">去绘本馆</button>
          </div>
        </section>
      </section>
    </div>

    <ProfileAvatarDialog v-if="avatarEditorOpen" :key="auth.accountId + '-' + (avatarChild?.childProfileId || 'guardian')"
                         :kind="avatarChild ? 'child' : 'guardian'"
                         :avatar="avatarChild ? childAvatars[avatarChild.childProfileId] : guardianAvatar"
                         :nickname="avatarChild ? (avatarChild.nickname || '儿童档案') : auth.nickname" :save="saveAvatar"
                         @close="avatarTarget = null" @saved="avatarSaved" />
    <div v-if="section === 'children' && editing" class="modal-backdrop" @click.self="!saving && (editing = false)">
      <section v-modal-focus="() => { if (!saving) editing = false }" class="modal-card family-profile-dialog" role="dialog" aria-modal="true" aria-labelledby="edit-child-title">
        <form class="profile-form" @submit.prevent="saveProfile">
          <h2 id="edit-child-title" tabindex="-1" :data-modal-initial-focus="!focusProfileGoal || undefined">{{ form.childProfileId ? '编辑档案' : '新增档案' }}</h2>
          <label class="form-field"><span>昵称</span><input v-model="form.nickname" maxlength="32" :disabled="saving"></label>
          <label class="form-field"><span>年龄段</span>
            <select v-model="form.ageBand" :disabled="saving">
              <option v-for="(label, band) in ageLabels" :key="band" :value="band">{{ label }}</option>
            </select>
          </label>
          <label class="form-field"><span>兴趣</span><input v-model="form.interests" placeholder="用顿号分隔，例如：动物、自然" :disabled="saving"></label>
          <label class="form-field"><span>每日阅读分钟</span><input v-model.number="form.preferredMinutes" type="number" required min="1" max="30" :disabled="saving" :data-modal-initial-focus="focusProfileGoal || undefined"></label>
          <p v-if="saveError" class="form-error" role="alert">{{ saveError }}</p>
          <div class="modal-actions"><button class="secondary" type="button" :disabled="saving" @click="editing = false">取消</button><button class="primary" type="submit" :disabled="saving || profileDeletePending">{{ saving ? '正在保存…' : '保存档案' }}</button></div>
        </form>
      </section>
    </div>

    <div v-if="deleteTarget" class="modal-backdrop" @click.self="!deleteBusy && (deleteTarget = null)">
      <section v-modal-focus="() => { if (!deleteBusy) deleteTarget = null }" class="modal-card confirm-card" role="dialog" aria-modal="true" aria-labelledby="delete-account-item-title">
        <div class="modal-head">
          <div>
            <h2 id="delete-account-item-title">{{ deleteTarget.needsCheck ? '核对删除结果' : (deleteTarget.type === 'profile' ? '确认删除儿童档案？' : '确认删除阅读记录？') }}</h2>
            <p>{{ deleteTarget.title }}{{ deleteTarget.type === 'profile' ? '关联的阅读会话、语音媒体和儿童授权也会一起删除。' : '删除后无法恢复。' }}</p>
          </div>
          <button class="modal-close" type="button" aria-label="关闭" :disabled="deleteBusy" @click="deleteTarget = null">×</button>
        </div>
        <p v-if="deleteError" class="form-error" role="alert">{{ deleteError }}</p>
        <div class="modal-actions">
          <button class="secondary" type="button" :disabled="deleteBusy" @click="deleteTarget = null">{{ deleteTarget.needsCheck ? '关闭' : '保留' }}</button>
          <button v-if="deleteTarget.needsCheck" class="primary" type="button" :disabled="deleteBusy" @click="confirmDelete">{{ deleteBusy ? '正在核对…' : '重新核对删除结果' }}</button>
          <button v-else class="danger" type="button" :disabled="deleteBusy" @click="confirmDelete">{{ deleteBusy ? '正在删除…' : '确认删除' }}</button>
        </div>
      </section>
    </div>
  </main>
</template>

<style src="./AccountPage.css"></style>
