<script setup>
import YayaLoading from '../src/components/YayaLoading.vue'
import ReadingHistoryGroups from '../src/components/ReadingHistoryGroups.vue'
import { computed, defineAsyncComponent, h, nextTick, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { ageLabels } from '../src/data/bookMetadata'
import EmptyState from '../src/components/EmptyState.vue'
import { countReadPages } from '../src/data/readingProgress'
import { accountSections } from '../src/data/accountSections'
import { mobileSignInUrl, parseMobileRoute } from '../src/data/mobileRoute'
import AccountIcon from '../src/components/AccountIcon.vue'
import BrandLogo from '../src/components/BrandLogo.vue'
import FullscreenToggle from '../src/components/FullscreenToggle.vue'
import ProfileAvatar from '../src/components/ProfileAvatar.vue'
import MobileProfilePicker from './components/MobileProfilePicker.vue'
import OnboardingOverlay from '../src/components/onboarding/OnboardingOverlay.vue'
import OnboardingProfileForm from '../src/components/onboarding/OnboardingProfileForm.vue'
import OnboardingWelcome from '../src/components/onboarding/OnboardingWelcome.vue'
import GuideEntry from '../src/components/onboarding/GuideEntry.vue'
import YayaGuideBubble from '../src/components/onboarding/YayaGuideBubble.vue'
import { provideOnboarding } from '../src/composables/useOnboarding'
import { provideFullscreen } from '../src/composables/useFullscreen'
import { childAvatarKey, readProfileAvatar } from '../src/data/profileAvatar'
import YayaConsentPanel from '../src/components/YayaConsentPanel.vue'
import DeviceConsentPanel from '../src/components/DeviceConsentPanel.vue'
import { deviceConsentUiEnabled } from '../src/api/deviceConsents'
import demoBooks from './data/demo-books.json'
import ReaderView from './components/ReaderView.vue'
import ReadingSummary from './components/ReadingSummary.vue'
import BookDetailView from './components/BookDetailView.vue'
import { DemoReadingSessionsApi, DemoVoiceApi } from './api/demo'
import { ReadingSessionsApi } from './api/readingSessions'
import { VoiceApi } from './api/voice'
import { ApiError, readCookie, requestJson } from './api/client'
import { LiveBooksApi } from './api/liveBooks'

const MobileWorkshop = defineAsyncComponent({
  loader: () => import('./components/MobileWorkshop.vue'),
  loadingComponent: { render: () => h(YayaLoading, { mode: 'overlay', label: '正在打开创作工坊…' }) },
  errorComponent: { render: () => h('p', { role: 'alert' }, '创作工坊加载失败，请刷新重试。') },
})

const STORAGE_KEY = 'zhiya_vue_demo_reading_records'
const SHELF_KEY = 'zhiya_vue_private_shelf'
const FAVORITE_KEY = 'zhiya_vue_favorites'
const RECENT_KEY = 'zhiya_vue_recent_books'
const configuredAssetBase = import.meta.env.VITE_ASSET_BASE || import.meta.env.BASE_URL
const assetBase = configuredAssetBase.endsWith('/') ? configuredAssetBase : `${configuredAssetBase}/`
const resolveAsset = (value) => value?.startsWith('/') ? `${assetBase}${value.slice(1)}` : value
const placeholder = resolveAsset('/assets/image-placeholder.svg')
const books = demoBooks.books.map((book) => ({
  ...book,
  cover: resolveAsset(book.cover),
  pages: book.pages.map((page) => ({ ...page, image: resolveAsset(page.image), audio: resolveAsset(page.audio) })),
}))
const { publicSite } = defineProps({ publicSite: Boolean })
const mode = ref(publicSite ? 'live' : 'demo')
const activeTab = ref('home')
const workshopSourceId = ref(null)
const selectedBook = ref(books[0])
const detailBook = ref(null)
const detailOrigin = ref('library')
const readerConfig = ref(null)
let handledHash
let navigation = 0
let readerOrigin = 'home'
const childProfileId = ref(null)
const profiles = ref([])
const profilesPending = ref(false)
const profilesError = ref('')
const activeProfile = computed(() => profiles.value.find((profile) => profile.childProfileId === childProfileId.value))
const avatarAccountId = ref(null)
provideFullscreen()
const onboarding = provideOnboarding({
  accountId: () => mode.value === 'live' ? avatarAccountId.value : null,
  profileId: childProfileId,
  profiles,
  profilesReady: () => !profilesPending.value && !profilesError.value,
  page: () => readerConfig.value ? 'reader' : activeTab.value,
  navigate: page => page === 'memory' ? window.location.assign('/?entry=mobile#account/memory') : selectTab(page === 'workshop' ? 'original' : page),
})
const activeChildAvatarKey = computed(() => childAvatarKey(avatarAccountId.value, activeProfile.value?.childProfileId))
const activeChildAvatar = ref('')
watch(activeChildAvatarKey, key => { activeChildAvatar.value = readProfileAvatar(key) }, { immediate: true })
const offlineDemo = window.location.protocol === 'file:'
const searchQuery = ref('')
const libraryAge = ref('全部')
const libraryTheme = ref('全部')
const searchInput = ref(null)
const recommendationIndex = ref(0)
const demoRecords = ref(loadRecords())
const liveRecords = ref([])
const liveBooks = ref([])
const liveBookPage = ref(0)
const historyPage = ref(0)
const moreLiveBooks = ref(true)
const moreHistory = ref(true)
const booksPending = ref(false)
const historyPending = ref(false)
const readerPending = ref(false)
const booksError = ref('')
const historyError = ref('')
const readerError = ref('')
const pageSize = 20
let accountCookie = ''
let accountScope
const workshopAccountRequest = shallowRef(null)
const historyRequest = shallowRef(null)
let historyGeneration = 0
const liveFilteredBooks = computed(() => liveBooks.value.filter((book) =>
  book.title.toLowerCase().includes(searchQuery.value.trim().toLowerCase())))
let coverObserver
const vLoadCover = {
  mounted(image, { value: eager }) {
    if (eager || typeof IntersectionObserver === 'undefined') {
      image.src = image.dataset.cover
      return
    }
    coverObserver ??= new IntersectionObserver((entries, observer) => {
      for (const { target, isIntersecting } of entries) {
        if (!isIntersecting) continue
        target.src = target.dataset.cover
        observer.unobserve(target)
      }
    }, { rootMargin: '200px 0px' })
    coverObserver.observe(image)
  },
  unmounted(image) {
    coverObserver?.unobserve(image)
  },
}
const displayedBooks = computed(() => activeTab.value === 'home' ? liveBooks.value : liveFilteredBooks.value)
const guideRecommendations = computed(() => {
  const band = activeProfile.value?.ageBand
  if (!band || !onboarding.choosing.value || activeTab.value !== 'library') return []
  return displayedBooks.value.filter(book => book.ageBand === band || book.age === ageLabels[band])
    .slice(0, 2).map(book => book.storyVersionId)
})
const recordCount = computed(() => mode.value === 'live' ? liveRecords.value.length : demoRecords.value.length)
const shelfIds = ref(loadShelf())
const favoriteIds = ref(loadFavorites())
const recentBookIds = ref(loadRecent())
const validId = (value) => Number.isSafeInteger(value) && value > 0
const ageOptions = ['全部', '3-4 岁', '4-5 岁', '5-6 岁']
const themeOptions = ['全部', ...new Set(books.flatMap((book) => book.themes))]
const shelfBooks = computed(() => books.filter((book) => shelfIds.value.includes(book.storyVersionId)))
const recommendedBook = computed(() => books[recommendationIndex.value % books.length])
const recentBooks = computed(() => recentBookIds.value.map((id) => books.find((book) => book.storyVersionId === id)).filter(Boolean).slice(0, 6))
const rankedBooks = computed(() => [...books].sort((a, b) => a.storyVersionId - b.storyVersionId).slice(0, 8))
const accountCovers = computed(() => {
  const source = mode.value === 'live' ? liveBooks.value : books
  return source.slice(0, 3).map((book) => book.cover).filter(Boolean)
})
const accountHeroName = computed(() => activeProfile.value?.nickname || (mode.value === 'demo' ? '芽芽' : '家长'))
const accountHeroMeta = computed(() => {
  if (mode.value === 'demo') return '3-4 岁 · 喜欢动物和勇气'
  if (!activeProfile.value) return '还没有儿童档案，请从“儿童档案”创建'
  return [ageLabels[activeProfile.value.ageBand], ...(activeProfile.value.interests || [])].filter(Boolean).join(' · ')
})
const filteredBooks = computed(() => {
  const query = searchQuery.value.trim().toLowerCase()
  return books.filter((book) => {
    const matchesQuery = !query || [book.title, book.bookNo, ...book.themes].some((value) => String(value).toLowerCase().includes(query))
    const matchesAge = libraryAge.value === '全部' || book.age === libraryAge.value
    const matchesTheme = libraryTheme.value === '全部' || book.themes.includes(libraryTheme.value)
    return matchesQuery && matchesAge && matchesTheme
  })
})
const navItems = [
  { id: 'home', label: '首页', icon: 'M3 11 12 4l9 7v9h-6v-6H9v6H3z' },
  { id: 'library', label: '绘本馆', icon: 'M4 4h5v16H4zM10 4h4v16h-4zM17 5h3v15h-3z' },
  { id: 'original', label: '原创故事', icon: 'M6 3h9l4 4v14H6zM15 3v5h5M9 13h7M9 17h5' },
  { id: 'growth', label: '成长', icon: 'M5 19V9M12 19V4M19 19v-7' },
  { id: 'profile', label: '我的', icon: 'M12 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM5 20c.7-4 3-6 7-6s6.3 2 7 6' },
]

function loadRecords() {
  try {
    const value = JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]')
    return Array.isArray(value) ? value : []
  } catch { return [] }
}
function loadShelf() {
  try {
    const value = JSON.parse(localStorage.getItem(SHELF_KEY) || '[]')
    return Array.isArray(value) ? value : []
  } catch { return [] }
}
function saveRecords() { localStorage.setItem(STORAGE_KEY, JSON.stringify(demoRecords.value.slice(0, 30))) }
function saveShelf() { localStorage.setItem(SHELF_KEY, JSON.stringify(shelfIds.value)) }
function loadFavorites() {
  try { const value = JSON.parse(localStorage.getItem(FAVORITE_KEY) || '[]'); return Array.isArray(value) ? value : [] } catch { return [] }
}
function saveFavorites() { localStorage.setItem(FAVORITE_KEY, JSON.stringify(favoriteIds.value)) }
function loadRecent() {
  try { const value = JSON.parse(localStorage.getItem(RECENT_KEY) || '[]'); return Array.isArray(value) ? value : [] } catch { return [] }
}
function recordRecent(book) {
  recentBookIds.value = [book.storyVersionId, ...recentBookIds.value.filter((id) => id !== book.storyVersionId)].slice(0, 12)
  localStorage.setItem(RECENT_KEY, JSON.stringify(recentBookIds.value))
}
function selectTab(tab) {
  goTo(`#${tab}`)
}
function openWorkshopContinuation(sessionId) {
  if (!syncAccount() && validId(sessionId)) goTo(`#workshop/continue/${sessionId}`)
}
function chooseBook(book) { selectedBook.value = book }
function openBookDetail(book, origin = activeTab.value) {
  detailOrigin.value = origin
  goTo(`#book/${book.storyVersionId}`)
}
function closeDetail() { selectTab(detailOrigin.value) }
function retryBookDetail() {
  const route = parseMobileRoute(window.location.hash)
  if (route.name !== 'book' || !validId(route.id)) return
  readerError.value = ''
  const routeId = ++navigation
  void loadBookDetail(route.id, routeId)
}

