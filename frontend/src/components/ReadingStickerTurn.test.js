import { mount } from '@vue/test-utils'
import { defineComponent, nextTick, ref } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import ReaderConversation from './ReaderConversation.vue'
import ReadingStickerPicker from './ReadingStickerPicker.vue'
import { CHILD_TURN_WINDOW_MS, useChildTurn } from '../composables/useChildTurn'

let wrapper
afterEach(() => { wrapper?.unmount(); vi.useRealTimers() })

function render(submit) {
  const visit = ref('first')
  let turn
  wrapper = mount(defineComponent({
    components: { ReaderConversation, ReadingStickerPicker },
    setup() {
      turn = useChildTurn(visit, submit)
      return { segments: turn.segments, choose: code => turn.queue('', code, false) }
    },
    template: '<ReadingStickerPicker @select="choose" /><ReaderConversation :events="[]" :pending="segments" />',
  }))
  return { turn, visit }
}

it('shows each send immediately, then submits the two texts and attached sticker as one turn', async () => {
  vi.useFakeTimers()
  const submit = vi.fn().mockResolvedValue(true)
  const { turn } = render(submit)
  turn.queue('我觉得小熊很难过', null, false)
  await vi.advanceTimersByTimeAsync(1200)
  turn.queue('因为他找不到妈妈了', 'hug', true)
  await nextTick()
  expect(wrapper.findAll('.reader-conversation-child')).toHaveLength(2)
  expect(wrapper.get('.reader-conversation-child img').attributes('alt')).toBe('抱抱')
  expect(submit).not.toHaveBeenCalled()
  await vi.advanceTimersByTimeAsync(CHILD_TURN_WINDOW_MS - 1200)
  expect(submit).toHaveBeenCalledExactlyOnceWith([
    { type: 'text', text: '我觉得小熊很难过' }, { type: 'text', text: '因为他找不到妈妈了' },
    { type: 'sticker', sticker_code: 'hug', sameMessage: true },
  ], false)
  expect(wrapper.findAll('.reader-conversation-child')).toHaveLength(0)
})

it('opens and closes the picker, sends a sticker first and retains rejected parts for an explicit retry', async () => {
  vi.useFakeTimers()
  const submit = vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true)
  const { turn } = render(submit)
  const toggle = wrapper.get('[aria-label="选择共读表情"]')
  await toggle.trigger('click')
  expect(wrapper.get('[role="group"]').findAll('button')).toHaveLength(10)
  await toggle.trigger('click')
  expect(wrapper.find('[role="group"]').exists()).toBe(false)
  await toggle.trigger('click')
  await wrapper.get('[aria-label="发送害怕表情"]').trigger('click')
  expect(wrapper.find('[role="group"]').exists()).toBe(false)
  turn.queue('它在担心吗', null, false)
  await vi.advanceTimersByTimeAsync(CHILD_TURN_WINDOW_MS)
  expect(turn.failed.value).toBe(true)
  expect(turn.queue('再加一段', null, false)).toBe(false)
  await turn.send()
  expect(submit.mock.calls[1]).toEqual(submit.mock.calls[0])
  expect(submit.mock.calls[0][0][0].sticker_code).toBe('scared')
})

it('discards an unsent turn when its visit changes', async () => {
  vi.useFakeTimers()
  const submit = vi.fn()
  const { turn, visit } = render(submit)
  turn.queue('这一页', null, false)
  visit.value = 'second'
  await vi.advanceTimersByTimeAsync(CHILD_TURN_WINDOW_MS)
  expect(submit).not.toHaveBeenCalled()
})

it('renders optional assistant art and preserves text for a reply without art', () => {
  wrapper = mount(ReaderConversation, { props: { events: [
    { interactionEventId: 1, eventType: 'ANSWER', segments: [{ type: 'sticker', sticker_code: 'happy' }],
      replyText: '我看到你的笑脸啦。', sticker_code: 'happy_smile' },
    { interactionEventId: 2, eventType: 'ASK', outputText: '我们继续看。' },
  ] } })
  expect(wrapper.findAll('img[alt]:not([alt=""])').map(img => img.attributes('alt'))).toEqual(['开心', '开心微笑'])
  expect(wrapper.findAll('li').at(-1).text()).toContain('我们继续看。')
})
