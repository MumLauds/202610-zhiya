import { defineComponent, h, nextTick, ref } from 'vue'
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import GuideEntry from './GuideEntry.vue'
import OnboardingOverlay from './OnboardingOverlay.vue'
import YayaConsentPanel from '../YayaConsentPanel.vue'
import { initializeOnboarding, provideOnboarding } from '../../composables/useOnboarding'

let guardian = 16
let wrapper
const profile = { childProfileId: 20 }
const sibling = { childProfileId: 21 }
const session = { readingSessionId: 30, childProfileId: 20, mode: 'PARENT_CHILD', status: 'IN_PROGRESS' }
const consent = { status: 'NOT_GRANTED', noticeVersion: 'yaya-parent-v2', durationDays: 30, deploymentEligible: true }
const grant = { ...consent, status: 'ACTIVE', grantedAt: 1, grantedNoticeVersion: consent.noticeVersion }

function setup(request) {
  let flow
  const accountId = ref(guardian)
  const profileId = ref(20)
  const profilesReady = ref(false)
  const page = ref('home')
  wrapper = mount(defineComponent({
    setup() {
      flow = provideOnboarding({ accountId, profileId, profiles: [profile, sibling], profilesReady, page,
        navigate: target => { page.value = target } })
      return () => [
        h(GuideEntry), h(OnboardingOverlay),
        request && page.value === 'profile'
          ? h(YayaConsentPanel, { key: profileId.value, profileId: profileId.value, request, guided: true, compact: true })
          : null,
      ]
    },
  }), { attachTo: document.body })
  function select() { flow.explore(); return flow.useProfile(profileId.value) }
  return { flow, accountId, profileId, profilesReady, page, select }
}

beforeEach(() => { localStorage.clear(); guardian += 1 })
afterEach(() => wrapper?.unmount())

describe('guided co-reading', () => {
  it('updates the mounted provider after confirmed registration and clears only its stale progress', async () => {
    localStorage.setItem('zhiya.onboarding.v1.' + guardian, JSON.stringify({ status: 'COMPLETED' }))
    localStorage.setItem('zhiya.onboarding.v1.' + guardian + '.20', JSON.stringify({ status: 'COMPLETED' }))
    localStorage.setItem('zhiya.onboarding.v1.999.20', JSON.stringify({ status: 'COMPLETED' }))
    const { flow, profilesReady } = setup()
    expect(flow.profileProgress.value).toBe('COMPLETED')
    initializeOnboarding(guardian)
    expect(flow.overlay.value).toBeNull()
    profilesReady.value = true
    expect(flow.overlay.value).toBe('welcome')
    expect(flow.profileProgress.value).toBe('NOT_STARTED')
    expect(localStorage.getItem('zhiya.onboarding.v1.999.20')).not.toBeNull()
    await nextTick()
  })

  it('opens the common guide on the current route, preserves the paused step and hides the entry when signed out', async () => {
    const { flow, page, accountId, profilesReady } = setup()
    initializeOnboarding(guardian)
    profilesReady.value = true
    flow.pause()
    page.value = 'library'
    await nextTick()
    await wrapper.get('[data-guide=header-help]').trigger('click')
    expect(document.querySelector('[role=dialog]').textContent).toContain('芽芽智能共读授权')
    expect(page.value).toBe('library')
    const dialog = new DOMWrapper(document.querySelector('[role=dialog]'))
    await dialog.get('[aria-label=关闭使用指南]').trigger('click')
    expect(page.value).toBe('library')
    flow.resume()
    expect(flow.overlay.value).toBe('welcome')
    accountId.value = null
    await nextTick()
    expect(wrapper.find('[data-guide=header-help]').exists()).toBe(false)
  })

  it('skips a valid eligible consent for that profile and preserves isolation after switching', async () => {
    const request = vi.fn(async path => ({ data: path.includes('/20/') ? grant : consent }))
    const { flow, profileId, page, accountId, select } = setup(request)
    expect(select()).toBe(true)
    await flushPromises()
    expect(page.value).toBe('library')
    expect(flow.bookHint.value).toBe('cover')
    profileId.value = 21
    expect(flow.choosing.value).toBe(false)
    expect(select()).toBe(true)
    await flushPromises()
    expect(page.value).toBe('profile')
    expect(flow.consenting.value).toBe(true)
    expect(wrapper.get('[data-consent-state]').attributes('data-consent-state')).toBe('NOT_GRANTED')
    flow.continueToBooks()
    expect(flow.bookHint.value).toBe('cover')
    profileId.value = 20
    flow.markBookHint('detail')
    profileId.value = 21
    expect(flow.bookHint.value).toBe('cover')
    accountId.value = 999
    expect(flow.choosing.value).toBe(false)
    expect(flow.account.value.status).toBe('NOT_STARTED')
  })

  it('requires verified server state after consent and keeps the guide on the profile when the reread fails', async () => {
    const request = vi.fn()
      .mockResolvedValueOnce({ data: { ...consent, status: 'EXPIRED' } })
      .mockResolvedValueOnce({ data: grant })
      .mockRejectedValueOnce(new Error('暂时无法确认授权'))
    const { flow, page, select } = setup(request)
    select()
    await flushPromises()
    expect(wrapper.get('[role=status]').text()).toContain('已过期')
    await wrapper.get('.consent-manage').trigger('click')
    await wrapper.get('.consent-details [aria-haspopup=dialog]').trigger('click')
    const dialog = new DOMWrapper(document.querySelector('.consent-dialog'))
    await dialog.get('input').setValue(true)
    await dialog.get('form').trigger('submit')
    await flushPromises()
    expect(request.mock.calls.map(([, options]) => options.method)).toEqual(['GET', 'PUT', 'GET'])
    expect(wrapper.get('[role=alert]').text()).toContain('暂时无法确认授权')
    expect(page.value).toBe('profile')
    expect(flow.consenting.value).toBe(true)
  })

  it('keeps older completed and in-progress records, and requires a matching READY report', () => {
    localStorage.setItem('zhiya.onboarding.v1.' + guardian + '.20', JSON.stringify({ status: 'IN_PROGRESS', step: 'books', booksSeen: true }))
    localStorage.setItem('zhiya.onboarding.v1.' + guardian + '.21', JSON.stringify({ status: 'COMPLETED' }))
    const { flow, profileId } = setup()
    expect(flow.bookHint.value).toBe('detail')
    flow.observeSession({ ...session, preview: true })
    expect(flow.choosing.value).toBe(true)
    flow.observeSession(session)
    expect(flow.activeTip(session)).toBe(0)
    flow.nextTip(session)
    expect(flow.activeTip(session)).toBe(1)
    flow.observeSession(session, [{ eventType: 'ANSWER', inputText: '我看到荷叶' }])
    expect(flow.activeTip(session)).toBe(2)
    const finished = { ...session, status: 'FINISHED' }
    flow.observeReport(finished, { status: 'PENDING' })
    flow.observeReport({ ...finished, readingSessionId: 99 }, { status: 'READY' })
    expect(flow.showSummary(finished)).toBe(false)
    flow.observeReport(finished, { status: 'READY' })
    expect(flow.showSummary(finished)).toBe(true)
    flow.complete(finished)
    expect(flow.profileProgress.value).toBe('COMPLETED')
    flow.restart()
    profileId.value = 21
    expect(flow.profileProgress.value).toBe('COMPLETED')
  })
})
