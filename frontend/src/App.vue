<script setup>
import YayaLoading from './components/YayaLoading.vue'
import { computed, defineAsyncComponent, h, onBeforeUnmount, onMounted, ref, watch, watchEffect } from 'vue'
import AppHeader from './components/AppHeader.vue'
import FullscreenToggle from './components/FullscreenToggle.vue'
import AuthPage from './pages/AuthPage.vue'
import HomePage from './pages/HomePage.vue'
import LibraryPage from './pages/LibraryPage.vue'
import BookDetailPage from './pages/BookDetailPage.vue'
import ReaderPage from './pages/ReaderPage.vue'
import AccountPage from './pages/AccountPage.vue'
import OnboardingOverlay from './components/onboarding/OnboardingOverlay.vue'
import { provideOnboarding } from './composables/useOnboarding'
import { provideFullscreen } from './composables/useFullscreen'
import ChildModePage from './pages/ChildModePage.vue'
import { activeProfile, totals, zhiya, zhiyaActions } from './stores/useZhiya'
import { mapApiBook } from './data/preview'
import { childAvatarKey, childAvatarPrefix, guardianAvatarKey, readProfileAvatar, storeProfileAvatar } from './data/profileAvatar'

const loadingPage = { render: () => h(YayaLoading, { mode: 'overlay' }) }
const unavailablePage = { render: () => h('p', { role: 'alert' }, '页面加载失败，请刷新重试。') }
const AdminPage = defineAsyncComponent({ loader: () => import('./pages/admin/AdminConsole.vue'), loadingComponent: loadingPage, errorComponent: unavailablePage })
const WorkshopPage = defineAsyncComponent({ loader: () => import('./pages/WorkshopPage.vue'), loadingComponent: loadingPage, errorComponent: unavailablePage })
const state = zhiya
const publicSite = import.meta.env.MODE === 'public'
const mobileAccountEntry = new URLSearchParams(window.location.search).get('entry') === 'mobile'
const avatarGuardianId = computed(() => state.auth.authenticated && state.auth.role === 'GUARDIAN' ? state.auth.accountId : null)
const avatarKey = computed(() => guardianAvatarKey(avatarGuardianId.value))
const { mode: fullscreenMode } = provideFullscreen()
const childHandoff = computed(() => state.route.name === 'child' &&
  (!publicSite || ['child', 'handoff', 'verifying-handoff'].includes(state.auth.status)))
const showSiteHeader = computed(() => !publicSite || state.auth.authenticated || state.auth.status === 'checking')
const onboarding = provideOnboarding({
  accountId: () => state.auth.status === 'authenticated' ? avatarGuardianId.value : null,
  profileId: () => state.activeProfileId,
  profiles: () => state.profiles,
  profilesReady: () => state.profilesLoaded && !state.profilesLoading && !state.profilesError,
  page: () => state.route.name === 'account' && state.route.section === 'children' ? 'profile' : state.route.name,
  navigate: page => zhiyaActions.navigate(page === 'growth' ? 'account/growth' : page),
})
watchEffect(() => {
  if (state.route.name === 'reader' && !state.route.childSetup) onboarding.observeSession(state.currentSession)
})
const guardianAvatar = ref('')
const childAvatars = ref({})
watch(avatarKey, key => { guardianAvatar.value = readProfileAvatar(key) }, { immediate: true })
watch([avatarGuardianId, () => state.profiles], readChildAvatars, { immediate: true })

function readChildAvatars() {
  const id = avatarGuardianId.value
  childAvatars.value = id ? Object.fromEntries(state.profiles.map(({ childProfileId }) =>
    [childProfileId, readProfileAvatar(childAvatarKey(id, childProfileId))])) : {}
}

function saveGuardianAvatar(avatar) {
  if (state.auth.status !== 'authenticated' || !storeProfileAvatar(avatarKey.value, avatar)) return false
  guardianAvatar.value = avatar
  return true
}

function saveChildAvatar(profileId, avatar) {
  if (state.auth.status !== 'authenticated' || !state.profiles.some(profile => profile.childProfileId === profileId)) return false
  if (!storeProfileAvatar(childAvatarKey(avatarGuardianId.value, profileId), avatar)) return false
  childAvatars.value[profileId] = avatar
  return true
}

function clearChildAvatar(guardianId, profileId) {
  storeProfileAvatar(childAvatarKey(guardianId, profileId), '')
  if (avatarGuardianId.value === guardianId) delete childAvatars.value[profileId]
}

