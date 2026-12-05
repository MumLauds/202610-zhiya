import { computed, inject, provide, ref, shallowReactive, toValue, watch } from 'vue'

const context = Symbol('onboarding')
const prefix = 'zhiya.onboarding.v1.'
const empty = { status: 'NOT_STARTED' }
const active = { status: 'IN_PROGRESS' }
const valid = id => Number.isSafeInteger(id) && id > 0
const keyFor = (account, profile) => `${prefix}${account}${valid(profile) ? `.${profile}` : ''}`
const records = shallowReactive(new Map())

function read(key) {
  try {
    const value = JSON.parse(localStorage.getItem(key))
    if (value && ['NOT_STARTED', 'IN_PROGRESS', 'PAUSED', 'COMPLETED'].includes(value.status)) return value
  } catch { /* Browser storage is optional. */ }
  return empty
}

function put(key, value) {
  records.set(key, value)
  try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* Progress can remain in this tab. */ }
}

function get(key) {
  return records.get(key) ?? read(key)
}

export function hasPendingWelcome(accountId) {
  const account = get(keyFor(accountId))
  return account.step === 'welcome' && account.status === 'IN_PROGRESS'
}

export function initializeOnboarding(accountId) {
  if (!valid(accountId)) return
  const key = keyFor(accountId)
  const profilePrefix = `${key}.`
  for (const candidate of records.keys()) {
    if (candidate.startsWith(profilePrefix)) records.set(candidate, empty)
  }
  try {
    for (const candidate of Object.keys(localStorage)) {
      if (candidate.startsWith(profilePrefix)) {
        records.set(candidate, empty)
        localStorage.removeItem(candidate)
      }
    }
  } catch { /* Browser storage is optional. */ }
  put(key, { ...active, step: 'welcome' })
}

