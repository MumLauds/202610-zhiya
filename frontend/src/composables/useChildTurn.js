import { computed, onScopeDispose, ref, watch } from 'vue'
import { readingInput } from '../data/readingStickers'

export const CHILD_TURN_WINDOW_MS = 2000

export function useChildTurn(visit, submit) {
  const segments = ref([])
  const error = ref('')
  const sending = ref(false)
  const failed = ref(false)
  const collecting = computed(() => segments.value.length > 0)
  let question = false
  let timer
  let generation = 0
  function clear() {
    clearTimeout(timer)
    generation++
    segments.value = []
    sending.value = false
    failed.value = false
    error.value = ''
  }
  async function send() {
    clearTimeout(timer)
    if (!collecting.value || sending.value) return
    const current = generation
    sending.value = true
    failed.value = false
    error.value = ''
    const parts = segments.value
    try {
      const saved = await submit(parts.length === 1 && parts[0].type === 'text' ? parts[0].text : parts, question)
      if (current !== generation) return
      if (saved) clear()
      else failed.value = true
    } catch {
      if (current === generation) failed.value = true
    } finally {
      if (current === generation) sending.value = false
    }
  }
  function queue(text, sticker, ask) {
    if (sending.value || failed.value) return false
    const next = [...segments.value]
    if (text) next.push({ type: 'text', text })
    if (sticker) next.push({ type: 'sticker', sticker_code: sticker, ...(text ? { sameMessage: true } : {}) })
    if (!readingInput(next)) {
      error.value = '每轮可以发两段话和一个表情，合计最多 200 字。'
      return false
    }
    if (!collecting.value) {
      question = ask
      timer = setTimeout(send, CHILD_TURN_WINDOW_MS)
    }
    error.value = ''
    segments.value = next
    return true
  }
  watch(visit, clear, { flush: 'sync' })
  onScopeDispose(clear)
  return { segments, collecting, sending, failed, error, queue, send, clear }
}
