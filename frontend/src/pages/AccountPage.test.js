import { afterEach, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import AccountPage from './AccountPage.vue'
import { recordPlanActivity } from '../data/readingPlan'
import { playUiSound } from '../utils/uiSound'

vi.mock('../utils/uiSound', () => ({ playUiSound: vi.fn() }))

const render = (section, overrides = {}) => mount(AccountPage, {
  props: {
    section,
    auth: { nickname: '家长甲', account: 'guardian' },
    totals: {},
    saveProfileAction: vi.fn(),
    ...overrides,
  },
})

afterEach(() => localStorage.clear())

it('plays profile and plan success only after writes, leaving invalid input silent', async () => {
  let acknowledge
  const saveProfileAction = vi.fn(() => new Promise(resolve => { acknowledge = resolve }))
  const profile = render('children', { auth: { authenticated: true }, saveProfileAction })
  const plan = render('plan')
  try {
    await profile.get('.account-title button').trigger('click')
    expect(playUiSound.mock.calls).toEqual([['open']])
    await profile.get('.profile-form').trigger('submit')
    expect(playUiSound.mock.calls).toEqual([['open']])
    acknowledge({ childProfileId: 13 })
    await flushPromises()
    expect(playUiSound.mock.calls).toEqual([['open'], ['success']])
    const minutes = plan.get('.plan-form input')
    await minutes.setValue('0')
    await plan.get('.plan-form').trigger('submit')
    expect(playUiSound).toHaveBeenCalledTimes(2)
    await minutes.setValue('18')
    await plan.get('.plan-form').trigger('submit')
    expect(playUiSound).toHaveBeenLastCalledWith('success')
    await plan.get('.plan-form').trigger('submit')
    expect(playUiSound).toHaveBeenCalledTimes(3)
  } finally {
    profile.unmount()
    plan.unmount()
  }
})

it('shows the owned profile consent controls and requires an unchecked confirmation', async () => {
  const consent = { status: 'NOT_GRANTED', expiresAt: null, noticeVersion: 'yaya-parent-v2', durationDays: 30, deploymentEligible: true }
  const fetch = vi.fn(async (_, { method }) => Response.json({
    data: method === 'PUT' ? { ...consent, status: 'ACTIVE', grantedAt: Date.now(),
      grantedNoticeVersion: consent.noticeVersion, expiresAt: Date.now() + 86_400_000 } : consent,
  }))
  vi.stubGlobal('fetch', fetch)
  const wrapper = render('children', { profiles: [{ childProfileId: 13, nickname: '合成档案' }] })
  try {
    await wrapper.findAll('.child-card button').find(button => button.text() === '编辑').trigger('click')
    await flushPromises()
    const panel = wrapper.get('[aria-label="芽芽智能共读授权"]')
    expect(panel.get('[role=status]').text()).toContain('未授权')
    expect(panel.text()).not.toContain('智能回应暂未开通')
    const opener = panel.get('button[aria-haspopup=dialog]')
    await opener.trigger('click')
    const openDialog = () => new DOMWrapper(document.body.querySelector('.consent-dialog'))
    const firstDialog = openDialog()
    expect(firstDialog.text()).toContain('仅适用于芽芽 2.0')
    expect(firstDialog.get('form').element.parentElement.closest('form')).toBeNull()
    expect(firstDialog.get('input[type=checkbox]').element.checked).toBe(false)
    expect(firstDialog.get('button[type=submit]').element.disabled).toBe(true)
    await firstDialog.get('input[type=checkbox]').setValue(true)
    await firstDialog.get('button[type=button]').trigger('click')
    expect(document.body.querySelector('.consent-dialog')).toBeNull()
    expect(fetch.mock.calls.every(([, options]) => options.method === 'GET')).toBe(true)
    await opener.trigger('click')
    const secondDialog = openDialog()
    expect(secondDialog.get('input[type=checkbox]').element.checked).toBe(false)
    await secondDialog.get('input[type=checkbox]').setValue(true)
    await secondDialog.get('form').trigger('submit')
    await flushPromises()
    expect(fetch).toHaveBeenLastCalledWith('/api/v1/child-profiles/13/yaya-consent', expect.objectContaining({
      method: 'PUT', body: JSON.stringify({ confirmed: true, noticeVersion: 'yaya-parent-v2' }),
    }))
    expect(panel.get('[role=status]').text()).toContain('已授权')
    expect(panel.text()).not.toContain('智能回应暂未开通')
    expect(panel.text()).toContain('有效至')
    expect(document.body.querySelector('.consent-dialog')).toBeNull()
    expect(wrapper.get('form.profile-form').exists()).toBe(true)
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
})

it.each([null, 'yaya-parent-v1'])('can confirm an active legacy notice (%s) and still revoke', async oldVersion => {
  const expiresAt = Date.now() + 86_400_000
  const consent = { status: 'ACTIVE', expiresAt, noticeVersion: 'yaya-parent-v2', durationDays: 30,
    deploymentEligible: true, grantedAt: oldVersion ? Date.now() - 1000 : null, grantedNoticeVersion: oldVersion }
  const fetch = vi.fn(async (_, { method }) => Response.json({ data: method === 'PUT'
    ? { ...consent, grantedAt: Date.now(), grantedNoticeVersion: consent.noticeVersion } : consent }))
  vi.stubGlobal('fetch', fetch)
  const wrapper = render('children', { profiles: [{ childProfileId: 13, nickname: '合成档案' }] })
  try {
    await wrapper.findAll('.child-card button').find(button => button.text() === '编辑').trigger('click')
    await flushPromises()
    const panel = wrapper.get('[aria-label="芽芽智能共读授权"]')
    expect(panel.text()).toContain('撤回授权')
    await panel.get('button[aria-haspopup=dialog]').trigger('click')
    const dialog = new DOMWrapper(document.body.querySelector('.consent-dialog'))
    expect(dialog.get('button[type=submit]').text()).toBe('补确认当前说明')
    expect(dialog.get('button[type=submit]').element.disabled).toBe(true)
    await dialog.get('input[type=checkbox]').setValue(true)
    await dialog.get('form').trigger('submit')
    await flushPromises()
    expect(fetch).toHaveBeenLastCalledWith('/api/v1/child-profiles/13/yaya-consent', expect.objectContaining({
      method: 'PUT', body: JSON.stringify({ confirmed: true, noticeVersion: consent.noticeVersion }),
    }))
    expect(document.body.querySelector('.consent-dialog')).toBeNull()
    expect(panel.text()).toContain('撤回授权')
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
})

it.each([
  ['{', ['15', '1', '5']],
  ['null', ['15', '1', '5']],
  ['{"minutes":20,"books":9}', ['20', '1', '5']],
  ['{"minutes":45,"books":3,"weekly":6}', ['45', '3', '6']],
])('loads valid reading plan fields and defaults the rest (%s)', (raw, expected) => {
  localStorage.setItem('zhiya.plan', raw)
  const wrapper = render('plan')
  try {
    expect(wrapper.findAll('.plan-form input').map(({ element }) => element.value)).toEqual(expected)
  } finally {
    wrapper.unmount()
  }
})

it('refreshes the saved plan progress when visible again after midnight', async () => {
  vi.useFakeTimers()
  const evening = new Date(2026, 10, 21, 23, 30)
  vi.setSystemTime(evening)
  recordPlanActivity('8.2', evening.getTime(), 5 * 60_000, 55)
  const wrapper = render('plan', {
    auth: { accountId: 8 }, activeProfileId: 2,
    profiles: [{ childProfileId: 2, preferredMinutes: 15 }],
  })
  const values = () => wrapper.findAll('.stat-card strong').map(item => item.text())
  try {
    expect(values()).toEqual(['5/15', '1/1', '1/5'])
    vi.setSystemTime(new Date(2026, 10, 22, 1))
    document.dispatchEvent(new Event('visibilitychange'))
    await wrapper.vm.$nextTick()
    expect(values()).toEqual(['0/15', '0/1', '1/5'])
  } finally {
    wrapper.unmount()
    vi.useRealTimers()
  }
})

it('displays account identity without a nickname form and still emits sign-out', async () => {
  const wrapper = render('profile')
  try {
    expect(wrapper.find('form').exists()).toBe(false)
    const [nickname, account] = wrapper.findAll('.profile-form input')
    expect(nickname.element.value).toBe('家长甲')
    expect(account.element.value).toBe('guardian')
    expect(nickname.element.readOnly && account.element.readOnly).toBe(true)
    await wrapper.get('.profile-form button').trigger('click')
    expect(wrapper.emitted('sign-out')).toHaveLength(1)
  } finally {
    wrapper.unmount()
  }
})
