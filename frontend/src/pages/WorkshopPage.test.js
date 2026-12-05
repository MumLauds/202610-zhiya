import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import WorkshopPage from './WorkshopPage.vue'
import * as workshopApi from '../api/storyWorkshop'

const draft = {
  storybookId: 21,
  storyVersionId: 31,
  versionNumber: 1,
  title: '月光下的小兔',
  status: 'PENDING_REVIEW',
  pages: [
    { pageNumber: 1, text: '小兔在森林里听见一阵轻轻的哭声。', imageRef: 'asset-31-page-1', defaultNextPageNumber: 2 },
    { pageNumber: 2, text: '原来小熊的风筝挂在了树上。', imageRef: 'asset-31-page-2', defaultNextPageNumber: null },
    { pageNumber: 3, text: '他们一起想出了新办法。', imageRef: 'asset-31-page-3', defaultNextPageNumber: 4 },
    { pageNumber: 4, text: '月亮升起来时，风筝重新飞上了天空。', imageRef: 'asset-31-page-4', defaultNextPageNumber: null },
  ],
  branches: [
    { branchId: 101, fromPageNumber: 2, nextPageNumber: 3, choiceLabel: '请猫头鹰帮忙', reviewStatus: 'PENDING' },
    { branchId: 102, fromPageNumber: 2, nextPageNumber: 4, choiceLabel: '找来一根长树枝', reviewStatus: 'PENDING' },
  ],
  checkResults: { structurePassed: true, safetyPassed: true, licensePassed: true },
}

function workshop(overrides = {}) {
  return {
    draft: null,
    generationStatus: 'idle',
    generationError: '',
    pendingGeneration: null,
    approvalBusy: false,
    approvedVersion: null,
    continuation: null,
    continuationLoading: false,
    continuationError: '',
    switchPending: null,
    switchBusy: false,
    switchError: '',
    ...overrides,
  }
}

function render(overrides = {}, props = {}) {
  return mount(WorkshopPage, {
    props: {
      workshop: workshop(overrides),
      auth: { authenticated: true, role: 'GUARDIAN' },
      activeProfile: { childProfileId: 7, ageBand: 'AGE_4_5', nickname: '小芽' },
      sourceSessionId: null,
      generateAction: vi.fn(async () => true),
      retryGenerationAction: vi.fn(async () => true),
      resetAction: vi.fn(() => true),
      approveAction: vi.fn(async () => true),
      refreshApprovalAction: vi.fn(async () => true),
      restoreDraftAction: vi.fn(() => true),
      openShelfAction: vi.fn(async () => true),
      continueReadingAction: vi.fn(async () => true),
      ...props,
    },
  })
}

