import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App.vue'
import MobileWorkshop from './components/MobileWorkshop.vue'
import ReaderView from './components/ReaderView.vue'

const session = (id, versionId) => ({
  readingSessionId: id, storyVersionId: versionId, currentPage: 4,
  visitedPageNumbers: [4], revision: 3, status: 'IN_PROGRESS',
})
const story = {
  storyVersionId: 700, title: '服务端绘本', coverRef: 'asset-700-cover',
  pages: [
    { pageNumber: 4, text: '第一幕。', imageRef: 'asset-700-page-4', defaultNextPageNumber: 9 },
    { pageNumber: 9, text: '最后一幕。', imageRef: null, defaultNextPageNumber: null },
  ],
  branches: [],
}
const json = (data, status = 200) => new Response(JSON.stringify({ data }), { status, headers: { 'Content-Type': 'application/json' } })
const jobsPath = '/api/v1/story-generation-jobs'
const queued = () => json({ jobId: 7, phase: 'TEXT', status: 'RUNNING' }, 202)
const completed = result => json({ jobId: 7, phase: 'DONE', status: 'SUCCEEDED', result })
const child = { childProfileId: 13, nickname: '安安', ageBand: 'AGE_4_5', interests: ['动物', '自然'] }
let wrapper

function login(cookie) {
  document.cookie = `zhiya_csrf=${cookie}; path=/`
  window.dispatchEvent(new Event('focus'))
}

function mountApp(handler, props = {}) {
  const fetch = vi.fn(handler)
  vi.stubGlobal('fetch', fetch)
  wrapper = mount(App, { props, global: { stubs: { ReaderView: true } } })
  return fetch
}

afterEach(() => {
  wrapper?.unmount()
  window.history.replaceState(null, '', location.pathname)
  document.cookie = 'zhiya_csrf=; Max-Age=0; path=/'
  localStorage.clear()
  vi.unstubAllGlobals()
})