function goTo(hash) {
  if (window.location.hash !== hash) window.history.pushState(null, '', hash)
  applyRoute()
}

function applyRoute() {
  const hash = window.location.hash
  if (handledHash === hash) return
  handledHash = hash
  const route = parseMobileRoute(hash)
  workshopSourceId.value = route.sourceSessionId || null
  const routeId = ++navigation
  if (readerConfig.value?.mode === 'live') invalidateHistory()
  readerConfig.value = detailBook.value = null
  readerError.value = ''
  readerPending.value = false
  syncAccount()
  if (routeId !== navigation) return

  if (route.name === 'book') {
    activeTab.value = 'detail'
    void loadBookDetail(route.id, routeId)
  } else if (route.name === 'reader' && mode.value === 'live') {
    activeTab.value = 'growth'
    void startLive({ restoreId: route.id })
  } else {
    activeTab.value = (route.name === 'reader' || (route.name === 'shelf' && mode.value === 'live')) ? 'home' : route.name
    refreshLiveView()
  }
}

async function loadBookDetail(id, routeId) {
  const scope = accountScope
  readerPending.value = true
  try {
    const book = mode.value === 'live'
      ? await new LiveBooksApi(placeholder, accountRequest(scope)).get(id)
      : books.find((item) => item.storyVersionId === id)
    if (navigation !== routeId) return
    if (!book) throw new ApiError('未找到这本绘本')
    if (mode.value === 'demo') {
      recordRecent(book)
      chooseBook(book)
    }
    detailBook.value = book
  } catch (error) {
    if (navigation === routeId) readerError.value = error.message
  } finally {
    if (navigation === routeId) readerPending.value = false
  }
}
function nextRecommendation() { recommendationIndex.value = (recommendationIndex.value + 1) % books.length }
function recommendationReason(book) {
  const first = book.themes[0]
  if (first === '勇气') return '一个关于害怕、尝试和一点点长大的温柔故事。'
  if (first === '友谊') return '适合边读边聊：朋友之间怎样靠近、倾听和互相帮助。'
  if (first === '情绪安抚') return '适合睡前慢慢读，帮助孩子识别情绪、放松下来。'
  if (first === '自然观察') return '从画面里的小动物和天气出发，引导孩子说出自己的发现。'
  return '留出想象空间，邀请孩子一起补完故事。'
}
function toggleShelf(book) {
  const index = shelfIds.value.indexOf(book.storyVersionId)
  if (index >= 0) shelfIds.value.splice(index, 1)
  else shelfIds.value.push(book.storyVersionId)
  saveShelf()
}
function isInShelf(book) { return shelfIds.value.includes(book.storyVersionId) }
function isFavorite(book) { return favoriteIds.value.includes(book.storyVersionId) }
function toggleFavorite(book) {
  const index = favoriteIds.value.indexOf(book.storyVersionId)
  if (index >= 0) favoriteIds.value.splice(index, 1)
  else favoriteIds.value.push(book.storyVersionId)
  saveFavorites()
}
function startDemo(book = selectedBook.value) {
  readerOrigin = activeTab.value
  selectedBook.value = book
  readerConfig.value = { key: `demo-${book.storyVersionId}-${Date.now()}`, mode: 'demo', book, sessionApi: new DemoReadingSessionsApi({ book }), voiceApi: new DemoVoiceApi(), childProfileId: 1, storyVersionId: book.storyVersionId, initialSessionId: null }
}
function imageFallback(event) {
  if (event.target.getAttribute('src') !== placeholder) event.target.src = placeholder
}