export function provideOnboarding({ accountId, profileId, profiles, profilesReady, page, navigate }) {
  const guideOpen = ref(false)
  const enrolled = computed(() => valid(toValue(accountId)))
  const accountKey = computed(() => keyFor(toValue(accountId)))
  const profileKey = computed(() => keyFor(toValue(accountId), toValue(profileId)))
  const hasProfile = computed(() => toValue(profiles).some(item => item.childProfileId === toValue(profileId)))
  const account = computed(() => enrolled.value ? get(accountKey.value) : empty)
  const child = computed(() => enrolled.value && hasProfile.value ? get(profileKey.value) : empty)
  const choosing = computed(() => child.value.status === 'IN_PROGRESS' && child.value.step === 'books')
  const consenting = computed(() => child.value.status === 'IN_PROGRESS' && child.value.step === 'consent')
  const bookHint = computed(() => choosing.value ? child.value.bookHint || (child.value.booksSeen ? 'detail' : 'cover') : null)
  const overlay = computed(() => {
    if (!enrolled.value) return null
    if (guideOpen.value) return 'guide'
    if (toValue(page) === 'home' && toValue(profilesReady) &&
        hasPendingWelcome(toValue(accountId))) return 'welcome'
    if (account.value.step === 'profiles' && account.value.status === 'IN_PROGRESS' && ['home', 'profile'].includes(toValue(page))) return 'profiles'
    return null
  })
  const profileProgress = computed(() => child.value.status)

  function pause() {
    if (guideOpen.value) { guideOpen.value = false; return }
    if (overlay.value) put(accountKey.value, { ...account.value, status: 'PAUSED' })
    else if (choosing.value || consenting.value) put(profileKey.value, { ...child.value, status: 'PAUSED' })
  }

  function explore() {
    put(accountKey.value, { ...active, step: 'profiles' })
    navigate('profile')
  }

  function useProfile(id) {
    if (!enrolled.value || !toValue(profiles).some(item => item.childProfileId === id)) return false
    const key = keyFor(toValue(accountId), id)
    const previous = get(key)
    if (previous.status !== 'COMPLETED') put(key, { ...previous, ...active, step: previous.step || 'consent' })
    put(accountKey.value, { status: 'COMPLETED' })
    const target = get(key)
    if (target.step !== 'consent') navigate(target.sessionId ? `reader/${target.sessionId}` : 'library')
    return true
  }

  function continueToBooks() {
    if (!consenting.value) return
    put(profileKey.value, { ...active, step: 'books' })
    navigate('library')
  }

  function markBookHint(bookHint) {
    if (choosing.value) put(profileKey.value, { ...child.value, bookHint })
  }

  function matches(session) {
    return enrolled.value && hasProfile.value && !session?.preview &&
      session?.mode === 'PARENT_CHILD' && session.childProfileId === toValue(profileId) &&
      valid(session.readingSessionId)
  }

  function observeSession(session, events = []) {
    if (!matches(session) || session.status !== 'IN_PROGRESS' || child.value.status !== 'IN_PROGRESS') return
    if (choosing.value || consenting.value || (child.value.step === 'reading' && child.value.sessionId !== session.readingSessionId)) {
      put(profileKey.value, { ...active, step: 'reading', sessionId: session.readingSessionId, tip: 0 })
    }
    if (child.value.step === 'reading' && child.value.tip < 2 && events.some(event =>
      ['ANSWER', 'ASK'].includes(event.eventType) && event.source !== 'DEVICE' && (event.inputText || event.segments?.length))) {
      put(profileKey.value, { ...child.value, tip: 2 })
    }
  }

  function activeTip(session) {
    return matches(session) && session.status === 'IN_PROGRESS' && child.value.status === 'IN_PROGRESS' &&
      child.value.step === 'reading' && child.value.sessionId === session.readingSessionId ? child.value.tip : -1
  }

  function nextTip(session, skip = false) {
    const tip = activeTip(session)
    if (tip >= 0 && tip < 3) put(profileKey.value, { ...child.value, tip: skip ? 3 : tip + 1 })
  }

  function observeReport(session, report) {
    if (!matches(session) || session.status !== 'FINISHED' || report?.status !== 'READY' ||
      child.value.status !== 'IN_PROGRESS' || child.value.step !== 'reading' ||
      child.value.sessionId !== session.readingSessionId) return
    put(profileKey.value, { ...child.value, step: 'summary' })
  }

  function showSummary(session) {
    return matches(session) && session.status === 'FINISHED' && child.value.status === 'IN_PROGRESS' &&
      child.value.step === 'summary' && child.value.sessionId === session.readingSessionId
  }

  function complete(session) {
    if (showSummary(session)) put(profileKey.value, { status: 'COMPLETED' })
  }

  function resume() {
    guideOpen.value = false
    if (account.value.status === 'PAUSED' || account.value.step === 'profiles') {
      put(accountKey.value, { ...account.value, ...active })
      navigate(account.value.step === 'profiles' ? 'profile' : 'home')
    } else if (hasProfile.value && child.value.step && child.value.status !== 'COMPLETED') {
      put(profileKey.value, { ...child.value, ...active })
      const target = valid(child.value.sessionId) ? `reader/${child.value.sessionId}` : child.value.step === 'consent' ? 'profile' : 'library'
      navigate(target)
    } else {
      restart()
    }
  }

  function restart() {
    guideOpen.value = false
    if (hasProfile.value) put(profileKey.value, empty)
    put(accountKey.value, { ...active, step: 'welcome' })
    navigate('home')
  }

  watch(accountKey, () => { guideOpen.value = false }, { flush: 'sync' })

  const flow = { available: enrolled, overlay, choosing, consenting, bookHint, profileProgress, account, child, pause, explore, useProfile, continueToBooks, markBookHint,
    observeSession, activeTip, nextTip, observeReport, showSummary, complete, resume, restart,
    openGuide: () => { if (enrolled.value) guideOpen.value = true },
    visit: target => { guideOpen.value = false; navigate(target) },
    goGrowth: () => navigate('growth') }
  provide(context, flow)
  return flow
}

export function useOnboarding() {
  return inject(context, null)
}
