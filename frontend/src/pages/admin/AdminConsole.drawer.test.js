import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import AdminConsole from './AdminConsole.vue'

let wrapper
afterEach(() => {
  wrapper?.unmount()
  vi.unstubAllGlobals()
})

function render(narrow) {
  const query = new EventTarget()
  query.matches = narrow
  vi.stubGlobal('matchMedia', () => query)
  wrapper = mount(AdminConsole, {
    attachTo: document.body,
    props: { auth: { accountId: 1 }, section: 'original-review' },
  })
  return async matches => {
    query.matches = matches
    query.dispatchEvent(new Event('change'))
    await nextTick()
    await nextTick()
  }
}

it('opens a modal navigation drawer and restores the trigger after a selection', async () => {
  render(true)
  const dialog = wrapper.get('dialog').element
  const opener = wrapper.get('.management-menu')
  expect(dialog.open).toBe(false)
  // jsdom versions without modal dialogs still expose the dialog element.
  dialog.showModal = () => { dialog.open = true }
  dialog.close = () => { dialog.open = false }
  opener.element.focus()
  await opener.trigger('click')
  expect(dialog.open).toBe(true)
  expect(dialog.contains(document.activeElement)).toBe(true)
  await wrapper.get('nav button').trigger('click')
  expect(wrapper.emitted('navigate')).toEqual([['admin/overview']])
  expect(dialog.open).toBe(false)
  expect(opener.attributes('aria-expanded')).toBe('false')
  expect(document.activeElement).toBe(opener.element)
})

it('moves focused desktop navigation to its trigger when collapsed and restores navigation on widening', async () => {
  const resize = render(false)
  wrapper.get('nav [aria-current]').element.focus()
  await resize(true)
  const opener = wrapper.get('.management-menu')
  expect(document.activeElement).toBe(opener.element)
  const dialog = wrapper.get('dialog').element
  dialog.showModal = () => { dialog.open = true }
  dialog.close = () => { dialog.open = false }
  await opener.trigger('click')
  await resize(false)
  expect(wrapper.find('dialog').exists()).toBe(false)
  expect(document.activeElement).toBe(wrapper.get('nav [aria-current]').element)
  expect(opener.attributes('aria-expanded')).toBe('false')
})