function scopeIsCurrent(scope) {
  return scope && accountScope === scope && !scope.signal.aborted && mode.value === 'live' &&
    readCookie('zhiya_csrf') === accountCookie
}

function accountRequest(scope) {
  const csrfToken = accountCookie
  return async (path, options) => {
    if (accountScope === scope) syncAccount()
    if (!scopeIsCurrent(scope)) throw new ApiError('登录状态已变更')
    const signal = options?.signal ? AbortSignal.any([scope.signal, options.signal]) : scope.signal
    try {
      return await requestJson(path, { ...options, signal, csrfToken })
    } finally {
      if (accountScope === scope) syncAccount()
      if (!scopeIsCurrent(scope)) throw new ApiError('登录状态已变更')
    }
  }
}

function consentRequest(path, options) {
  return accountRequest(accountScope)(`/api/v1${path}`, options)
}

function invalidateHistory() {
  historyGeneration += 1
  liveRecords.value = []
  historyPage.value = 0
  moreHistory.value = true
  historyPending.value = false
  historyError.value = ''
}

function clearLiveData() {
  invalidateHistory()
  avatarAccountId.value = null
  childProfileId.value = null
  profiles.value = []
  profilesPending.value = false
  profilesError.value = ''
  liveBooks.value = []
  liveBookPage.value = 0
  moreLiveBooks.value = true
  booksPending.value = readerPending.value = false
  booksError.value = readerError.value = ''
}

function refreshLiveView() {
  if (mode.value !== 'live') return
  if (['home', 'library', 'growth'].includes(activeTab.value) && !liveBookPage.value && !booksError.value) void loadLiveBooks()
  if (activeTab.value === 'growth' && !historyPage.value && !historyError.value) void loadHistory()
}

function syncAccount() {
  const cookie = readCookie('zhiya_csrf')
  if (mode.value !== 'live' || (accountScope && cookie === accountCookie)) return
  const changed = Boolean(accountScope)
  accountScope?.abort()
  accountCookie = cookie
  accountScope = new AbortController()
  workshopAccountRequest.value = accountRequest(accountScope)
  const scopedRequest = workshopAccountRequest.value
  historyRequest.value = (path, options) => scopedRequest(`/api/v1${path}`, options)
  if (changed && (readerConfig.value || ['book', 'reader'].includes(parseMobileRoute(window.location.hash).name))) {
    goTo('#home')
  }
  clearLiveData()
  void loadProfiles()
  refreshLiveView()
  return changed
}

function syncStoredAccount(event) {
  if (event.storageArea !== localStorage) return
  if ([null, 'zhiya.account', 'zhiya.role'].includes(event.key)) syncAccount()
  if (event.key === null || event.key === activeChildAvatarKey.value) {
    activeChildAvatar.value = readProfileAvatar(activeChildAvatarKey.value)
  }
}

