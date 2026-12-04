import { computed, onScopeDispose, ref, shallowReactive, shallowRef, watch } from 'vue'
import { isYayaTimeout } from '../data/readingQuestions'

export function replyText(event) {
  if (isYayaTimeout(event)) return ''
  return event.eventType === 'ANSWER' ? event.replyText : event.outputText
}

export function voiceSource(event) {
  if (!Number.isSafeInteger(event?.interactionEventId)
      || event.source === 'DEVICE'
      || !replyText(event)?.trim()
      || event.feedback === 'SKIPPED' || event.status === 'BLOCKED'
      || ['SAFETY_BLOCK', 'SKIP'].includes(event.strategyType)
      || event.agentReceipt?.reason === 'SAFETY_BLOCK') return null
  if (event.eventType === 'ANSWER' && (event.agentReceipt?.version !== '2.0'
      || !['RESPOND', 'ASK_FOLLOWUP'].includes(event.agentReceipt.action))) return null
  if (!['ANSWER', 'ASK', 'QUESTION', 'FEEDBACK'].includes(event.eventType)) return null
  // The progress API projects a finalized ANSWER with its receipt and replyText, but omits revision.
  if (event.eventType !== 'ANSWER' && !Number.isSafeInteger(event.revision)) return null
  return { interactionEventId: event.interactionEventId, ...(event.eventType === 'ANSWER' ? { readReply: true } : {}), replayEvent: true }
}

