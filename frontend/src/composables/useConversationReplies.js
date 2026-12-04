import { computed, onScopeDispose, shallowReactive, shallowRef, watch } from 'vue'
import { isYayaTimeout } from '../data/readingQuestions'

export function replyText(event) {
  if (isYayaTimeout(event)) return ''
  return event.eventType === 'ANSWER' ? event.replyText : event.outputText
}

export function useConversationReplies(scope) {
  const turn = shallowRef(null)
  const entries = shallowReactive(new Map())
  const failed = computed(() => turn.value?.state === 'failed'
    || [...entries.values()].findLast(entry => entry.fresh)?.state === 'failed')
  let sequence = 0

  function stage(parts) {
    if (!turn.value || turn.value.submitted) {
      turn.value = shallowReactive({ key: `reply-${++sequence}`, state: 'waiting_text' })
    }
    turn.value.parts = parts
    return turn.value
  }

  function begin(parts, type, afterId) {
    const current = turn.value?.state === 'failed' ? turn.value : stage(parts)
    Object.assign(current, { parts, type, afterId, submitted: true, state: 'waiting_text' })
    return current
  }

  function clear() {
    turn.value = null
    entries.clear()
  }
  watch(scope, clear, { flush: 'sync' })
  onScopeDispose(clear)

  function settle(current, event) {
    if (turn.value !== current) return
    if (!event) {
      current.state = 'failed'
      return
    }
    entries.set(event.interactionEventId, {
      key: current.key, fresh: true, state: isYayaTimeout(event) ? 'failed' : 'ready',
    })
    turn.value = null
  }

  function expectedEvent(event) {
    const current = turn.value
    return current?.submitted && current.state === 'waiting_text' && event.source !== 'DEVICE' && event.eventType === current.type
      && (current.receiptId ? event.interactionEventId === current.receiptId : event.interactionEventId > current.afterId)
  }

  return { turn, entries, failed, stage, begin, settle, clear, expectedEvent }
}
