import { defineComponent, h, nextTick, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import OnboardingOverlay from './OnboardingOverlay.vue'
import { initializeOnboarding, provideOnboarding } from '../../composables/useOnboarding'

let guardian = 16
const profile = { childProfileId: 20, nickname: '小禾', ageBand: 'AGE_4_5' }
const another = { childProfileId: 21, nickname: '小竹', ageBand: 'AGE_5_6' }
const session = { readingSessionId: 30, childProfileId: 20, mode: 'PARENT_CHILD', status: 'IN_PROGRESS' }
let mounted

function setup({ existing = [], registered = false, saveProfile } = {}) {
  const accountId = ref(guardian)
  const profileId = ref(existing[0]?.childProfileId ?? null)
  const profiles = ref(existing)
  const page = ref('home')
  const profilesReady = ref(true)
  if (registered) initializeOnboarding(guardian)
  let flow
  const selectProfile = id => { profileId.value = id }
  const app = defineComponent({
    setup() {
      flow = provideOnboarding({ accountId, profileId, profiles, profilesReady, page, navigate: value => { page.value = value } })
      return () => flow.overlay.value ? h(OnboardingOverlay, {
        profiles: profiles.value, selectedId: profileId.value, accountId: accountId.value, selectProfile,
        saveProfile: saveProfile ?? (async () => {
          profiles.value = [profile]
          selectProfile(profile.childProfileId)
          return profile
        }),
      }) : null
    },
  })
  mounted = mount(app, { attachTo: document.body })
  const find = text => [...document.querySelectorAll('.guide-paper button')].find(button => button.textContent.trim() === text)
  return { flow, accountId, profileId, profiles, profilesReady, page, find }
}

beforeEach(() => { localStorage.clear(); guardian += 1 })
afterEach(() => { mounted?.unmount(); document.body.innerHTML = '' })

describe('family onboarding', () => {
  it('replaces a cached account and child state in an already mounted provider', () => {
    const key = `zhiya.onboarding.v1.${guardian}`
    localStorage.setItem(key, JSON.stringify({ status: 'COMPLETED' }))
    localStorage.setItem(`${key}.20`, JSON.stringify({ status: 'COMPLETED' }))
    const { flow } = setup({ existing: [profile] })
    expect(flow.overlay.value).toBeNull()
    expect(flow.profileProgress.value).toBe('COMPLETED')
    initializeOnboarding(guardian)
    expect(flow.overlay.value).toBe('welcome')
    expect(flow.profileProgress.value).toBe('NOT_STARTED')
    expect(localStorage.getItem(`${key}.20`)).toBeNull()
  })

  it('shows the welcome only after verified registration and resumes after Escape', async () => {
    const { flow, profilesReady, find } = setup({ registered: true })
    profilesReady.value = false
    await nextTick()
    expect(flow.overlay.value).toBeNull()
    profilesReady.value = true
    await flushPromises()
    expect(document.activeElement.textContent).toBe('欢迎来到知芽')
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await nextTick()
    expect(flow.overlay.value).toBeNull()
    expect(flow.account.value.status).toBe('PAUSED')
    flow.openGuide()
    await nextTick()
    find('继续新手引导 →').click()
    await nextTick()
    expect(flow.overlay.value).toBe('welcome')
    find('开始探索 →').click()
    expect(flow.overlay.value).toBe('profiles')
  })

  it('uses an existing profile and leaves another profile and another family independent', async () => {
    const { flow, profileId, accountId, page, find } = setup({ existing: [profile, another] })
    expect(flow.overlay.value).toBeNull()
    flow.restart()
    flow.explore()
    await nextTick()
    document.querySelector('input[value="21"]').click()
    await nextTick()
    find('使用已有档案').click()
    expect(page.value).toBe('library')
    expect(profileId.value).toBe(21)
    expect(flow.overlay.value).toBe('books')
    flow.chooseBooks()
    expect(flow.overlay.value).toBeNull()
    profileId.value = 20
    expect(flow.profileProgress.value).toBe('NOT_STARTED')
    expect(flow.choosing.value).toBe(false)
    profileId.value = 21
    expect(flow.choosing.value).toBe(true)
    accountId.value = 999
    expect(flow.choosing.value).toBe(false)
    expect(flow.account.value.status).toBe('NOT_STARTED')
  })

  it('submits the existing payload and advances only after a created profile is returned', async () => {
    const { flow, profiles, profileId, find } = setup({ registered: true, saveProfile: vi.fn(async payload => {
      expect(payload).toEqual({ nickname: '小禾', ageBand: 'AGE_4_5', interests: [], preferredMinutes: 15 })
      profiles.value = [profile]
      profileId.value = profile.childProfileId
      return profile
    }) })
    flow.explore()
    await nextTick()
    const input = document.querySelector('.guide-paper input[maxlength="32"]')
    input.value = '小禾'
    input.dispatchEvent(new Event('input'))
    find('创建档案 →').click()
    await flushPromises()
    expect(flow.overlay.value).toBe('books')
  })

  it('requires a parent-child session and the matching READY report, then records completion', () => {
    const { flow } = setup({ existing: [profile] })
    flow.explore()
    flow.useProfile(20)
    flow.observeSession({ ...session, preview: true })
    flow.observeSession({ ...session, mode: 'CHILD_SOLO' })
    flow.observeSession({ ...session, childProfileId: 21 })
    expect(flow.choosing.value).toBe(true)
    flow.observeSession(session)
    expect(flow.activeTip(session)).toBe(0)
    flow.nextTip(session)
    expect(flow.activeTip(session)).toBe(1)
    flow.nextTip(session)
    expect(flow.activeTip(session)).toBe(2)
    flow.nextTip(session, true)
    expect(flow.activeTip(session)).toBe(3)
    const completed = { ...session, status: 'FINISHED' }
    for (const report of [null, { status: 'FAILED' }, { status: 'PENDING' }]) {
      flow.observeReport(completed, report)
      expect(flow.showSummary(completed)).toBe(false)
    }
    flow.observeReport({ ...completed, readingSessionId: 31 }, { status: 'READY' })
    expect(flow.showSummary(completed)).toBe(false)
    flow.observeReport(completed, { status: 'READY' })
    expect(flow.showSummary(completed)).toBe(true)
    flow.complete(completed)
    expect(flow.showSummary(completed)).toBe(false)
    expect(flow.profileProgress.value).toBe('COMPLETED')
    flow.restart()
    expect(flow.overlay.value).toBe('welcome')
  })
})