describe('original story workshop', () => {
  beforeEach(() => {
    vi.spyOn(workshopApi, 'getIllustrationCapability').mockResolvedValue({ status: 'AVAILABLE' })
  })
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('keeps generation progress available after dismissing the overlay and clears the art on failure', async () => {
    const active = { generationStatus: 'running', generationJob: { phase: 'IMAGE', pages: [{ pageNumber: 2, status: 'GENERATING' }] } }
    const wrapper = render(active)
    expect(wrapper.get('dialog[open]').text()).toContain('正在绘制第 2 页插画')
    await wrapper.get('.yaya-loading__dismiss').trigger('click')
    expect(wrapper.find('dialog[open]').exists()).toBe(false)
    expect(wrapper.get('.yaya-loading--book').text()).toContain('正在绘制第 2 页插画')
    expect(wrapper.props('generateAction')).not.toHaveBeenCalled()
    await wrapper.setProps({ workshop: workshop({ generationStatus: 'failed', generationError: '绘本生成服务暂不可用' }) })
    expect(wrapper.find('.workshop-loading-state').exists()).toBe(false)
    expect(wrapper.text()).toContain('绘本生成服务暂不可用')
    await wrapper.setProps({ workshop: workshop(active) })
    expect(wrapper.find('dialog[open]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('restores the submitted free form when returning during generation', () => {
    const pendingGeneration = { creationMode: 'FREE', ageBand: 'AGE_5_6', creativeBrief: '小海獭划船',
      tone: '温暖', length: 'STANDARD', branching: false, generateIllustrations: true }
    const wrapper = render({ generationStatus: 'running', pendingGeneration })
    expect(wrapper.get('.studio-steps [aria-current="step"]').text()).toContain('生成故事')
    expect(wrapper.get('#workshop-free-brief').element.value).toBe('小海獭划船')
    expect(wrapper.get('.workshop-loading-state').text()).toContain('5–6 岁 · 自由创作')
    expect(wrapper.findAll('.studio-selects select').map(select => select.element.value)).toEqual(['温暖', 'STANDARD'])
    expect(wrapper.get('input[type="checkbox"]').element.checked).toBe(false)
    expect(wrapper.props('generateAction')).not.toHaveBeenCalled()
  })

  it('opens a persisted pending row after reloading with an empty workshop', async () => {
    const list = vi.spyOn(workshopApi, 'listCreations').mockResolvedValue({ items: [draft], hasMore: false })
    const detail = vi.spyOn(workshopApi, 'getReviewDraft').mockResolvedValue(draft)
    const restoreDraftAction = vi.fn(() => true)
    const wrapper = render({}, { restoreDraftAction })
    try {
      await flushPromises()
      await wrapper.get('.creation-list li button').trigger('click')
      await flushPromises()
      expect(detail).toHaveBeenCalledWith(31, expect.any(AbortSignal))
      expect(restoreDraftAction).toHaveBeenCalledWith(draft)
    } finally {
      wrapper.unmount()
      list.mockRestore()
      detail.mockRestore()
    }
  })

  it('discards a late draft response after the guardian leaves the list', async () => {
    const list = vi.spyOn(workshopApi, 'listCreations').mockResolvedValue({ items: [draft] })
    let finish
    const detail = vi.spyOn(workshopApi, 'getReviewDraft').mockImplementation(() => new Promise(resolve => { finish = resolve }))
    const wrapper = render()
    try {
      await flushPromises()
      await wrapper.get('.creation-list li button').trigger('click')
      await wrapper.get('.quick-entry').trigger('click')
      finish(draft)
      await flushPromises()
      expect(detail.mock.calls[0][1].aborted).toBe(true)
      expect(wrapper.props('restoreDraftAction')).not.toHaveBeenCalled()
    } finally {
      wrapper.unmount()
      list.mockRestore()
      detail.mockRestore()
    }
  })

  it('submits free creation using the written story idea and real length settings', async () => {
    const wrapper = render()
    await wrapper.get('.free-entry').trigger('click')
    expect(wrapper.get('.studio-flow-header h1').text()).toBe('自由创作')
    expect(wrapper.get('.studio-steps [aria-current="step"]').text()).toContain('故事灵感')
    await wrapper.get('#workshop-free-brief').setValue('小海獭把蓝纽扣送给迷路的小螃蟹。')
    const [tone, length] = wrapper.findAll('.studio-selects select')
    await tone.setValue('温暖')
    await length.setValue('STANDARD')
    await wrapper.get('input[value="NONE"]').setValue(true)
    await wrapper.get('.workshop-form').trigger('submit')
    expect(wrapper.props('generateAction')).toHaveBeenCalledWith(expect.objectContaining({
      creationMode: 'FREE', creativeBrief: '小海獭把蓝纽扣送给迷路的小螃蟹。', tone: '温暖', length: 'STANDARD',
    }))
  })

  it('lists actual review states, paginates, and identifies older unsent drafts', async () => {
    const list = vi.spyOn(workshopApi, 'listCreations')
      .mockResolvedValueOnce({ items: [draft], hasMore: true })
      .mockResolvedValueOnce({ items: [{ ...draft, status: 'DRAFT' }], hasMore: false })
      .mockResolvedValueOnce({ items: [draft], hasMore: false })
      .mockResolvedValueOnce({ items: [], hasMore: false })
      .mockResolvedValueOnce({ items: [], hasMore: false })
    const wrapper = render()
    try {
      await flushPromises()
      expect(wrapper.get('.creation-list').text()).toContain(draft.title)
      expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ status: '', page: 1 }))
      const filters = wrapper.findAll('.creation-filters button')
      expect(filters.map(button => button.text())).toEqual(['全部', '待审核', '已完成'])
      expect(wrapper.find('.creations-pages').exists()).toBe(false)
      await wrapper.get('.creation-expand').trigger('click')
      await wrapper.findAll('.creations-pages button')[1].trigger('click')
      await flushPromises()
      expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ status: '', page: 2 }))
      expect(wrapper.get('.creation-list').text()).toContain('未送审')
      await filters[1].trigger('click')
      await flushPromises()
      expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ status: 'PENDING_REVIEW', page: 1 }))
      expect(wrapper.get('.creation-status').text()).toBe('继续审核')
      await filters[2].trigger('click')
      await flushPromises()
      expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ status: 'APPROVED_PRIVATE', page: 1 }))
      expect(wrapper.get('.creations-empty').text()).toContain('暂无已完成的绘本')
      await filters[0].trigger('click')
      await flushPromises()
      expect(wrapper.get('.creations-empty').text()).toBe('还没有创作绘本。')
    } finally {
      wrapper.unmount()
      list.mockRestore()
    }
  })

  it('opens on the home panel and returns there from the quick settings without generating', async () => {
    const wrapper = render()
    expect(wrapper.get('.studio-home-intro h1').text()).toBe('创作工坊')
    expect(wrapper.get('img.studio-home-art').attributes('src')).toBe('/assets/atelier-desk.webp')
    expect(wrapper.find('.workshop-form').exists()).toBe(false)
    await wrapper.get('.quick-entry').trigger('click')
    expect(wrapper.get('.studio-flow-header h1').text()).toBe('快速创作')
    expect(wrapper.get('.workshop-form').text()).toContain('友谊')
    await wrapper.get('.studio-back').trigger('click')
    expect(wrapper.get('.studio-home-intro h1').text()).toBe('创作工坊')
    expect(wrapper.props('generateAction')).not.toHaveBeenCalled()
  })

  it('opts in to AI illustration when the guardian checks the option', async () => {
    const wrapper = render()
    await wrapper.get('.quick-entry').trigger('click')
    await flushPromises()
    const checkbox = wrapper.get('input[value="AI"]')
    expect(checkbox.element.checked).toBe(false)

    await checkbox.setValue(true)
    await wrapper.get('form').trigger('submit')
    expect(wrapper.props('generateAction')).toHaveBeenCalledWith(expect.objectContaining({ illustrationMode: 'AI' }))
  })

  it.each([['.quick-entry', false, 'AI'], ['.free-entry', true, 'TEMPLATE']])(
    'keeps the selected %s option when illustration is unavailable', async (entry, embedded, mode) => {
      vi.mocked(workshopApi.getIllustrationCapability).mockResolvedValue({ status: 'NOT_CONFIGURED' })
      const wrapper = render({}, { embedded })
      await wrapper.get(entry).trigger('click')
      await flushPromises()
      if (embedded) await wrapper.get('#workshop-free-brief').setValue('小兔和小松鼠一起看海。')
      const checkbox = wrapper.get(`input[value="${mode}"]`)
      expect(checkbox.element.checked).toBe(false)
      expect(checkbox.element.disabled).toBe(false)
      if (mode === 'AI') expect(wrapper.get('#workshop-illustration-hint').text()).toContain('AI 插画服务尚未配置')
      await wrapper.get('.workshop-form').trigger('submit')
      expect(wrapper.props('generateAction')).not.toHaveBeenCalled()
      await checkbox.setValue(true)
      await wrapper.get('.workshop-form').trigger('submit')
      expect(wrapper.props('generateAction')).toHaveBeenCalledWith(expect.objectContaining({ illustrationMode: mode }))
    },
  )

  it.each([
    [{ status: 'AI_GENERATED' }, '专属插画也准备好了'],
    [{ status: 'FALLBACK', reason: 'NOT_CONFIGURED' }, 'AI 插画暂不可用'],
    [{ status: 'FALLBACK', reason: 'PROVIDER_UNAVAILABLE' }, '专属插画暂时没有生成成功'],
    [{ status: 'FALLBACK', reason: 'CAST_MISMATCH' }, '插画角色没有对齐'],
  ])('shows illustration result %j with the regular review', (illustration, message) => {
    const wrapper = render({ draft: { ...draft, illustration }, generationStatus: 'review' })
    expect(wrapper.get('.draft-review .workshop-form-note').text()).toContain(message)
    expect(wrapper.get('.draft-heading-actions').text()).toContain('家长审核')
    expect(wrapper.findAll('.review-page')).toHaveLength(4)
  })

  it('shows an AI illustration alongside the existing template images', () => {
    const illustratedDraft = {
      ...draft,
      pages: [{ ...draft.pages[0], imageSource: 'AI_GENERATED' }, ...draft.pages.slice(1)],
    }
    const wrapper = render({ draft: illustratedDraft, generationStatus: 'review' })
    const [aiPage, templatePage] = wrapper.findAll('.review-page')

    expect(aiPage.get('img[alt="第 1 页 AI 插画"]').attributes('src')).toContain('/api/v1/media/asset-31-page-1?variant=reading&review=')
    expect(aiPage.text()).toContain('AI 插画')
    expect(templatePage.get('img').attributes('src')).toContain('/api/v1/media/asset-31-page-2?variant=reading&review=')
    expect(templatePage.text()).not.toContain('AI 插画')
  })

  it('shows a blank failed page, exposes safe redraw and blocks approval', () => {
    const illustratedDraft = {
      ...draft, jobId: 15,
      illustration: { mode: 'AI', status: 'INCOMPLETE', missingPageNumbers: [1] },
      illustrationPages: [{ pageNumber: 1, status: 'FAILED', reason: 'IMAGE_RATE_LIMITED', retryable: true }],
      pages: [{ ...draft.pages[0], imageRef: null }, ...draft.pages.slice(1)],
    }
    const wrapper = render({ draft: illustratedDraft, generationStatus: 'review' })
    const page = wrapper.get('.review-page')
    expect(page.find('img').exists()).toBe(false)
    expect(page.text()).toContain('第 1 页')
    expect(page.text()).toContain('AI 插画服务暂时限流')
    expect(page.text()).toContain('重新生成这一页')
    expect(wrapper.get('.approval-panel .primary').element.disabled).toBe(true)
  })

  it.each([false, true])('returns to creation settings when missing roles need a new draft (embedded=%s)', async embedded => {
    const resetAction = vi.fn(() => true)
    const retryPage = vi.spyOn(workshopApi, 'retryGenerationPage')
    const incomplete = { ...draft, jobId: 15, illustration: { mode: 'AI', status: 'INCOMPLETE' },
      illustrationPages: [{ pageNumber: 2, status: 'FAILED', reason: 'MISSING_STORY_ROLE', retryable: false }],
      pages: draft.pages.map(p => p.pageNumber === 2 ? { ...p, imageRef: null } : p) }
    const wrapper = render({ draft: incomplete, generationStatus: 'review' }, { embedded, resetAction })
    expect(wrapper.get('.draft-review .workshop-form-note').text()).toContain('重新生成草稿')
    expect(wrapper.findAll('.review-page')[1].text()).toContain('重新生成草稿')
    expect(wrapper.findAll('.review-page')[1].find('button').exists()).toBe(false)
    expect(wrapper.get('.approval-panel button').element.disabled).toBe(true)
    await wrapper.get('.draft-reset').trigger('click')
    expect(resetAction).toHaveBeenCalledOnce()
    expect(retryPage).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it.each([false, true])('redraws only the failed page and keeps its preview selected (embedded=%s)', async embedded => {
    const initial = { ...draft, jobId: 15, illustration: { mode: 'AI', status: 'INCOMPLETE', missingPageNumbers: [2] },
      illustrationPages: [{ pageNumber: 2, status: 'FAILED', reason: 'SCENE_EMPTY', retryable: true }],
      pages: draft.pages.map(p => p.pageNumber === 2 ? { ...p, imageRef: null } : p) }
    const updated = { ...draft, jobId: 15, illustrationReviewToken: 'b'.repeat(32),
      illustration: { mode: 'AI', status: 'AI_GENERATED' } }
    let release
    const retry = vi.spyOn(workshopApi, 'retryGenerationPage').mockImplementation(() => new Promise(r => { release = r }))
    vi.spyOn(workshopApi, 'getGenerationJob').mockResolvedValue({ phase: 'DONE', result: updated })
    const wrapper = render({ draft: initial, generationStatus: 'review' }, { embedded,
      restoreDraftAction: value => wrapper.setProps({ workshop: workshop({ draft: value, generationStatus: 'review' }) }) })
    await wrapper.findAll('.studio-thumbnails button')[1].trigger('click')
    const target = wrapper.findAll('.review-page')[1]
    expect(target.text()).toContain('本页缺少画面描述')
    const button = target.get('button')
    await button.trigger('click')
    await button.trigger('click')
    expect(retry).toHaveBeenCalledExactlyOnceWith(15, 2, expect.any(AbortSignal))
    expect(target.text()).toContain('正在重新生成')
    release()
    await flushPromises()
    expect(wrapper.get('.studio-page-controls').text()).toContain('第 2 页')
    expect(target.get('img').attributes('src')).toContain('asset-31-page-2')
    expect(wrapper.findAll('.review-page')[0].get('img').attributes('src')).toContain('asset-31-page-1')
    expect(wrapper.get('.approval-panel .primary').element.disabled).toBe(true)
    wrapper.unmount()
  })

  it('shows the draft cover thumbnail and falls back to the first page image for legacy drafts', async () => {
    const wrapper = render({ draft: { ...draft, coverRef: 'asset-31-cover' }, generationStatus: 'review' })

    expect(wrapper.get('.draft-cover').attributes('src')).toContain('/api/v1/media/asset-31-cover?variant=thumbnail&review=')

    await wrapper.setProps({ workshop: workshop({ draft, generationStatus: 'review' }) })
    expect(wrapper.get('.draft-cover').attributes('src')).toContain('/api/v1/media/asset-31-page-1?variant=thumbnail&review=')
  })

  it('previews every page and branch, then enables approval after the parent confirmation', async () => {
    const approveAction = vi.fn(async () => true)
    const wrapper = render({ draft, generationStatus: 'review' }, { approveAction })

    expect(wrapper.findAll('.review-page')).toHaveLength(4)
    await wrapper.findAll('.studio-thumbnails button')[1].trigger('click')
    expect(wrapper.findAll('.review-page').filter(page => page.isVisible())).toHaveLength(1)
    expect(wrapper.get('.studio-page-controls').text()).toContain('第 2 页 / 共 4 页')
    expect(wrapper.get('.studio-review-copy').text()).toContain(draft.pages[1].text)
    await wrapper.get('.draft-heading-actions .secondary').trigger('click')
    expect(wrapper.find('.studio-review-side').exists()).toBe(false)
    await wrapper.get('.draft-heading-actions .primary').trigger('click')
    expect(wrapper.get('.branch-review').text()).toContain('请猫头鹰帮忙')
    expect(wrapper.get('.branch-review').text()).toContain('找来一根长树枝')
    expect(wrapper.get('.approval-panel .primary').attributes('disabled')).toBeDefined()

    expect(wrapper.get('.approval-progress').text()).toContain('已审核 0/4 页')
    for (const [index, button] of wrapper.findAll('.studio-thumbnails button').entries()) {
      expect(wrapper.get('.approval-panel .primary').element.disabled).toBe(true)
      await button.trigger('click')
      await wrapper.findAll('.review-page')[index].get('img').trigger('load')
      expect(wrapper.get('.approval-check input').element.checked).toBe(false)
      await wrapper.get('.approval-check input').setValue(true)
      expect(wrapper.get('.approval-progress progress').element.value).toBe(index + 1)
    }
    await wrapper.get('.approval-page-controls button').trigger('click')
    expect(wrapper.get('.approval-check input').element.checked).toBe(true)
    expect(wrapper.get('.approval-progress').text()).toContain('已审核 4/4 页')
    expect(wrapper.get('.approval-panel .primary').attributes('disabled')).toBeUndefined()
    await wrapper.get('.approval-panel .primary').trigger('click')
    expect(approveAction).toHaveBeenCalledExactlyOnceWith([1, 2, 3, 4])
  })

  it('exits preview and explicitly scrolls and focuses the newly mounted approval panel', async () => {
    const wrapper = render({ draft, generationStatus: 'review' })
    const scroll = vi.fn()
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    const existingScroll = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollIntoView')
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, value: scroll })
    try {
      await wrapper.get('.draft-heading-actions .secondary').trigger('click')
      expect(wrapper.find('.approval-panel').exists()).toBe(false)
      await wrapper.get('.draft-heading-actions .primary').trigger('click')
      expect(wrapper.get('.approval-panel').classes()).toContain('approval-highlight')
      expect(scroll).toHaveBeenCalledExactlyOnceWith({ behavior: 'smooth', block: 'center' })
      expect(scroll.mock.contexts[0]).toBe(wrapper.get('.approval-panel').element)
      expect(focus).toHaveBeenCalledWith({ preventScroll: true })
      expect(wrapper.text()).toContain('我们一起检查每一页吧！')
    } finally {
      if (existingScroll) Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', existingScroll)
      else delete HTMLElement.prototype.scrollIntoView
      wrapper.unmount()
    }
  })

  it('reports unavailable approval for a draft outside the pending state', async () => {
    const wrapper = render({ draft: { ...draft, status: 'DRAFT' }, generationStatus: 'review' })
    await wrapper.get('.draft-heading-actions .primary').trigger('click')
    expect(wrapper.get('[role="alert"]').text()).toContain('无法打开审核区')
    expect(wrapper.find('.approval-panel').exists()).toBe(false)
  })

  it.each([{ illustrationReviewToken: 'a'.repeat(32) }, { versionNumber: 2 }])('resets confirmation after a draft revision %j', async change => {
    const wrapper = render({ draft, generationStatus: 'review' })
    await wrapper.findAll('.studio-thumbnails button')[1].trigger('click')
    await wrapper.findAll('.review-page')[1].get('img').trigger('load')
    await wrapper.get('.approval-check input').setValue(true)
    expect(wrapper.get('.approval-progress progress').element.value).toBe(1)
    await wrapper.get('.draft-review .studio-back').trigger('click')
    await wrapper.setProps({ workshop: workshop({ draft: { ...draft, ...change },
      generationStatus: 'review' }) })
    await wrapper.get('.quick-entry').trigger('click')
    expect(wrapper.get('.approval-check input').element.checked).toBe(false)
    expect(wrapper.get('.approval-panel .primary').element.disabled).toBe(true)
    expect(wrapper.get('.studio-page-controls').text()).toContain('第 1 页')
  })

  it('reloads a revised illustration before confirming a page even when the media reference stays the same', async () => {
    const initial = { ...draft, illustrationReviewToken: 'a'.repeat(32) }
    const wrapper = render({ draft: initial, generationStatus: 'review' })
    const currentImage = () => wrapper.findAll('.review-page')[0].get('img')
    const confirmation = () => wrapper.get('.approval-check input')
    const original = currentImage().attributes('src')
    await currentImage().trigger('load')
    await confirmation().setValue(true)

    await wrapper.setProps({ workshop: workshop({ draft: { ...initial, illustrationReviewToken: 'b'.repeat(32) }, generationStatus: 'review' }) })

    expect(currentImage().attributes('src')).not.toBe(original)
    expect(confirmation().element.checked).toBe(false)
    expect(confirmation().element.disabled).toBe(true)
    await currentImage().trigger('load')
    expect(confirmation().element.disabled).toBe(false)
  })

  it.each([
    [{ illustration: { mode: 'AI', status: 'INCOMPLETE' } }, '还有插画未完成'],
    [{ illustration: { mode: 'AI', reason: 'MISSING_STORY_ROLE' } }, '故事缺少所选角色'],
    [{ checkResults: { ...draft.checkResults, safetyPassed: false } }, '未通过检查：内容安全'],
  ])('blocks approval with an explicit reason for %j', async (change, reason) => {
    const wrapper = render({ draft: { ...draft, ...change }, generationStatus: 'review' })
    for (const [index, thumbnail] of wrapper.findAll('.studio-thumbnails button').entries()) {
      await thumbnail.trigger('click')
      await wrapper.findAll('.review-page')[index].get('img').trigger('load')
      const confirmation = wrapper.get('.approval-check input')
      if (change.illustration?.reason) expect(confirmation.element.disabled).toBe(true)
      else await confirmation.setValue(true)
    }
    expect(wrapper.get('.approval-panel .primary').element.disabled).toBe(true)
    expect(wrapper.get('.approval-panel').text()).toContain(reason)
    await wrapper.get('.approval-panel .primary').trigger('click')
    expect(wrapper.props('approveAction')).not.toHaveBeenCalled()
  })

  it('requires a loaded illustration before a parent can confirm an illustrated page', async () => {
    const wrapper = render({ draft, generationStatus: 'review' })
    const confirmation = wrapper.get('.approval-check input')
    expect(confirmation.element.disabled).toBe(true)
    expect(wrapper.get('.draft-status').text()).toBe('正在检查')
    await wrapper.findAll('.review-page')[0].get('img').trigger('error')
    expect(confirmation.element.disabled).toBe(true)
    expect(wrapper.get('.draft-status').text()).toBe('插画未完成')
    expect(wrapper.get('.approval-panel').text()).toContain('当前页插画加载失败')
  })

  it('keeps text-only drafts reviewable and guards a pending submission while retaining confirmations after failure', async () => {
    const textOnly = { ...draft, illustration: { mode: 'NONE' }, pages: draft.pages.map(page => ({ ...page, imageRef: null })) }
    let finish
    const approveAction = vi.fn(() => new Promise(resolve => { finish = resolve }))
    const wrapper = render({ draft: textOnly, generationStatus: 'review' }, { approveAction })
    for (const thumbnail of wrapper.findAll('.studio-thumbnails button')) {
      await thumbnail.trigger('click')
      await wrapper.get('.approval-check input').setValue(true)
    }
    const submit = wrapper.get('.approval-panel .primary')
    await submit.trigger('click')
    await submit.trigger('click')
    expect(approveAction).toHaveBeenCalledTimes(1)
    expect(wrapper.get('.draft-status').text()).toBe('正在提交审核')
    finish(false)
    await flushPromises()
    expect(wrapper.get('.draft-status').text()).toBe('审核失败')
    expect(wrapper.get('.approval-panel [role="alert"]').text()).toContain('草稿和本次确认已保留')
    expect(wrapper.get('.approval-progress progress').element.value).toBe(4)
    expect(submit.element.disabled).toBe(false)
  })

  it('shows a recoverable generation result instead of creating a second request', async () => {
    const retryGenerationAction = vi.fn(async () => true)
    const wrapper = render({
      generationStatus: 'unknown',
      generationError: '请求结果尚未确认。',
    }, { retryGenerationAction })

    expect(wrapper.text()).toContain('这次生成可能仍在处理中')
    await wrapper.get('.workshop-state .primary').trigger('click')
    expect(retryGenerationAction).toHaveBeenCalledTimes(1)
  })

  it('shows the shelf error and lets the guardian retry without approving again', async () => {
    const approved = { ...draft, status: 'APPROVED_PRIVATE' }
    const wrapper = render({ draft: approved, approvedVersion: approved, generationStatus: 'approved', shelfError: '在线书架暂不可用' })
    expect(wrapper.get('.approved-panel [role="alert"]').text()).toBe('在线书架暂不可用')
    const retry = wrapper.get('.approved-actions .secondary')
    expect(retry.text()).toContain('重试')
    await retry.trigger('click')
    expect(wrapper.props('openShelfAction')).toHaveBeenCalledOnce()
    expect(wrapper.props('approveAction')).not.toHaveBeenCalled()
  })

  it('lets the guardian start another original after approval', async () => {
    const approved = { storyVersionId: draft.storyVersionId, title: draft.title, status: 'APPROVED_PRIVATE', pages: draft.pages }
    const resetAction = vi.fn(() => true)
    const wrapper = render({}, { resetAction })
    await wrapper.get('.quick-entry').trigger('click')
    await wrapper.get('.choice-chip[aria-label="勇气"]').trigger('click')
    await wrapper.setProps({ workshop: workshop({ draft: approved, approvedVersion: approved, generationStatus: 'approved' }) })
    expect(wrapper.find('.check-strip').exists()).toBe(false)
    await wrapper.get('.draft-reset').trigger('click')
    expect(resetAction).toHaveBeenCalledTimes(1)
    await wrapper.setProps({ workshop: workshop() })
    await wrapper.get('input[value="NONE"]').setValue(true)
    await wrapper.get('form').trigger('submit')
    expect(wrapper.props('generateAction')).toHaveBeenCalledWith(expect.objectContaining({ topic: '友谊' }))
  })

  it('lets the guardian close a server-confirmed unknown outcome without submitting again', async () => {
    const resetAction = vi.fn(() => true)
    const wrapper = render({ generationStatus: 'endedUnknown' }, { resetAction })
    expect(wrapper.get('.workshop-submit').attributes('disabled')).toBeDefined()
    await wrapper.get('.workshop-result-state button').trigger('click')
    expect(resetAction).toHaveBeenCalledTimes(1)
    expect(wrapper.props('generateAction')).not.toHaveBeenCalled()
  })

  it('explains continuation limits and starts from the approved resume point', async () => {
    const continueReadingAction = vi.fn(async () => true)
    const approved = {
      ...draft,
      status: 'APPROVED_PRIVATE',
      continuation: { resumePageNumber: 3, sourceRevision: 4 },
    }
    const continuation = {
      profile: { childProfileId: 8, nickname: '小松', ageBand: 'AGE_3_4' },
      session: {
        childProfileId: 8,
        readingSessionId: 55,
        status: 'IN_PROGRESS',
        mode: 'PARENT_CHILD',
        revision: 4,
        visitedPageNumbers: [1, 2],
      },
      version: { storyVersionId: 31, title: '月光下的小兔', status: 'APPROVED_PRIVATE' },
      resumePageNumber: 3,
    }
    const wrapper = render({
      draft: approved,
      approvedVersion: approved,
      generationStatus: 'approved',
      continuation,
    }, { continueReadingAction })

    expect(wrapper.get('.continuation-card').text()).toContain('源会话档案：小松')
    expect(wrapper.text()).toContain('前 2 个已读页面沿用原文和冻结配图')
    expect(wrapper.text()).toContain('从第 3 页继续阅读')
    await wrapper.get('.approved-actions .primary').trigger('click')
    expect(continueReadingAction).toHaveBeenCalledTimes(1)
  })
})