watch(mode, () => {
  accountScope?.abort()
  accountScope = undefined
  if (readerConfig.value) exitReader()
  if (activeTab.value === 'detail' || activeTab.value === 'shelf') {
    selectTab('home')
  }
  clearLiveData()
  syncAccount()
}, { flush: 'sync' })
watch(activeTab, refreshLiveView)
onMounted(() => {
  applyRoute()
  window.addEventListener('popstate', applyRoute)
  window.addEventListener('hashchange', applyRoute)
  window.addEventListener('focus', syncAccount)
  window.addEventListener('pageshow', syncAccount)
  window.addEventListener('storage', syncStoredAccount)
  document.addEventListener('visibilitychange', syncAccount)
})
onUnmounted(() => {
  coverObserver?.disconnect()
  window.removeEventListener('popstate', applyRoute)
  window.removeEventListener('hashchange', applyRoute)
  window.removeEventListener('focus', syncAccount)
  window.removeEventListener('pageshow', syncAccount)
  window.removeEventListener('storage', syncStoredAccount)
  document.removeEventListener('visibilitychange', syncAccount)
  accountScope?.abort()
  accountScope = undefined
})

async function loadProfiles() {
  if (profilesPending.value) return
  const scope = accountScope
  profilesPending.value = true
  profilesError.value = ''
  try {
    const { data } = await accountRequest(scope)('/api/v1/child-profiles')
    if (!scopeIsCurrent(scope)) return
    profiles.value = data.items
    if (!activeProfile.value || activeTab.value === 'profile') {
      const savedId = Number(localStorage.getItem('zhiya.activeProfileId'))
      const savedProfile = data.items.find(profile => profile.childProfileId === savedId)
      childProfileId.value = savedProfile?.childProfileId ?? data.items[0]?.childProfileId ?? null
    }
    if (!avatarAccountId.value) void loadAvatarAccount(scope)
  } catch (error) {
    if (!scopeIsCurrent(scope)) return
    if (publicSite && error.status === 401) {
      window.location.replace(mobileSignInUrl(activeTab.value === 'original' ? window.location.hash : ''))
    } else {
      profilesError.value = error.message
    }
  } finally {
    if (scopeIsCurrent(scope)) profilesPending.value = false
  }
}

async function loadAvatarAccount(scope) {
  try {
    const { data } = await accountRequest(scope)('/api/v1/auth/sessions/current', { cache: 'no-store' })
    if (scopeIsCurrent(scope) && data.role === 'GUARDIAN') avatarAccountId.value = data.accountId
  } catch {
    // A failed avatar identity lookup leaves the child's initials available.
  }
}

function selectFamilyProfile(id) {
  childProfileId.value = id
  localStorage.setItem('zhiya.activeProfileId', String(id))
}

async function createGuidedProfile(payload) {
  const scope = accountScope
  const { data } = await accountRequest(scope)('/api/v1/child-profiles', { method: 'POST', body: payload })
  if (!scopeIsCurrent(scope) || !validId(data?.childProfileId)) return null
  if (!profiles.value.some(profile => profile.childProfileId === data.childProfileId)) {
    profiles.value = [...profiles.value, data]
  }
  selectFamilyProfile(data.childProfileId)
  return data
}

function readWithProfile(profileId, versionId) {
  if (syncAccount()) return
  selectFamilyProfile(profileId)
  void startLive({ versionId })
}

async function loadLiveBooks() {
  if (booksPending.value || !moreLiveBooks.value) return
  const scope = accountScope
  const page = liveBookPage.value + 1
  booksPending.value = true
  booksError.value = ''
  try {
    const items = await new LiveBooksApi(placeholder, accountRequest(scope)).list(page, pageSize)
    if (!scopeIsCurrent(scope)) return
    liveBooks.value.push(...items)
    liveBookPage.value = page
    moreLiveBooks.value = items.length === pageSize
  } catch (error) {
    if (scopeIsCurrent(scope)) booksError.value = error.message
  } finally {
    if (scopeIsCurrent(scope)) booksPending.value = false
  }
}

async function loadHistory() {
  if (historyPending.value || !moreHistory.value) return
  const scope = accountScope
  const page = historyPage.value + 1
  const generation = ++historyGeneration
  const isCurrent = () => scopeIsCurrent(scope) && generation === historyGeneration
  historyPending.value = true
  historyError.value = ''
  try {
    const { data } = await new ReadingSessionsApi(accountRequest(scope)).list({ page, pageSize })
    if (!isCurrent()) return
    liveRecords.value.push(...data.items)
    historyPage.value = page
    moreHistory.value = data.items.length === pageSize
  } catch (error) {
    if (isCurrent()) historyError.value = error.message
  } finally {
    if (isCurrent()) historyPending.value = false
  }
}

function historyBook(record) {
  return liveBooks.value.find((book) => book.storyVersionId === record.storyVersionId)
}