function syncProfileAvatars(event) {
  if (event.storageArea !== localStorage) return
  if (event.key === null || event.key === avatarKey.value) {
    guardianAvatar.value = readProfileAvatar(avatarKey.value)
  }
  if (event.key === null || event.key?.startsWith(`${childAvatarPrefix}${avatarGuardianId.value}.`)) readChildAvatars()
}
const selectedBook = computed(() =>
  state.books.find((book) => book.id === state.selectedBookId) || state.books[0] || null,
)
const detailBook = computed(() =>
  state.currentBook?.storyVersionId === state.route.versionId ? state.currentBook : null,
)

async function handleProfileSave({ id, payload }) {
  if (id) return zhiyaActions.editProfile(id, payload)
  const guardianId = avatarGuardianId.value
  const profile = await zhiyaActions.addProfile(payload)
  if (profile) clearChildAvatar(guardianId, profile.childProfileId)
  return profile
}

async function handleProfileDelete(profileId) {
  const guardianId = avatarGuardianId.value
  const result = await zhiyaActions.removeProfile(profileId)
  if (result === true) clearChildAvatar(guardianId, profileId)
  return result
}

async function handleDeletionCheck(type, id) {
  const guardianId = avatarGuardianId.value
  const result = await zhiyaActions.checkDeletion(type, id)
  if (type === 'profile' && result === 'absent') clearChildAvatar(guardianId, id)
  return result
}

async function startBook(book, options) {
  try {
    await zhiyaActions.startReading(book, options)
  } catch (error) {
    zhiyaActions.setToast(error.message || '无法开始阅读', 'error')
  }
}

async function startWorkshopBook(version) {
  return startBook(mapApiBook(version))
}

const enteringRoute = ref(null)
const routeLoadingLabel = computed(() => {
  if (enteringRoute.value !== state.route) return ''
  if (state.route.name === 'library' && state.booksLoading) return '正在准备绘本……'
  return ''
})

async function onHashChange() {
  const pending = zhiyaActions.syncRoute()
  const route = state.route
  enteringRoute.value = route
  try {
    await pending
  } finally {
    if (enteringRoute.value === route) enteringRoute.value = null
  }
}

onMounted(() => {
  performance.mark('zhiya:app-shell')
  window.addEventListener('hashchange', onHashChange)
  window.addEventListener('focus', zhiyaActions.refreshIdentity)
  window.addEventListener('storage', zhiyaActions.syncStoredIdentity)
  window.addEventListener('storage', syncProfileAvatars)
  zhiyaActions.bootstrap()
})

onBeforeUnmount(() => {
  window.removeEventListener('hashchange', onHashChange)
  window.removeEventListener('focus', zhiyaActions.refreshIdentity)
  window.removeEventListener('storage', zhiyaActions.syncStoredIdentity)
  window.removeEventListener('storage', syncProfileAvatars)
})
</script>