describe('mobile live mode', () => {
  it('opens the native workshop with the current session when the reader requests a continuation', async () => {
    login('continue-from-reader')
    window.history.replaceState(null, '', '#reader/55')
    const snapshot = { ...session(55, 700), mode: 'PARENT_CHILD', sourceType: 'ORIGINAL', childProfileId: child.childProfileId }
    const fetch = mountApp(async path => {
      if (path === '/api/v1/child-profiles') return json({ items: [child] })
      if (path === '/api/v1/auth/sessions/current') return json({ accountId: 8, role: 'GUARDIAN' })
      if (path === '/api/v1/reading-sessions/55') return json({ session: snapshot, events: [], report: null })
      if (path === '/api/v1/story-versions/700') return json({ ...story, status: 'APPROVED_PRIVATE' })
      if (path === jobsPath) return queued()
      if (path === jobsPath + '/7') return completed({ ...story, status: 'PENDING_REVIEW',
        checkResults: { structurePassed: true, safetyPassed: true, licensePassed: true } })
      return json({ items: [] })
    }, { publicSite: true })
    await flushPromises()
    wrapper.getComponent(ReaderView).vm.$emit('continue-story', 55)
    await vi.dynamicImportSettled()
    await flushPromises()
    expect(location.hash).toBe('#workshop/continue/55')
    expect(wrapper.get('.bottom-nav button.active').text()).toBe('原创故事')
    expect(wrapper.get('.continuation-card').text()).toContain('第 2 页')
    expect(wrapper.get('.continuation-card').text()).toContain(child.nickname)
    expect(fetch.mock.calls.some(([, options]) => options?.method === 'POST')).toBe(false)

    window.history.back()
    await vi.waitFor(() => expect(wrapper.findComponent(ReaderView).exists()).toBe(true))
    Object.assign(snapshot, { currentPage: 9, visitedPageNumbers: [4, 9], revision: 4 })
    wrapper.getComponent(ReaderView).vm.$emit('continue-story', 55)
    await flushPromises()
    expect(wrapper.get('.continuation-card').text()).toContain('第 3 页')
    await wrapper.get('input[value="NONE"]').setValue(true)
    await wrapper.get('.workshop-form').trigger('submit')
    await flushPromises()
    const generation = fetch.mock.calls.find(([path, options]) => path === jobsPath && options.method === 'POST')
    expect(JSON.parse(generation[1].body)).toMatchObject({ sourceReadingSessionId: 55, expectedRevision: 4 })
    await vi.waitFor(() => expect(wrapper.find('.draft-reset').exists()).toBe(true), { timeout: 3000 })

    window.history.back()
    await vi.waitFor(() => expect(wrapper.findComponent(ReaderView).exists()).toBe(true))
    Object.assign(snapshot, { currentPage: 4, visitedPageNumbers: [4, 9, 4], revision: 5 })
    wrapper.getComponent(ReaderView).vm.$emit('continue-story', 55)
    await flushPromises()
    await wrapper.get('.draft-reset').trigger('click')
    await flushPromises()
    expect(wrapper.get('.continuation-card').text()).toContain('第 4 页')
    await wrapper.get('input[value="NONE"]').setValue(true)
    await wrapper.get('.workshop-form').trigger('submit')
    await flushPromises()
    const latest = fetch.mock.calls.filter(([path, options]) => path === jobsPath && options.method === 'POST').at(-1)
    expect(JSON.parse(latest[1].body)).toMatchObject({ sourceReadingSessionId: 55, expectedRevision: 5 })
    await vi.waitFor(() => expect(wrapper.find('.draft-reset').exists()).toBe(true), { timeout: 3000 })
  })

  it('keeps the continuation address when the mobile workshop asks for sign-in', async () => {
    window.history.replaceState(null, '', '#workshop/continue/55')
    mountApp(async path => {
      if (path === '/api/v1/auth/sessions/current') return json(null, 401)
      return json({ items: [] })
    })
    await wrapper.get('.mode-mini').trigger('click')
    await vi.dynamicImportSettled()
    await flushPromises()
    const href = wrapper.get('.mobile-main a').attributes('href')
    expect(new URL(href, location.origin).searchParams.get('mobileRoute')).toBe('#workshop/continue/55')
  })

  it('preserves the same continuation address when the mobile profile request expires', async () => {
    const replace = vi.fn()
    vi.stubGlobal('location', { hash: '#workshop/continue/55', replace })
    mountApp(async path => path === '/api/v1/child-profiles' ? json(null, 401) : json({ items: [] }), { publicSite: true })
    await flushPromises()
    expect(replace).toHaveBeenCalledWith('/?entry=mobile&mobileRoute=%23workshop%2Fcontinue%2F55#auth')
  })

  it.each([false, true])('runs approval and native reading in the original tab with multiple profiles: %s', async multiple => {
    const csrf = multiple ? 'workshop-multiple-csrf' : 'workshop-csrf'
    login(csrf)
    const draft = { ...story, versionNumber: 1, title: '海边的蓝纽扣', ageBand: child.ageBand, status: 'PENDING_REVIEW',
      checkResults: { structurePassed: true, safetyPassed: true, licensePassed: true } }
    const approved = { ...draft, status: 'APPROVED_PRIVATE' }
    let saved = null
    const fetch = mountApp(async (path, options) => {
      if (path === '/api/v1/child-profiles') return json({ items: multiple ? [child, { ...child, childProfileId: 25, nickname: '乐乐' }] : [child] })
      if (path === '/api/v1/auth/sessions/current') return json({ accountId: 8, role: 'GUARDIAN' })
      if (path === jobsPath && options.method === 'POST') return queued()
      if (path === jobsPath + '/7') {
        saved = draft
        return completed(draft)
      }
      if (path.startsWith('/api/v1/story-generations?')) return json({ items: saved ? [saved] : [], hasMore: false })
      if (path === '/api/v1/story-generations/700') return json(draft)
      if (path === '/api/v1/story-versions/700/approvals') return json(approved)
      if (path === '/api/v1/story-versions/700') return json(approved)
      return json({ items: [] })
    }, { publicSite: true })
    await flushPromises()
    const tabs = () => wrapper.findAll('.bottom-nav button')
    const expectedTabs = tabs().map(tab => tab.text())
    const header = wrapper.get('.app-header').element
    await tabs()[2].trigger('click')
    await vi.dynamicImportSettled()
    await flushPromises()
    expect(wrapper.findComponent(MobileWorkshop).exists()).toBe(true)
    expect(wrapper.get('.mobile-main h1').text()).toBe('创作工坊')
    expect(wrapper.findAll('main')).toHaveLength(1)
    expect(wrapper.find('a[href="/#workshop"]').exists()).toBe(false)
    await wrapper.get('.quick-entry').trigger('click')
    expect(wrapper.get('.mobile-main h1').text()).toBe('快速创作')
    await wrapper.get('button[aria-label="返回创作工坊"]').trigger('click')
    await wrapper.get('.free-entry').trigger('click')
    await wrapper.get('#workshop-free-brief').setValue('小海獭把蓝纽扣递给小螃蟹。')
    await wrapper.get('input[value="NONE"]').setValue(true)
    await wrapper.get('.workshop-form').trigger('submit')
    await flushPromises()
    const [, options] = fetch.mock.calls.find(([path, options]) => path === jobsPath && options.method === 'POST')
    expect(options.headers.get('X-CSRF-Token')).toBe(csrf)
    expect(JSON.parse(options.body)).toMatchObject({ creationMode: 'FREE', creativeBrief: '小海獭把蓝纽扣递给小螃蟹。' })
    await vi.waitFor(() => expect(wrapper.get('.mobile-main h1').text()).toContain(draft.title), { timeout: 3000 })
    await wrapper.get('button[aria-label="返回创作工坊"]').trigger('click')
    await flushPromises()
    await wrapper.get('.creation-status').trigger('click')
    await flushPromises()
    expect(fetch.mock.calls.some(([path]) => path === '/api/v1/story-generations/700')).toBe(true)
    await wrapper.get('.studio-thumbnails button:nth-child(2)').trigger('click')
    expect(wrapper.get('.studio-review-copy').text()).toContain('最后一幕。')
    for (const thumb of wrapper.findAll('.studio-thumbnails button')) {
      await thumb.trigger('click')
      await wrapper.get('.approval-check input').setValue(true)
    }
    await wrapper.get('.approval-panel .primary').trigger('click')
    await flushPromises()
    expect(wrapper.get('.approved-panel h2').text()).toBe('故事已经可以阅读了')
    expect(location.hash).toBe('#original')
    expect(wrapper.get('.app-header').element).toBe(header)
    expect(tabs().map(tab => tab.text())).toEqual(expectedTabs)
    expect(tabs()[2].classes()).toContain('active')
    if (multiple) {
      expect(wrapper.findComponent(ReaderView).exists()).toBe(false)
      await wrapper.get('.approved-actions select').setValue('25')
    } else {
      await wrapper.get('.approved-actions .primary').trigger('click')
    }
    await flushPromises()
    const reader = wrapper.getComponent(ReaderView)
    expect(reader.props()).toMatchObject({ storyVersionId: 700, childProfileId: multiple ? 25 : child.childProfileId, exitLabel: '返回创作工坊' })
    reader.vm.$emit('exit')
    await flushPromises()
    expect(wrapper.get('.approved-panel h2').text()).toBe('故事已经可以阅读了')
  })

  it('reopens the switched session after a book load failure without switching again', async () => {
    window.history.replaceState(null, '', '#original')
    login('workshop-switch-retry')
    const draft = { ...story, status: 'PENDING_REVIEW',
      continuation: { sourceReadingSessionId: 55, sourceRevision: 3, resumePageNumber: 4 },
      checkResults: { structurePassed: true, safetyPassed: true, licensePassed: true } }
    let bookUnavailable = true
    const fetch = mountApp(async (path, options) => {
      if (path === '/api/v1/auth/sessions/current') return json({ accountId: 8, role: 'GUARDIAN' })
      if (path === '/api/v1/child-profiles') return json({ items: [child] })
      if (path.startsWith('/api/v1/story-generations?')) return json({ items: [draft], hasMore: false })
      if (path === '/api/v1/story-generations/700') return json(draft)
      if (path === '/api/v1/story-versions/700/approvals') return json({ ...draft, status: 'APPROVED_PRIVATE' })
      if (path === '/api/v1/reading-sessions/55') return json({ session: { ...session(55, 699), childProfileId: 13 } })
      if (path === '/api/v1/reading-sessions' && options.method === 'POST') return json(session(77, 700), 201)
      if (path === '/api/v1/reading-sessions/77') return json({ session: session(77, 700), events: [], report: null })
      if (path === '/api/v1/story-versions/700') return bookUnavailable ? json(null, 503) : json(story)
      return json({ items: [] })
    }, { publicSite: true })
    await vi.dynamicImportSettled()
    await flushPromises()
    await wrapper.get('.creation-status').trigger('click')
    await flushPromises()
    for (const thumb of wrapper.findAll('.studio-thumbnails button')) {
      await thumb.trigger('click')
      await wrapper.get('.approval-check input').setValue(true)
    }
    await wrapper.get('.approval-panel .primary').trigger('click')
    await flushPromises()
    await wrapper.get('.approved-actions .primary').trigger('click')
    await flushPromises()
    expect(wrapper.get('.inline-error').text()).toBeTruthy()
    bookUnavailable = false
    await wrapper.get('.approved-actions .primary').trigger('click')
    await flushPromises()
    expect(wrapper.getComponent(ReaderView).props('initialSessionId')).toBe(77)
    expect(fetch.mock.calls.filter(([path, options]) => path === '/api/v1/reading-sessions' && options.method === 'POST')).toHaveLength(1)
  })

  it('reloads the source and regenerates a reopened continuation inside the original tab', async () => {
    window.history.replaceState(null, '', '#original')
    login('workshop-continuation')
    const draft = { ...story, versionNumber: 2, status: 'PENDING_REVIEW',
      continuation: { sourceReadingSessionId: 55, sourceRevision: 2, sourceVisitedPageNumbers: [1], resumePageNumber: 2 },
      checkResults: { structurePassed: true, safetyPassed: true, licensePassed: true } }
    let submitted
    mountApp(async (path, options) => {
      if (path === '/api/v1/auth/sessions/current') return json({ accountId: 8, role: 'GUARDIAN' })
      if (path === '/api/v1/child-profiles') return json({ items: [child] })
      if (path.startsWith('/api/v1/story-generations?')) return json({ items: [draft], hasMore: false })
      if (path === '/api/v1/story-generations/700') return json(draft)
      if (path === '/api/v1/reading-sessions/55') return json({ session: {
        ...session(55, 699), mode: 'PARENT_CHILD', sourceType: 'ORIGINAL', childProfileId: 7,
        currentPage: 2, visitedPageNumbers: [1, 2], revision: 8,
      } })
      if (path === '/api/v1/story-versions/699') return json({ ...story, storyVersionId: 699, status: 'APPROVED_PRIVATE' })
      if (path === jobsPath && options.method === 'POST') {
        submitted = JSON.parse(options.body)
        return queued()
      }
      if (path === jobsPath + '/7') return completed(draft)
      return json({ items: [] })
    }, { publicSite: true })
    await vi.dynamicImportSettled()
    await flushPromises()
    await wrapper.get('.creation-status').trigger('click')
    await flushPromises()
    await wrapper.get('.draft-reset').trigger('click')
    await vi.waitFor(() => expect(wrapper.get('.continuation-card').text()).toContain('第 3 页'))
    expect(wrapper.get('.bottom-nav button.active').text()).toContain('原创故事')
    expect(submitted).toBeUndefined()
    await wrapper.get('input[value="NONE"]').setValue(true)
    await wrapper.get('.workshop-form').trigger('submit')
    await flushPromises()
    expect(submitted).toMatchObject({ sourceReadingSessionId: 55, expectedRevision: 8 })
    expect(submitted).not.toHaveProperty('ageBand')
    await vi.waitFor(() => expect(wrapper.find('.draft-reset').exists()).toBe(true), { timeout: 3000 })
  })

  it('does not show the former guardian’s workshop response after the mobile account changes', async () => {
    window.history.replaceState(null, '', '#original')
    login('workshop-first')
    let accountId = 10
    let finishGeneration
    const generation = new Promise(resolve => { finishGeneration = resolve })
    const fetch = mountApp(async (path, options) => {
      if (path === '/api/v1/auth/sessions/current') return json({ accountId, role: 'GUARDIAN' })
      if (path === '/api/v1/child-profiles') return json({ items: [child] })
      if (path === jobsPath && options.method === 'POST') return generation
      return json({ items: [], hasMore: false })
    }, { publicSite: true })
    await vi.dynamicImportSettled()
    await flushPromises()
    await wrapper.get('.quick-entry').trigger('click')
    await wrapper.get('input[value="NONE"]').setValue(true)
    await wrapper.get('.workshop-form').trigger('submit')
    expect(fetch.mock.calls.some(([path, options]) => path === jobsPath && options.method === 'POST')).toBe(true)

    accountId = 11
    login('workshop-second')
    await flushPromises()
    finishGeneration(completed({ ...story, title: '第一位家长的草稿', status: 'PENDING_REVIEW' }))
    await flushPromises()
    expect(wrapper.get('.mobile-main h1').text()).toBe('创作工坊')
    expect(wrapper.get('.creations-empty').text()).toBe('还没有创作绘本。')
    expect(wrapper.text()).not.toContain('第一位家长的草稿')
  })

  it('uses the same consent states and can revoke with the current guardian credentials', async () => {
    login('consent-csrf')
    const consent = { status: 'ACTIVE', expiresAt: Date.now() + 86_400_000, noticeVersion: 'yaya-parent-v2',
      grantedAt: Date.now(), grantedNoticeVersion: 'yaya-parent-v2', durationDays: 30, deploymentEligible: true }
    const fetch = mountApp(async (path, options) => {
      if (path === '/api/v1/child-profiles') return json({ items: [child] })
      if (path.endsWith('/yaya-consent')) {
        return json(options.method === 'DELETE' ? { ...consent, status: 'NOT_GRANTED', expiresAt: null } : consent)
      }
      return json({ items: [] })
    }, { publicSite: true })
    await flushPromises()
    await wrapper.get('button[aria-label="家长中心"]').trigger('click')
    await flushPromises()
    const panel = wrapper.get('[aria-label="芽芽智能共读授权"]')
    expect(panel.get('[role=status]').text()).toContain('已授权')
    expect(panel.text()).toContain('有效至')
    expect(panel.text()).not.toContain('智能回应暂未开通')
    await panel.get('button[aria-haspopup=dialog]').trigger('click')
    const dialog = new DOMWrapper(document.body.querySelector('.consent-dialog'))
    expect(dialog.text()).toContain('Qwen3.8-Flash')
    expect(dialog.text()).toContain('仅适用于芽芽 2.0')
    expect(dialog.find('form').exists()).toBe(false)
    await dialog.get('button').trigger('click')
    await panel.findAll('button').find(button => button.text() === '撤回授权').trigger('click')
    await flushPromises()
    const [path, options] = fetch.mock.calls.find(([, options]) => options?.method === 'DELETE')
    expect(path).toBe('/api/v1/child-profiles/13/yaya-consent')
    expect(options.headers.get('X-CSRF-Token')).toBe('consent-csrf')
    expect(panel.get('[role=status]').text()).toContain('未授权')
    expect(panel.text()).not.toContain('智能回应暂未开通')
    await panel.get('button[aria-haspopup=dialog]').trigger('click')
    const regrantDialog = new DOMWrapper(document.body.querySelector('.consent-dialog'))
    expect(regrantDialog.get('input[type=checkbox]').element.checked).toBe(false)
  })

  it('restores the book and reading snapshot from their addresses without creating a session', async () => {
    window.history.replaceState(null, '', '#book/700')
    const snapshot = { session: session(73, 700), events: [], report: null }
    const fetch = mountApp(async path => {
      if (path === '/api/v1/story-versions/700') return json(story)
      if (path === '/api/v1/reading-sessions/73') return json(snapshot)
      if (path === '/api/v1/child-profiles') return json({ items: [child] })
      return json({ items: [] })
    }, { publicSite: true })
    await flushPromises()
    expect(wrapper.get('.profile-card h1').text()).toBe(story.title)

    window.history.pushState(null, '', '#reader/73')
    window.dispatchEvent(new Event('popstate'))
    await flushPromises()
    expect(wrapper.getComponent(ReaderView).props('initialSnapshot')).toEqual(snapshot)
    expect(fetch.mock.calls.some(([, options]) => options?.method === 'POST')).toBe(false)

    window.history.pushState(null, '', '#library')
    window.dispatchEvent(new Event('popstate'))
    await flushPromises()
    expect(wrapper.findComponent(ReaderView).exists()).toBe(false)
    expect(wrapper.get('input[type=search]').exists()).toBe(true)
  })

  it('keeps the offline demo selection separate from a live detail', async () => {
    mountApp(async path => {
      if (path === '/api/v1/story-versions/700') return json(story)
      if (path === '/api/v1/child-profiles') return json({ items: [child] })
      if (path.includes('/storybooks?')) return json({ items: [story] })
      return json({ items: [] })
    })
    await wrapper.get('.mode-mini').trigger('click')
    await flushPromises()
    await wrapper.get('.library-phone-card').trigger('click')
    await flushPromises()
    expect(wrapper.get('.profile-card h1').text()).toBe(story.title)

    await wrapper.get('.mobile-context-actions .text-button').trigger('click')
    await wrapper.get('.mode-mini').trigger('click')
    await wrapper.findAll('.bottom-nav button')[1].trigger('click')
    expect(wrapper.get('.library-start-bar').text()).not.toContain(story.title)
  })

  it('shows the exact API age range and author on the public mobile card', async () => {
    mountApp(async path => {
      if (path.endsWith('/child-profiles')) return json({ items: [] })
      if (path.includes('/storybooks?')) return json({ items: [{
        ...story, ageMin: 3, ageMax: 5, ageBand: 'AGE_3_4', author: '抹大拉（笔名）',
      }] })
      throw new Error(path)
    }, { publicSite: true })
    await flushPromises()
    const metadata = wrapper.get('.library-phone-card small').text()
    expect(metadata).toContain('3–5 岁')
    expect(metadata).toContain('抹大拉（笔名）')
  })

  it('opens a real book after switching the child on the redesigned profile page', async () => {
    mountApp(async path => {
      if (path.endsWith('/child-profiles')) return json({ items: [
        { childProfileId: 13, nickname: '安安' }, { childProfileId: 25, nickname: '乐乐' },
      ] })
      if (path.includes('/storybooks?')) return json({ items: [story] })
      if (path.endsWith('/story-versions/700')) return json(story)
      throw new Error(path)
    }, { publicSite: true })
    await flushPromises()
    expect(wrapper.find('input[type="number"]').exists()).toBe(false)
    expect(wrapper.find('.mobile-main > select').exists()).toBe(false)
    expect(wrapper.get('.library-phone-card').element.disabled).toBe(false)

    await wrapper.get('.avatar-button').trigger('click')
    const profileSelect = wrapper.get('.mobile-account-profile-select select')
    expect(profileSelect.element.value).toBe('13')
    await profileSelect.setValue('25')
    expect(localStorage.getItem('zhiya.activeProfileId')).toBe('25')

    await wrapper.findAll('.bottom-nav button')[1].trigger('click')
    await flushPromises()
    await wrapper.get('.library-phone-card').trigger('click')
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text() === '开始阅读').trigger('click')
    await flushPromises()
    expect(wrapper.getComponent(ReaderView).props()).toMatchObject({ childProfileId: 25, storyVersionId: 700 })
  })

  it('clears the previous family selection on cross-tab login and offers profile creation for an empty account', async () => {
    login('guardian-a')
    mountApp(async path => {
      if (path.endsWith('/child-profiles')) return json({ items: document.cookie.includes('guardian-a')
        ? [{ childProfileId: 42, nickname: '安安' }] : [] })
      return json({ items: [story] })
    }, { publicSite: true })
    await flushPromises()
    await wrapper.get('.avatar-button').trigger('click')
    expect(wrapper.get('.profile-card').text()).toContain('安安')
    document.cookie = 'zhiya_csrf=guardian-b; path=/'
    window.dispatchEvent(new StorageEvent('storage', { key: 'zhiya.account', storageArea: localStorage }))
    await flushPromises()
    expect(wrapper.find('select').exists()).toBe(false)
    expect(wrapper.get('a[href="/?entry=mobile#account/children"]').text()).toContain('创建')
    await wrapper.findAll('.bottom-nav button')[1].trigger('click')
    await flushPromises()
    expect(wrapper.get('.library-phone-card').element.disabled).toBe(false)
  })

  it('uses the selected server profile’s age in the embedded workshop', async () => {
    localStorage.setItem('zhiya.childAvatar.1.25', 'puppy')
    mountApp(async path => {
      if (path.endsWith('/auth/sessions/current')) return json({ role: 'GUARDIAN', accountId: 1 })
      if (path.endsWith('/child-profiles')) return json({ items: [child, { childProfileId: 25, nickname: '乐乐', ageBand: 'AGE_5_6', interests: ['音乐'] }] })
      return json({ items: [story] })
    })
    await wrapper.get('.mode-mini').trigger('click')
    await flushPromises()
    expect(wrapper.find('input[type="number"]').exists()).toBe(false)
    await wrapper.get('.avatar-button').trigger('click')
    expect(wrapper.get('.profile-card').text()).toContain('安安')
    await wrapper.get('.mobile-account-profile-select select').setValue('25')
    expect(wrapper.get('.profile-card').text()).toContain('乐乐')
    expect(wrapper.get('.profile-card').text()).toContain('5–6 岁 · 音乐')
    expect(wrapper.get('.profile-card .profile-avatar-preset').attributes('data-kind')).toBe('child')
    expect(localStorage.getItem('zhiya.activeProfileId')).toBe('25')
    expect(wrapper.findAll('.mobile-family-links a').map(link => link.attributes('href'))).toEqual(
      ['overview', 'profile', 'children', 'shelf', 'growth', 'memory', 'plan'].map(section => '/?entry=mobile#account/' + section),
    )
    await wrapper.findAll('.bottom-nav button')[2].trigger('click')
    await vi.dynamicImportSettled()
    await flushPromises()
    await wrapper.get('.quick-entry').trigger('click')
    expect(wrapper.get('input[name="workshop-age"][value="AGE_5_6"]').element.checked).toBe(true)
  })

  it('restores the version bound by API-013 and keeps real pages and media', async () => {
    const snapshot = { session: session(73, 700), events: [], report: null }
    const fetch = mountApp(async (path) => {
      if (path === '/api/v1/reading-sessions/73') return json(snapshot)
      if (path === '/api/v1/story-versions/700') return json(story)
      if (path.includes('/reading-sessions?')) return json({ items: [session(73, 91)] })
      return json({ items: [] })
    })
    await wrapper.get('.mode-mini').trigger('click')
    await wrapper.findAll('.bottom-nav button')[3].trigger('click')
    await flushPromises()
    await wrapper.get('.record-card button').trigger('click')
    await flushPromises()

    const reader = wrapper.getComponent(ReaderView)
    expect(reader.props('initialSnapshot')).toEqual(snapshot)
    expect(reader.props('storyVersionId')).toBe(700)
    expect(reader.props('book')).toMatchObject({
      title: story.title, cover: '/api/v1/media/asset-700-cover?variant=thumbnail',
      pages: [
        { page: 4, text: '第一幕。', image: '/api/v1/media/asset-700-page-4?variant=reading', defaultNextPageNumber: 9 },
        { page: 9, image: expect.stringContaining('image-placeholder.svg'), defaultNextPageNumber: null },
      ],
    })
    expect(reader.props('book').pages[0].tokens.map((token) => token.char).join('')).toBe('第一幕。')
    expect(fetch.mock.calls.some(([path]) => path === '/api/v1/story-versions/91')).toBe(false)
    reader.vm.$emit('finished', { book: story, session: snapshot.session, report: { summary: '账户数据' } })
    expect(localStorage.length).toBe(0)
    login('different-account')
    await flushPromises()
    expect(wrapper.findComponent(ReaderView).exists()).toBe(false)
  })

  it('reads a real catalog book and surfaces a detail failure without opening the reader', async () => {
    let available = false
    const fetch = mountApp(async (path) => {
      if (path.endsWith('/child-profiles')) return json({ items: [child] })
      if (path.startsWith('/api/v1/storybooks?')) return json({ items: [story] })
      return available ? json(story) : json(null, 404)
    })
    await wrapper.get('.mode-mini').trigger('click')
    await wrapper.findAll('.bottom-nav button')[1].trigger('click')
    await flushPromises()
    await wrapper.get('.library-phone-card').trigger('click')
    await flushPromises()

    expect(fetch.mock.calls.some(([path]) => path === '/api/v1/story-versions/700')).toBe(true)
    expect(wrapper.get('[role="alert"]').text()).toContain('404')
    expect(wrapper.findComponent(ReaderView).exists()).toBe(false)
    available = true
    await wrapper.findAll('button').find(button => button.text() === '重新加载详情').trigger('click')
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text() === '开始阅读').trigger('click')
    await flushPromises()
    expect(wrapper.getComponent(ReaderView).props('storyVersionId')).toBe(700)
    expect(wrapper.getComponent(ReaderView).props('initialSessionId')).toBe(null)
    expect(fetch.mock.calls.some(([path]) => path === '/api/v1/reading-sessions/73')).toBe(false)
  })

  it('paginates history and notices a cookie change when a request settles without an event', async () => {
    login('guardian-a')
    localStorage.setItem('zhiya_vue_reading_records', JSON.stringify([{ title: '旧账户混合记录' }]))
    let replyPageTwo
    const fetch = mountApp(async (path) => {
      const account = document.cookie
      if (path.endsWith('/child-profiles')) return json({ items: [child] })
      if (path.includes('storybooks')) return json({ items: [story] })
      if (path.includes('page=2')) return new Promise((resolve) => { replyPageTwo = resolve })
      return json({ items: account.includes('guardian-a')
        ? Array.from({ length: 20 }, (_, index) => session(100 + index, story.storyVersionId))
        : [{ ...session(888, story.storyVersionId), visitedPageNumbers: [4, 9] }] })
    })
    await wrapper.get('.mode-mini').trigger('click')
    await wrapper.findAll('.bottom-nav button')[3].trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.record-card')).toHaveLength(20)
    expect(wrapper.get('.record-card button').text()).toBe('继续阅读')
    await wrapper.findAll('button').find((button) => button.text() === '加载更多记录').trigger('click')
    expect(fetch.mock.calls.some(([path]) => path === '/api/v1/reading-sessions?page=2&pageSize=20')).toBe(true)

    document.cookie = 'zhiya_csrf=guardian-b; path=/'
    replyPageTwo(json({ items: [session(999, story.storyVersionId)] }))
    await flushPromises()
    expect(wrapper.findAll('.record-card')).toHaveLength(1)
    expect(wrapper.get('.record-card').text()).toContain('2 页 · 进行中')
    await wrapper.get('.mode-mini').trigger('click')
    expect(wrapper.text()).not.toContain('旧账户混合记录')
    expect(wrapper.find('.record-card').exists()).toBe(false)
  })

  it('refreshes unfinished continuation progress and excludes inherited pages', async () => {
    const original = {
      ...session(73, 700), visitedPageNumbers: [1, 2, 3, 4], startPageNumber: 4, carriedPrefixPageCount: 3,
    }
    let latest = original
    const fetch = mountApp(async (path) => {
      if (path.includes('storybooks')) return json({ items: [story] })
      if (path === '/api/v1/story-versions/700') return json(story)
      if (path === '/api/v1/reading-sessions/73') return json({ session: original, events: [], report: null })
      return json({ items: [latest] })
    })
    await wrapper.get('.mode-mini').trigger('click')
    await wrapper.findAll('.bottom-nav button')[3].trigger('click')
    await flushPromises()
    expect(wrapper.get('.record-card').text()).toContain('1 页 · 进行中')
    await wrapper.get('.record-card button').trigger('click')
    await flushPromises()

    latest = { ...original, currentPage: 9, visitedPageNumbers: [1, 2, 3, 4, 9], revision: 4 }
    wrapper.getComponent(ReaderView).vm.$emit('exit')
    await flushPromises()
    await wrapper.findAll('.bottom-nav button')[3].trigger('click')
    await flushPromises()

    expect(wrapper.get('.record-card').text()).toContain('2 页 · 进行中')
    expect(fetch.mock.calls.filter(([path]) => path === '/api/v1/reading-sessions?page=1&pageSize=20')).toHaveLength(2)
  })

  it('PR41 followup shows the finished history summary without requesting restricted story content', async () => {
    const finished = { ...session(73, 700), status: 'FINISHED' }
    const report = { summary: '服务端保存的本次小结', status: 'READY', activities: [] }
    login('guardian-a')
    const fetch = mountApp(async (path) => {
      if (path === '/api/v1/reading-sessions/73') return json({ session: finished, events: [], report })
      if (path === '/api/v1/reading-sessions?page=1&pageSize=20') return json({ items: [finished] })
      if (path.startsWith('/api/v1/story-versions/')) return json(null, 404)
      return json({ items: [] })
    })
    await wrapper.get('.mode-mini').trigger('click')
    await wrapper.findAll('.bottom-nav button')[3].trigger('click')
    await flushPromises()
    await wrapper.get('.record-card button').trigger('click')
    await flushPromises()

    expect(wrapper.get('.summary-panel').text()).toContain(report.summary)
    expect(fetch.mock.calls.filter(([path]) => path === '/api/v1/reading-sessions/73')).toHaveLength(1)
    expect(fetch.mock.calls.some(([path]) => path.startsWith('/api/v1/story-versions/'))).toBe(false)
  })

  it('refreshes a pending history report until its activity is ready using only the same session GET', async () => {
    const finished = { ...session(73, 700), status: 'FINISHED' }
    const pending = { status: 'PENDING', summary: '本次共读访问了一页。', activities: [],
      details: { source: 'FACTS', facts: { storyTitle: '纸船旅行' } } }
    const activity = { name: '画出纸船', materials: ['纸', '彩笔'], steps: ['找出纸船停靠的地方。', '一起画出那处场景。'] }
    const ready = { status: 'READY', summary: '已生成最终小结。', activities: [activity] }
    let latest = pending
    login('guardian-a')
    const fetch = mountApp(async (path) => {
      if (path === '/api/v1/reading-sessions/73') return json({ session: finished, events: [], report: latest })
      if (path === '/api/v1/story-versions/700') return json({ ...story, storyVersionId: 700, title: '纸船旅行', author: '纸船团队' })
      if (path === '/api/v1/reading-sessions?page=1&pageSize=20') return json({ items: [finished] })
      return json({ items: [] })
    })
    await wrapper.get('.mode-mini').trigger('click')
    await wrapper.findAll('.bottom-nav button')[3].trigger('click')
    await flushPromises()
    fetch.mockClear()
    await wrapper.get('.record-card button').trigger('click')
    await flushPromises()
    expect(wrapper.get('.reading-report-book').text()).toContain('纸船团队')

    const refresh = () => wrapper.get('.summary-panel').findAll('button').find(button => button.text() === '刷新小结')
    expect(refresh()).toBeDefined()
    await refresh().trigger('click')
    await flushPromises()
    expect(wrapper.get('.summary-panel').text()).toContain(pending.summary)
    latest = ready
    await refresh().trigger('click')
    await flushPromises()
    const panel = wrapper.get('.summary-panel')
    expect(panel.findAll('h3').map(heading => heading.text())).toContain(`亲子活动 · ${activity.name}`)
    expect(panel.text()).toContain('准备材料：纸、彩笔')
    expect(panel.findAll('ol li').map(step => step.text())).toEqual(activity.steps)
    expect(refresh()).toBeUndefined()
    expect(fetch.mock.calls.map(([path, options]) => [options.method, path])).toEqual([
      ['GET', '/api/v1/reading-sessions/73'],
      ['GET', '/api/v1/story-versions/700'],
      ['GET', '/api/v1/reading-sessions/73'],
      ['GET', '/api/v1/reading-sessions/73'],
    ])
  })

  it('keeps the new account’s history report after the previous account’s refresh returns late', async () => {
    const finished = (id) => ({ ...session(id, 700), status: 'FINISHED' })
    const first = { session: finished(73), events: [], report: { status: 'PENDING', summary: '第一份记录' } }
    const second = { session: finished(84), events: [], report: {
      status: 'READY', summary: '第二份记录', activities: ['旧版活动说明', null, { name: '格式错误的活动', steps: 42 }],
    } }
    let lateReply
    let firstRequests = 0
    login('guardian-a')
    const fetch = mountApp(async (path) => {
      if (path === '/api/v1/reading-sessions/73') {
        if (++firstRequests === 1) return json(first)
        return new Promise(resolve => { lateReply = resolve })
      }
      if (path === '/api/v1/reading-sessions/84') return json(second)
      if (path.includes('/reading-sessions?')) return json({ items: [document.cookie.includes('guardian-a') ? first.session : second.session] })
      return json({ items: [] })
    })
    const openHistory = async () => {
      await wrapper.findAll('.bottom-nav button')[3].trigger('click')
      await flushPromises()
      await wrapper.get('.record-card button').trigger('click')
      await flushPromises()
    }
    await wrapper.get('.mode-mini').trigger('click')
    await openHistory()
    await wrapper.findAll('button').find(button => button.text() === '刷新小结').trigger('click')
    const signal = fetch.mock.calls.at(-1)[1].signal
    login('guardian-b')
    await flushPromises()
    await openHistory()
    lateReply(json({ ...first, report: { status: 'READY', summary: '第一份记录的迟到结果' } }))
    await flushPromises()
    const panel = wrapper.get('.summary-panel')
    expect(signal.aborted).toBe(true)
    expect(panel.text()).toContain('第二份记录')
    expect(panel.text()).toContain('旧版活动说明')
    expect(panel.text()).not.toMatch(/第一份记录|格式错误的活动|\[object Object\]/)
  })
})