async function startLive({ versionId, restoreId = null } = {}) {
  if (syncAccount() || readerPending.value) return
  const profileId = childProfileId.value
  if (restoreId !== null && !validId(restoreId)) {
    readerError.value = '无法打开这条阅读记录'
    return
  }
  if (restoreId === null && (!validId(profileId) || !validId(versionId))) {
    readerError.value = '请先选择儿童档案和绘本'
    return
  }
  const scope = accountScope
  const origin = activeTab.value
  const routeId = navigation
  readerOrigin = origin
  const isCurrent = () => scopeIsCurrent(scope) && routeId === navigation
  const request = accountRequest(scope)
  const sessionApi = new ReadingSessionsApi(request)
  readerPending.value = true
  readerError.value = ''
  try {
    let initialSnapshot = null
    if (restoreId !== null) {
      const result = await sessionApi.get(restoreId)
      initialSnapshot = result.data
      if (initialSnapshot?.session?.readingSessionId !== restoreId || !validId(initialSnapshot.session.storyVersionId)) {
        throw new ApiError('服务端未返回该会话的绘本版本')
      }
      versionId = initialSnapshot.session.storyVersionId
      if (initialSnapshot.session.status === 'FINISHED') {
        if (!isCurrent()) return
        const cachedBook = historyBook(initialSnapshot.session)
        const savedTitle = initialSnapshot.report?.details?.facts?.storyTitle
        readerConfig.value = {
          mode: 'live', initialSnapshot, sessionApi,
          book: cachedBook ?? { title: savedTitle || '共读绘本' },
        }
        rememberReadingRoute(restoreId)
        if (!cachedBook && savedTitle) {
          const book = await new LiveBooksApi(placeholder, request).get(versionId).catch(() => null)
          if (book && isCurrent() && readerConfig.value?.initialSnapshot?.session.readingSessionId === restoreId) {
            readerConfig.value.book = book
          }
        }
        return
      }
    }
    const book = await new LiveBooksApi(placeholder, request).get(versionId)
    if (!isCurrent()) return
    if (initialSnapshot && !book.pages.some((page) => page.page === initialSnapshot.session.currentPage)) {
      throw new ApiError('服务端会话的当前页在该绘本版本中不可用')
    }
    readerConfig.value = {
      key: `live-${versionId}-${Date.now()}`, mode: 'live', book, sessionApi,
      voiceApi: new VoiceApi(request), childProfileId: profileId, storyVersionId: versionId,
      initialSessionId: initialSnapshot?.session.readingSessionId ?? null, initialSnapshot,
    }
    if (restoreId !== null) rememberReadingRoute(restoreId)
  } catch (error) {
    if (isCurrent()) readerError.value = error.message
  } finally {
    if (isCurrent()) readerPending.value = false
  }
}

function rememberReadingRoute(sessionId) {
  if (readerConfig.value?.mode !== 'live' || !validId(sessionId)) return
  const hash = `#reader/${sessionId}`
  if (window.location.hash !== hash) window.history.pushState(null, '', hash)
  handledHash = hash
}

function exitReader() {
  if (readerConfig.value?.mode === 'live') invalidateHistory()
  const demoDetail = readerConfig.value?.mode === 'demo' && readerOrigin === 'detail'
  readerConfig.value = null
  if (demoDetail) return
  selectTab(readerOrigin === 'detail' ? 'library' : readerOrigin)
}
function handleReadingFinished({ book, session, report }) {
  if (readerConfig.value?.mode !== 'demo') return
  demoRecords.value.unshift({ id: `record-${Date.now()}`, title: book.title, cover: book.cover, pages: session.visitedPageNumbers?.length ?? 0, summary: report?.summary || '', date: new Date().toLocaleDateString('zh-CN'), revision: session.revision })
  saveRecords()
}
async function openSearch() { selectTab('library'); await nextTick(); searchInput.value?.focus() }
function useStoryTemplate(book) { chooseBook(book); startDemo(book) }
</script>