export function useConversationReplies(scope, { request, stopOther, canPlay, configureAudio }) {
  const turn = shallowRef(null)
  const entries = shallowReactive(new Map())
  const media = shallowRef(null)
  const playingKey = ref(null)
  const preparing = computed(() => [...entries.values()].some(entry => entry.state === 'preparing_audio'))
  const failed = computed(() => turn.value?.state === 'failed'
    || [...entries.values()].findLast(entry => entry.fresh)?.state === 'failed')
  let sequence = 0
  let playback = 0
  let player = null
  let automaticPlayer = false
  let synthesis = Promise.resolve()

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

  function entryFor(event) {
    const id = event.interactionEventId
    if (!entries.has(id)) entries.set(id, shallowReactive({ key: id, state: 'idle', event }))
    return entries.get(id)
  }

  function release(entry) {
    if (entry.node === player) stop()
    if (entry.node) {
      entry.node.onended = entry.node.onerror = null
      entry.node.removeAttribute('src')
      entry.node.load?.()
    }
    entry.node = null
  }

  function stop() {
    playback++
    if (player) player.pause()
    player = null
    automaticPlayer = false
    media.value = null
    playingKey.value = null
  }
  function stopAutomatic() {
    if (automaticPlayer) stop()
  }

  function interrupt() {
    stop()
    for (const entry of entries.values()) entry.controller?.abort()
  }

  function clear() {
    interrupt()
    turn.value = null
    for (const entry of entries.values()) release(entry)
    entries.clear()
    synthesis = Promise.resolve()
  }
  watch(scope, clear, { flush: 'sync' })
  onScopeDispose(clear)

  function loadMedia(entry, url, signal) {
    return new Promise((resolve, reject) => {
      const node = new Audio()
      entry.node = node
      const done = (ok) => {
        node.removeEventListener('canplay', ready)
        node.removeEventListener('error', failed)
        signal.removeEventListener('abort', failed)
        if (ok) resolve(node)
        else reject(new Error('语音暂不可播放'))
      }
      const ready = () => done(true)
      const failed = () => done(false)
      node.addEventListener('canplay', ready)
      node.addEventListener('error', failed)
      signal.addEventListener('abort', failed, { once: true })
      node.preload = 'auto'
      node.src = url
      node.load?.()
      if (signal.aborted) failed()
      else if (node.readyState >= 3) ready()
    })
  }

  function prepare(entry) {
    if (entry.promise) return entry.promise
    if (entry.node && Date.now() < entry.expires) return Promise.resolve(entry.node)
    const source = voiceSource(entry.event)
    if (!source || !canPlay()) return Promise.resolve(null)
    release(entry)
    entry.state = 'preparing_audio'
    const controller = new AbortController()
    entry.controller = controller
    const signal = controller.signal
    const previous = synthesis
    const task = (async () => {
      const timer = setTimeout(() => controller.abort(), 20000)
      try {
        await previous
        if (signal.aborted) return null
        let data
        try {
          data = await requestAudio(source, signal)
        } catch (error) {
          if (error.code !== 'VOICE_REQUEST_IN_PROGRESS' || signal.aborted) throw error
          // This conflict happens before synthesis. Give the aborted page preload time to release its claim.
          await new Promise(resolve => setTimeout(resolve, 250))
          if (signal.aborted) return null
          data = await requestAudio(source, signal)
        }
        if (signal.aborted || !data?.audioUrl) return null
        const node = await loadMedia(entry, data.audioUrl, signal)
        if (signal.aborted) return null
        entry.duration = Number.isFinite(node.duration) && node.duration > 0 ? node.duration : null
        entry.expires = Date.parse(data.expiresAt) || Infinity
        entry.state = 'ready'
        node.onended = () => { if (player === node) stop() }
        node.onerror = () => {
          release(entry)
          entry.state = 'text_only'
        }
        return node
      } catch {
        return null
      } finally {
        clearTimeout(timer)
        if (entry.controller === controller) {
          if (entry.state === 'preparing_audio') {
            release(entry)
            entry.state = 'text_only'
          }
          entry.controller = null
          entry.promise = null
          entry.waiting = false
        }
      }
    })()
    entry.promise = task
    synthesis = task.then(() => {})
    return task
  }

  async function requestAudio(source, signal) {
    signal.throwIfAborted()
    let rejectAbort
    const aborted = new Promise((_, reject) => { rejectAbort = reject })
    const cancel = () => rejectAbort(signal.reason)
    signal.addEventListener('abort', cancel, { once: true })
    try {
      return await Promise.race([request(source, signal), aborted])
    } finally {
      signal.removeEventListener('abort', cancel)
    }
  }

  function settle(current, event, autoplay) {
    if (turn.value !== current) return
    if (!event) {
      current.state = 'failed'
      return
    }
    const entry = entryFor(event)
    entry.key = current.key
    entry.fresh = true
    turn.value = null
    if (isYayaTimeout(event)) {
      entry.state = 'failed'
      return
    }
    if (!voiceSource(event) || !canPlay()) {
      entry.state = 'text_only'
      return
    }
    entry.waiting = true
    const submitted = sequence
    const currentPlayback = playback
    void prepare(entry).then(node => {
      if (node && sequence === submitted && currentPlayback === playback && autoplay?.()) void play(event, { automatic: true })
    })
  }

  async function play(event, { retry = false, automatic = false } = {}) {
    if (!canPlay() || !voiceSource(event)) return
    const entry = entryFor(event)
    if (retry) {
      await prepare(entry)
      return
    }
    if (player && player === entry.node && !player.paused) {
      stop()
      return
    }
    stop()
    stopOther()
    const requested = playback
    const node = await prepare(entry)
    if (!node || requested !== playback || !canPlay()) return
    // Narration or recording may have started while the reply was being prepared.
    stopOther()
    player = node
    automaticPlayer = automatic
    try {
      configureAudio?.(node)
      await node.play()
      if (requested !== playback || player !== node) return
      media.value = node
      playingKey.value = entry.key
    } catch (error) {
      if (player !== node) return
      stop()
      if (error.name !== 'NotAllowedError') {
        release(entry)
        entry.state = 'text_only'
      }
    }
  }

  function expectedEvent(event) {
    const current = turn.value
    return current?.submitted && current.state === 'waiting_text' && event.source !== 'DEVICE' && event.eventType === current.type
      && (current.receiptId ? event.interactionEventId === current.receiptId : event.interactionEventId > current.afterId)
  }

  return { turn, entries, media, playingKey, preparing, failed, stage, begin, settle, play, stop, interrupt, stopAutomatic, clear, expectedEvent }
}

const autoplayKey = 'zhiya.reader.autoplay-replies'
export function useReplyAutoplay(stop) {
  const enabled = ref(true)
  try { enabled.value = localStorage.getItem(autoplayKey) !== 'off' } catch { /* Keep the local default. */ }
  function toggle() {
    enabled.value = !enabled.value
    try { localStorage.setItem(autoplayKey, enabled.value ? 'on' : 'off') } catch { /* Keep the local preference. */ }
    if (!enabled.value) stop()
  }
  return { enabled, toggle }
}
