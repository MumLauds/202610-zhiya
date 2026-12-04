import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import AdminReadPanel from './AdminReadPanel.vue'
import { readAdmin } from '../../api/admin'

vi.mock('../../api/admin', () => ({ readAdmin: vi.fn() }))

it('displays observed denominators, missing usage and filters request traces', async () => {
  readAdmin.mockImplementation(async path => {
    if (path === 'agents') return { services: [] }
    if (path === 'operations/metrics') return { status: 'AVAILABLE', items: [
      { service: 'TEXT_MODEL', attempts: 4, succeeded: 2, failed: 1, cancelled: 1, metered: 0 },
    ], authorization: [{ reason: 'HTTP_403', events: 2 }], illustrations: [] }
    return { items: [], page: 1, pageSize: 20 }
  })
  const wrapper = mount(AdminReadPanel, { props: { section: 'agent' } })
  await flushPromises()
  await wrapper.get('button:nth-child(3)').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('66.7%')
  expect(wrapper.text()).toContain('未知')
  expect(wrapper.text()).toContain('HTTP_403')
  await wrapper.findAll('.admin-tabs button').find(b => b.text() === '调用诊断').trigger('click')
  await wrapper.get('input[maxlength="64"]').setValue('a'.repeat(32))
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(readAdmin.mock.calls.at(-1)[0]).toBe('diagnostics')
  expect(readAdmin.mock.calls.at(-1)[1]).toMatchObject({ page: 1, requestId: 'a'.repeat(32) })
  wrapper.unmount()
})