<template>
  <main v-if="readerConfig?.initialSnapshot?.session.status === 'FINISHED'" class="reader-view reader-content">
    <div class="mobile-context-actions"><FullscreenToggle /></div>
    <ReadingSummary
      :key="readerConfig.initialSnapshot.session.readingSessionId"
      v-model:report="readerConfig.initialSnapshot.report"
      :book="readerConfig.book"
      :session="readerConfig.initialSnapshot.session"
      :session-api="readerConfig.sessionApi"
      show-guide
      @exit="exitReader"
    />
  </main>
  <ReaderView v-else-if="readerConfig" :key="readerConfig.key" :book="readerConfig.book" :mode="readerConfig.mode" :session-api="readerConfig.sessionApi" :voice-api="readerConfig.voiceApi" :child-profile-id="readerConfig.childProfileId" :story-version-id="readerConfig.storyVersionId" :initial-session-id="readerConfig.initialSessionId" :initial-snapshot="readerConfig.initialSnapshot"
    :profiles="profiles" :avatar-account-id="avatarAccountId"
    :exit-label="readerOrigin === 'original' ? '返回创作工坊' : '返回绘本馆'" @exit="exitReader" @session="rememberReadingRoute"
    @finished="handleReadingFinished" @continue-story="openWorkshopContinuation" />

  <div v-else class="library-shell">
    <header v-if="activeTab !== 'detail'" class="app-header">
      <button class="app-brand" type="button" aria-label="返回首页" @click="selectTab('home')">
        <BrandLogo compact />
      </button>
      <div class="app-header-actions">
        <button class="icon-action" type="button" aria-label="搜索绘本" @click="openSearch">⌕</button>
        <button v-if="!publicSite" class="mode-mini" type="button" @click="mode = mode === 'demo' ? 'live' : 'demo'">{{ mode === 'demo' ? '演示' : '实机' }}</button>
        <GuideEntry compact />
        <FullscreenToggle />
        <button class="avatar-button" type="button" aria-label="家长中心" @click="selectTab('profile')">
          <ProfileAvatar v-if="mode === 'live' && activeProfile" kind="child" :avatar="activeChildAvatar" :nickname="activeProfile.nickname || '童'" />
          <template v-else>{{ mode === 'demo' ? '禾' : '家' }}</template>
        </button>
      </div>
    </header>

    <main class="mobile-main">
      <YayaLoading v-if="readerPending" mode="overlay" :label="activeTab === 'detail' && !detailBook ? '正在准备绘本……' : '正在加载阅读内容……'" />
      <p v-if="readerError" class="inline-error" role="alert">{{ readerError }}</p>
      <OnboardingWelcome v-if="activeTab === 'home'" />
      <template v-if="activeTab === 'home' && mode === 'demo'">
        <section class="ranking-section">
          <div class="ranking-head">
            <div><p class="eyebrow">知芽精选</p><h1>今日推荐</h1></div>
            <button class="text-button" type="button" @click="selectTab('library')">完整榜单 →</button>
          </div>
          <div class="ranking-grid">
            <button v-for="book in rankedBooks" :key="book.storyVersionId" class="ranking-item" type="button" @click="openBookDetail(book, 'home')">
              <img :src="book.cover" :alt="book.title">
              <span class="ranking-copy"><strong>{{ book.title }}</strong><small>{{ book.age }} · {{ book.themes[0] }}</small></span>
            </button>
          </div>
        </section>
        <section class="recent-section">
          <div class="ranking-head compact-head"><div><p class="eyebrow">继续上次</p><h1>最近阅读</h1></div><button class="text-button" type="button" @click="selectTab('library')">查看全部 →</button></div>
          <div v-if="recentBooks.length" class="recent-grid">
            <button v-for="book in recentBooks" :key="book.storyVersionId" class="recent-book" type="button" @click="openBookDetail(book, 'home')">
              <img :src="book.cover" :alt="book.title"><span><strong>{{ book.title }}</strong><small>{{ book.age }} · {{ book.themes[0] }}</small></span>
            </button>
          </div>
          <div v-else class="recent-empty">
            <span>叶</span><p>打开一本绘本后，最近阅读会出现在这里。</p>
            <button class="button button-ghost button-small" type="button" @click="selectTab('library')">去选一本</button>
          </div>
        </section>
      </template>


      <template v-else-if="mode === 'live' && (activeTab === 'library' || activeTab === 'home')">
        <label v-if="activeTab === 'library'" class="search-box"><span>⌕</span><input ref="searchInput" v-model="searchQuery" type="search" placeholder="搜索已加载的书名"></label>
        <p v-if="booksError" class="inline-error" role="alert">{{ booksError }}</p>
        <YayaLoading v-if="booksPending" :mode="liveBooks.length ? 'inline' : 'book'" label="正在准备绘本……" />
        <EmptyState v-else-if="!displayedBooks.length && !booksError" title="暂无可展示的绘本。" />
        <YayaGuideBubble v-if="activeTab === 'library' && onboarding.choosing.value && onboarding.overlay.value !== 'guide' && displayedBooks.length && !readerPending"
          title="来选一本喜欢的绘本" anchor="[data-guide='mobile-book-detail']" dismiss="暂时看看" @dismiss="onboarding.pause">
          看中哪本了？点封面就能先看看故事介绍。
        </YayaGuideBubble>
        <div class="library-phone-grid">
          <button v-for="(book, index) in displayedBooks" :key="book.storyVersionId" class="library-phone-card" type="button"
            :class="{ 'guide-recommended': guideRecommendations.includes(book.storyVersionId) }"
            :data-guide="index === 0 ? 'mobile-book-detail' : undefined" :disabled="readerPending"
            @click="openBookDetail(book, activeTab)">
            <img :key="book.cover" v-load-cover="index === 0" :data-cover="book.cover" :alt="book.title"
                 :loading="index === 0 ? 'eager' : 'lazy'" :fetchpriority="index === 0 ? 'high' : 'auto'"
                 decoding="async" @error="imageFallback"><strong>{{ book.title }}</strong>
            <small>{{ book.age }}<template v-if="book.author"> · {{ book.author }}</template></small>
          </button>
        </div>

        <button v-if="moreLiveBooks && !booksPending" class="button button-ghost" type="button" @click="loadLiveBooks">{{ booksError ? '重试' : '加载更多绘本' }}</button>
      </template>

      <template v-else-if="activeTab === 'library'">
        <section class="inner-page-head"><div><p class="eyebrow">绘本馆</p><h1>找一本一起读</h1></div><span>{{ filteredBooks.length }} 本</span></section>
        <label class="search-box"><span>⌕</span><input ref="searchInput" v-model="searchQuery" type="search" placeholder="搜索书名、主题或编号"></label>
        <div class="filter-row"><button v-for="age in ageOptions" :key="age" :class="{ active: libraryAge === age }" type="button" @click="libraryAge = age">{{ age }}</button></div>
        <div class="filter-row secondary"><button v-for="theme in themeOptions" :key="theme" :class="{ active: libraryTheme === theme }" type="button" @click="libraryTheme = theme">{{ theme }}</button></div>
        <div v-if="filteredBooks.length" class="library-phone-grid"><button v-for="book in filteredBooks" :key="book.storyVersionId" class="library-phone-card" :class="{ selected: selectedBook.storyVersionId === book.storyVersionId }" type="button" @click="openBookDetail(book, 'library')"><img :src="book.cover" :alt="book.title"><strong>{{ book.title }}</strong><small>{{ book.age }} · {{ book.themes[0] }}</small></button></div>
        <div v-else class="empty-state compact"><span>⌕</span><strong>没有找到匹配绘本</strong><p>换一个年龄或主题试试。</p></div>
        <div class="library-start-bar"><div><small>已选择</small><strong>{{ selectedBook.title }}</strong></div><button class="button button-primary" type="button" @click="startDemo()">开始阅读</button></div>
      </template>

      <template v-else-if="activeTab === 'original'">
        <MobileWorkshop v-if="mode === 'live' && workshopAccountRequest" :request="workshopAccountRequest"
          :active-profile="activeProfile" :profiles="profiles" :source-session-id="workshopSourceId" @navigate="selectTab"
          @start-story="versionId => startLive({ versionId })"
          @continue-story="restoreId => startLive({ restoreId })">
          <template #reading-profile="{ versionId }">
            <MobileProfilePicker label="选择孩子，开始阅读" :profiles="profiles" :pending="profilesPending" :error="profilesError" :disabled="readerPending"
              @select="id => readWithProfile(id, versionId)" @retry="loadProfiles" />
          </template>
        </MobileWorkshop>
        <template v-else>
          <section class="inner-page-head"><div><p class="eyebrow">原创故事</p><h1>只属于你们的故事</h1></div></section>
          <section v-if="!offlineDemo && mode === 'demo'" class="info-panel">
            <p>登录家长账号后，可以创作并审核自己的绘本。</p>
            <button class="button button-primary" type="button" @click="mode = 'live'">打开创作工坊</button>
          </section>
          <section v-if="mode === 'demo'" class="info-panel"><strong>演示绘本</strong><button class="button button-ghost button-small" type="button" @click="useStoryTemplate(books[0])">用《{{ books[0].title }}》体验共读</button></section>
        </template>
      </template>

      <template v-else-if="activeTab === 'growth'">
        <section class="inner-page-head"><div><p class="eyebrow">成长记录</p><h1>每一次共读</h1></div><span v-if="mode === 'demo'">{{ recordCount }} 条</span></section>
        <template v-if="mode === 'live'">
          <ReadingHistoryGroups v-if="historyRequest" :profiles="profiles" :active-profile-id="childProfileId"
            :request="historyRequest" @open="s => startLive({ restoreId: s.readingSessionId })" />
          <details><summary>按会话查看家庭阅读记录</summary>
          <p v-if="historyError" class="inline-error" role="alert">{{ historyError }}</p>
          <YayaLoading v-if="historyPending" label="正在读取阅读记录…" />
          <div v-if="liveRecords.length" class="record-list">
            <article v-for="record in liveRecords" :key="record.readingSessionId" class="record-card">
              <img :src="historyBook(record)?.cover || placeholder" alt="" @error="imageFallback">
              <div>
                <strong>{{ historyBook(record)?.title || '共读绘本' }}</strong>
                <span>{{ countReadPages(record) }} 页 · {{ { CREATED: '未开始', IN_PROGRESS: '进行中', FINISHED: '已完成', INTERRUPTED: '已中断' }[record.status] }}</span>
                <button class="button button-ghost button-small" type="button" :disabled="readerPending" @click="startLive({ restoreId: record.readingSessionId })">{{ record.status === 'FINISHED' ? '查看阅读小结' : '继续阅读' }}</button>
              </div>
            </article>
          </div>
          <p v-else-if="!historyPending && !historyError">还没有阅读记录。</p>

          <button v-if="moreHistory && !historyPending" class="button button-ghost" type="button" @click="loadHistory">{{ historyError ? '重试' : '加载更多记录' }}</button>
          </details>
        </template>
        <div v-else-if="demoRecords.length" class="record-list"><article v-for="record in demoRecords" :key="record.id" class="record-card"><img :src="record.cover" :alt="record.title"><div><strong>{{ record.title }}</strong><span>{{ record.date }} · {{ record.pages }} 页 · rev {{ record.revision }}</span><p>{{ record.summary || '本次没有可展示的小结内容。' }}</p></div></article></div>
        <div v-else class="empty-state"><span>叶</span><strong>还没有阅读记录</strong><p>完成一次阅读后，记录会出现在这里。</p><button class="button button-primary button-small" type="button" @click="selectTab('library')">去绘本馆</button></div>
      </template>

      <template v-else-if="activeTab === 'detail'">
        <BookDetailView v-if="detailBook && mode === 'demo'" :book="detailBook" :in-shelf="isInShelf(detailBook)" :is-favorite="isFavorite(detailBook)" @back="closeDetail" @toggle-shelf="toggleShelf" @toggle-favorite="toggleFavorite" @start="startDemo" />
        <template v-else>
          <div class="mobile-context-actions">
            <button class="text-button" type="button" @click="closeDetail">← 返回</button>
            <div class="app-header-actions">
              <GuideEntry compact />
              <FullscreenToggle />
            </div>
          </div>

          <article v-if="detailBook" class="profile-card">
            <img class="profile-avatar" :src="detailBook.cover" :alt="detailBook.title" @error="imageFallback">
            <div><h1>{{ detailBook.title }}</h1><p>{{ [detailBook.age, detailBook.author].filter(Boolean).join(' · ') }}</p></div>
          </article>
          <button v-if="detailBook" class="button button-primary" type="button" data-guide="library-start-reading"
            :disabled="readerPending || !activeProfile" @click="startLive({ versionId: detailBook.storyVersionId })">开始阅读</button>
          <button v-if="!detailBook && !readerPending && readerError" class="button button-primary" type="button" @click="retryBookDetail">重新加载详情</button>
          <YayaGuideBubble v-if="detailBook && activeProfile && !readerPending && onboarding.choosing.value && onboarding.overlay.value !== 'guide'"
            title="芽芽陪你一起读" anchor="[data-guide='library-start-reading']" dismiss="暂时看看" @dismiss="onboarding.pause">
            准备好了就点「开始阅读」，和宝贝一起读这个故事。
          </YayaGuideBubble>
        </template>
      </template>

      <template v-else-if="activeTab === 'shelf'">
        <section class="inner-page-head"><div><p class="eyebrow">家长中心</p><h1>我的书架</h1></div><span>{{ shelfBooks.length }} 本</span></section>
        <div v-if="shelfBooks.length" class="library-phone-grid">
          <button v-for="book in shelfBooks" :key="book.storyVersionId" class="library-phone-card" type="button" @click="openBookDetail(book, 'shelf')">
            <img :src="book.cover" :alt="book.title"><strong>{{ book.title }}</strong><small>{{ book.age }} · {{ book.themes[0] }}</small>
          </button>
        </div>
        <EmptyState v-else title="书架还是空的" description="在绘本详情页点击“加入书架”。" symbol="书">
          <button class="button button-primary button-small" type="button" @click="selectTab('library')">去绘本馆</button>
        </EmptyState>
      </template>

      <template v-else-if="activeTab === 'profile'">
        <section class="mobile-account-hero">
          <div class="mobile-account-hero-copy">
            <p class="eyebrow">亲子阅读空间</p>
            <h1>{{ accountHeroName }}，今天读点什么？</h1>
            <p>{{ accountHeroMeta }}</p>
            <div class="mobile-account-hero-actions">
              <button class="primary" type="button" @click="selectTab('library')">去选绘本</button>
              <button class="secondary" type="button" @click="selectTab('growth')">看成长记录</button>
            </div>
          </div>
          <div class="mobile-account-art" aria-hidden="true">
            <span class="account-art-sun" />
            <span class="account-art-leaf account-art-leaf--one" />
            <span class="account-art-leaf account-art-leaf--two" />
            <img v-for="(cover, index) in accountCovers" :key="cover" :src="cover" alt="" :style="{ '--index': index }">
            <span v-if="!accountCovers.length" class="account-art-monogram">芽</span>
          </div>
        </section>

        <section class="mobile-account-stats" aria-label="阅读概览">
          <button class="mobile-account-stat" type="button" @click="selectTab('shelf')">
            <span>我的书架</span><strong>{{ shelfBooks.length }}</strong><small>本收藏</small>
          </button>
          <button class="mobile-account-stat" type="button" @click="selectTab('growth')">
            <span>阅读记录</span><strong>{{ recordCount }}</strong><small>次共读</small>
          </button>
          <button class="mobile-account-stat" type="button" @click="selectTab('original')">
            <span>原创故事</span><strong>写</strong><small>一起创作</small>
          </button>
        </section>

        <section v-if="mode === 'live' && activeProfile" class="mobile-account-profile-card profile-card">
          <ProfileAvatar class="profile-avatar" kind="child" :avatar="activeChildAvatar" :nickname="activeProfile.nickname || '童'" />
          <div class="mobile-account-person-copy"><small>当前共读档案</small><strong>{{ activeProfile.nickname || '儿童档案' }}</strong><p>{{ accountHeroMeta }}</p></div>
          <label v-if="profiles.length > 1" class="mobile-account-profile-select">切换孩子
            <select :value="childProfileId" @change="selectFamilyProfile(Number($event.target.value))">
              <option v-for="profile in profiles" :key="profile.childProfileId" :value="profile.childProfileId">{{ profile.nickname || '儿童档案' }}</option>
            </select>
          </label>
        </section>
        <section v-else-if="mode === 'live' && !profilesPending" class="mobile-account-profile-card profile-card mobile-account-profile-empty">
          <span class="mobile-account-link-icon"><AccountIcon name="users" /></span>
          <div class="mobile-account-person-copy"><small>还没有儿童档案</small><strong>先为孩子建一个阅读档案</strong><p>创建后即可开始共读和保存成长记录。</p></div>
          <a href="/?entry=mobile#account/children">去创建</a>
        </section>

        <OnboardingProfileForm v-if="onboarding.overlay.value === 'profiles' && !profilesPending && !profilesError"
          :key="avatarAccountId" :profiles="profiles" :select="selectFamilyProfile" :save="createGuidedProfile" />
        <YayaConsentPanel v-if="mode === 'live' && activeProfile" :key="activeProfile.childProfileId" :profile-id="activeProfile.childProfileId"
          :request="consentRequest" :compact="onboarding.consenting.value" guided />
        <DeviceConsentPanel v-if="deviceConsentUiEnabled && mode === 'live' && avatarAccountId && activeProfile" :key="'device-' + avatarAccountId + '-' + activeProfile.childProfileId" :profile-id="activeProfile.childProfileId" :request="consentRequest" />

        <section class="mobile-account-links-card">
          <header><div><p class="eyebrow">常用功能</p><h2>把阅读安排得刚刚好</h2></div><span>轻触进入</span></header>
          <div class="mobile-account-links mobile-family-links">
            <button v-if="mode === 'live' && avatarAccountId" class="mobile-account-link" type="button" @click="onboarding.openGuide">
              <span class="mobile-account-link-icon"><AccountIcon name="chat" /></span><span><strong>使用指南</strong><small>让芽芽带你熟悉知芽</small></span><AccountIcon name="chevron" />
            </button>
            <button v-if="mode === 'demo'" class="mobile-account-link" type="button" @click="selectTab('shelf')">
              <span class="mobile-account-link-icon"><AccountIcon name="book" /></span><span><strong>我的书架</strong><small>{{ shelfBooks.length }} 本收藏</small></span><AccountIcon name="chevron" />
            </button>
            <button class="mobile-account-link" type="button" @click="selectTab('growth')">
              <span class="mobile-account-link-icon"><AccountIcon name="trend" /></span><span><strong>阅读记录</strong><small>{{ recordCount }} 次共读</small></span><AccountIcon name="chevron" />
            </button>
            <button class="mobile-account-link" type="button" @click="selectTab('original')">
              <span class="mobile-account-link-icon"><AccountIcon name="spark" /></span><span><strong>绘本工坊</strong><small>原创与续写</small></span><AccountIcon name="chevron" />
            </button>
            <a v-for="[key, label, icon] in (mode === 'live' ? accountSections : [])" :key="key" class="mobile-account-link" :href="'/?entry=mobile#account/' + key">
              <span class="mobile-account-link-icon"><AccountIcon :name="icon" /></span><span><strong>{{ label }}</strong><small>桌面端完整功能</small></span><AccountIcon name="chevron" />
            </a>
            <button v-if="!publicSite" class="mobile-account-link" type="button" @click="mode = mode === 'demo' ? 'live' : 'demo'">
              <span class="mobile-account-link-icon"><AccountIcon name="switch" /></span><span><strong>切换模式</strong><small>当前：{{ mode === 'demo' ? '演示' : '实机' }}</small></span><AccountIcon name="chevron" />
            </button>
          </div>
        </section>
      </template>
    </main>

    <nav v-if="activeTab !== 'detail'" class="bottom-nav" aria-label="主导航">
      <button v-for="item in navItems" :key="item.id" :class="{ active: activeTab === item.id || (activeTab === 'shelf' && item.id === 'profile') }" type="button" @click="selectTab(item.id)">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path :d="item.icon" /></svg><span>{{ item.label }}</span>
      </button>
    </nav>
  </div>
  <OnboardingOverlay v-if="onboarding.overlay.value === 'guide'" :key="avatarAccountId" />
</template>

<style scoped>
</style>

<style scoped>
.avatar-button:has(> .profile-avatar-art) { padding: 0; }
.avatar-button > .profile-avatar-art { width: 100%; height: 100%; }
.mobile-family-links { display: grid; gap: 1px; }
.mobile-family-links .setting-row { min-height: 48px; text-decoration: none; }
.mobile-family-links .setting-row span { display: flex; gap: .6rem; align-items: center; }
.mobile-family-links .setting-row svg { width: 1.15rem; height: 1.15rem; flex: none; }
</style>
