import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import AppHeader from './AppHeader.vue'

const render = route => mount(AppHeader, {
  props: {
    route,
    auth: { authenticated: true, nickname: '家长' },
  },
})

describe('primary navigation state', () => {
  it('renders the shared brand inside the existing home button', async () => {
    const wrapper = render({ name: 'library' })
    const logo = wrapper.get('button[aria-label="返回知芽绘本首页"]')
    expect(logo.get('strong').text()).toBe('知芽绘本')
    expect(logo.get('small').text()).toBe('AI 亲子共读')
    expect(logo.get('.brand-logo__mark').attributes('aria-hidden')).toBe('true')
    expect(logo.findAll('image').map(image => image.attributes('href'))).toEqual([
      '/assets/account-yaya.webp', '/assets/brand-leaf.svg',
    ])
    await logo.trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['home']])
  })

  it('renames the personal area and highlights it outside growth records', () => {
    const wrapper = render({ name: 'account', section: 'children' })
    const active = wrapper.findAll('.nav-button.active')
    expect(active).toHaveLength(1)
    expect(active[0].text()).toBe('个人中心')
    expect(wrapper.text()).not.toContain('亲子时光')
  })

  it('keeps the personal center highlighted on its growth page', () => {
    const wrapper = render({ name: 'account', section: 'growth' })
    const active = wrapper.findAll('.nav-button.active')
    expect(active).toHaveLength(1)
    expect(active[0].text()).toBe('个人中心')
  })

  it('opens the workshop as a primary guardian destination', () => {
    const wrapper = render({ name: 'workshop', sourceSessionId: 55 })
    const active = wrapper.findAll('.nav-button.active')
    expect(active).toHaveLength(1)
    expect(active[0].text()).toBe('创作工坊')
  })
})