<template>
  <ChildModePage
    v-if="childHandoff"
    :child-mode="state.childMode"
    :session="state.currentSession"
    :book="state.currentBook"
    :auth="state.auth"
    :loading="state.sessionLoading"
    :identity-loading="state.profilesLoading"
    :identity-error="state.profilesError"
    @recheck-identity="zhiyaActions.refreshIdentity"
    :unlock-action="zhiyaActions.unlockChildMode"
  />
  <div v-else :key="state.accountViewKey" class="app">
    <YayaLoading v-if="routeLoadingLabel" mode="overlay" :label="routeLoadingLabel" />
    <AppHeader
      v-if="showSiteHeader && !(state.route.name === 'admin' && state.auth.role === 'ADMIN')"
      :route="state.route"
      :auth="state.auth"
      :guardian-avatar="guardianAvatar"
      @navigate="zhiyaActions.navigate"
    />

    <YayaLoading v-if="publicSite && state.auth.status === 'checking'" label="正在确认登录状态…" />
    <AuthPage
      v-else-if="state.route.name === 'auth' || (!state.auth.authenticated && (publicSite || ['account', 'admin', 'workshop'].includes(state.route.name)))"
      :health="state.health"
      :identity-unavailable="state.auth.status === 'unavailable'"
      @retry-identity="zhiyaActions.refreshIdentity"
      :login="zhiyaActions.signIn"
      :register="zhiyaActions.signUp"
      @back="zhiyaActions.navigate('home')"
    />
    <HomePage
      v-else-if="state.route.name === 'home'"
      :books="state.books"
      :selected-book-id="state.manualBookId"
      :active-profile="activeProfile()"
      :auth="state.auth"
      :books-source="state.booksSource"
      :books-error="state.booksError"
      @select="zhiyaActions.selectBook"
      @detail="zhiyaActions.openDetail"
      @start="startBook"
      @navigate="zhiyaActions.navigate"
    />
    <LibraryPage
      v-else-if="state.route.name === 'library'"
      :starting="state.sessionBusy"
      :books="state.books"
      :filters="state.bookFilters"
      :selected-id="(state.booksSource === 'api' && state.pendingBookRestore) || state.selectedBookId"
      :loading="state.booksLoading"
      :next-page="state.nextBooksPage"
      :source="state.booksSource"
      :error="state.booksError"
      :auth="state.auth"
      :active-profile="activeProfile()"
      :recommendations="state.recommendations"
      :recommendations-loading="state.recommendationsLoading"
      :recommendations-error="state.recommendationsError"
      @select="zhiyaActions.selectBook"
      @detail="zhiyaActions.openDetail"
      @start="startBook"
      @filter="zhiyaActions.loadBooks"
      @more="zhiyaActions.loadMoreBooks"
      @login="zhiyaActions.navigate('auth')"
      @recommend="zhiyaActions.loadRecommendations"
      @workshop="zhiyaActions.navigate('workshop')"
    />
    <WorkshopPage
      v-else-if="state.route.name === 'workshop'"
      :workshop="state.workshop"
      :auth="state.auth"
      :active-profile="activeProfile()"
      :source-session-id="state.route.sourceSessionId"
      :generate-action="zhiyaActions.generateWorkshopDraft"
      :retry-generation-action="zhiyaActions.retryWorkshopGeneration"
      :reset-action="zhiyaActions.resetWorkshopDraft"
      :approve-action="zhiyaActions.approveWorkshopDraft"
      :restore-draft-action="zhiyaActions.restoreWorkshopDraft"
      :open-shelf-action="zhiyaActions.openApprovedPrivateShelf"
      :continue-reading-action="zhiyaActions.switchWorkshopContinuation"
      @start-story="startWorkshopBook"
      @navigate="zhiyaActions.navigate"
    />
    <BookDetailPage
      v-else-if="state.route.name === 'detail'"
      :book="detailBook"
      :retry-identity="state.auth.status === 'unavailable' && state.route.source !== 'preview' && !!state.route.versionId"
      :checking-identity="state.profilesLoading"
      :loading="state.detailLoading || state.auth.status === 'checking'"
      @retry-identity="zhiyaActions.retryReadingIdentity"
      @back="zhiyaActions.navigate('library')"
      @start="startBook"
      @setup-child="book => startBook(book, { childSetup: true })"
    />
    <ReaderPage
      v-else-if="state.route.name === 'reader'"
      :book="state.currentBook"
      :session="state.currentSession"
      :events="state.currentEvents"
      :report="state.currentReport"
      :loading="state.sessionLoading || state.auth.status === 'checking'"
      :authenticated="state.auth.authenticated && state.auth.status === 'authenticated'"
      :account-id="state.auth.accountId"
      :child-avatar="childAvatars[state.currentSession?.childProfileId]"
      :child-nickname="state.profiles.find(profile => profile.childProfileId === state.currentSession?.childProfileId)?.nickname"
      :sync-required="state.readingSyncRequired"
      :can-retry-load="state.readerLoadRetryable"
      :request-guidance="zhiyaActions.requestGuidance"
      :submit-answer="text => zhiyaActions.submitConversation(text, 'answer')"
      :ask-question="text => zhiyaActions.submitConversation(text, 'ask')"
      :choose-branch="zhiyaActions.chooseBranch"
      :record-page="zhiyaActions.recordPageChange"
      :complete-reading="zhiyaActions.completeReading"
      :refresh-reading="zhiyaActions.refreshReading"
      :refresh-device-reading="zhiyaActions.refreshDeviceReading"
      :available-books="state.books.filter((book) => book.source === 'api')"
      @load-child-books="state.booksSource !== 'api' && !state.booksLoading && zhiyaActions.loadBooks()"
      :enter-child-mode-action="zhiyaActions.enterChildMode"
      @continue-story="state.currentSession?.readingSessionId && zhiyaActions.navigate(`workshop/continue/${state.currentSession.readingSessionId}`)"
      @back="zhiyaActions.openDetail"
      @library="zhiyaActions.navigate('library')"
      :child-setup="state.route.childSetup"
      @retry-start="zhiyaActions.startCurrentReading"
      @retry-load="zhiyaActions.loadReaderRoute"
    />
    <AccountPage
      v-else-if="state.route.name === 'account'"
      :section="state.route.section"
      :auth="state.auth"
      :guardian-avatar="guardianAvatar"
      :save-guardian-avatar-action="avatarKey ? saveGuardianAvatar : undefined"
      :child-avatars="childAvatars"
      :save-child-avatar-action="avatarKey ? saveChildAvatar : undefined"
      :profiles="state.profiles"
      :profiles-error="state.profilesError"
      :profiles-loading="state.profilesLoading"
      :active-profile-id="state.activeProfileId"
      :sessions="state.sessions"
      :more-sessions="Boolean(state.nextSessionsPage)"
      :sessions-error="state.sessionsError"
      :books="state.books"
      :totals="totals"
      :books-loading="state.booksLoading"
      :books-error="state.booksSource === 'api' || !state.booksLoading ? state.booksError : ''"
      :more-books="Boolean(state.nextBooksPage)"
      :recommendations="state.recommendations"
      :recommendations-loading="state.recommendationsLoading"
      :recommendations-error="state.recommendationsError"
      :mobile-entry="mobileAccountEntry"
      :totals-loaded="state.sessionsLoaded"
      :loading="state.sessionsLoading"
      @navigate="zhiyaActions.navigate"
      @select-profile="zhiyaActions.selectProfile"
      @detail="zhiyaActions.openDetail"
      :save-profile-action="handleProfileSave"
      :delete-profile-action="handleProfileDelete"
      :delete-session-action="zhiyaActions.removeReadingSession"
      :check-deletion-action="handleDeletionCheck"
      :pending-deletion-checks="state.pendingDeletionChecks"
      :reload-account-data-action="zhiyaActions.reloadProfiles"
      @reload-sessions="zhiyaActions.loadSessions()"
      @more-sessions="zhiyaActions.loadSessions({ append: true })"
      @reload-books="zhiyaActions.loadBooks()"
      @more-books="zhiyaActions.loadMoreBooks()"
      @reload-recommendations="zhiyaActions.loadRecommendations()"
      @sign-out="zhiyaActions.signOut"
      @account-deleted="zhiyaActions.refreshIdentity"
    />
    <AdminPage
      v-else-if="state.route.name === 'admin' && state.auth.role === 'ADMIN'"
      :section="state.route.section"
      :auth="state.auth"
      :admin="state.admin"
      :create-story-action="zhiyaActions.adminCreateStory"
      :set-story-status-action="zhiyaActions.adminSetStoryStatus"
      :create-knowledge-action="zhiyaActions.adminCreateKnowledge"
      :update-knowledge-action="zhiyaActions.adminUpdateKnowledge"
      @more="section => zhiyaActions.loadAdminContent(section, { append: true })"
      @filter="(section, filters) => zhiyaActions.loadAdminContent(section, { filters })"
      @sign-out="zhiyaActions.signOut"
      @navigate="zhiyaActions.navigate"
    />
    <HomePage
      v-else
      :books="state.books"
      :selected-book-id="state.manualBookId"
      :active-profile="activeProfile()"
      :auth="state.auth"
      :books-source="state.booksSource"
      :books-error="state.booksError"
      @select="zhiyaActions.selectBook"
      @detail="zhiyaActions.openDetail"
      @start="startBook"
      @navigate="zhiyaActions.navigate"
    />

  </div>
  <div v-if="fullscreenMode && (childHandoff || !showSiteHeader)" class="standalone-fullscreen-exit">
    <FullscreenToggle />
  </div>
  <OnboardingOverlay v-if="onboarding.overlay.value" :key="avatarGuardianId" :account-id="avatarGuardianId"
    :profiles="state.profiles" :selected-id="state.activeProfileId" :select-profile="zhiyaActions.selectProfile"
    :save-profile="payload => handleProfileSave({ payload })" />
  <div class="toast" :class="{ show: state.toast.visible, error: state.toast.tone === 'error' }" role="status">
    {{ state.toast.message }}
    <template v-if="state.toast.visible && state.toast.tone === 'error'">
      <button v-if="state.readingCreationRecovery" class="text-button" type="button" :disabled="state.sessionBusy"
        @click="zhiyaActions.retryReadingCreation">核对原阅读请求</button>
      <button class="text-button" type="button" aria-label="关闭通知" @click="zhiyaActions.dismissToast">关闭</button>
    </template>
  </div>
</template>

<style scoped>
.standalone-fullscreen-exit {
  position: fixed;
  inset-block-start: max(8px, env(safe-area-inset-top));
  inset-inline-end: max(8px, env(safe-area-inset-right));
  z-index: 60;
}
</style>
