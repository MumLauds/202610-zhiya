import { onMounted, onScopeDispose, reactive, ref, toValue, watch } from 'vue'

const storageKey = 'zhiya.reader.sound'
export const scenes = { breeze: '林间微风', rain: '轻轻下雨' }
export const channels = { ambient: '环境音', sfx: '翻页音效', yayaVoice: '芽芽语音', narration: '绘本朗读' }
const defaults = {
  ambientEnabled: false, ambient: .25, scene: 'breeze', sfxEnabled: true, sfx: .45,
  yayaVoice: 1, narration: 1, muted: false, avatar3d: true,
}

function readSettings() {
  const settings = { ...defaults }
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey))
    for (const [key, value] of Object.entries(defaults)) {
      const candidate = saved?.[key]
      if (typeof value === 'boolean' && typeof candidate === 'boolean') settings[key] = candidate
      if (typeof value === 'number' && Number.isFinite(candidate)) settings[key] = Math.max(0, Math.min(1, candidate))
    }
    if (Object.hasOwn(scenes, saved?.scene)) settings.scene = saved.scene
  } catch { /* Private browsing and older stored values use local defaults. */ }
  return settings
}

export function useReaderAudio({ active, page, recording, voice, narration, previewVoice }) {
  const settings = reactive(readSettings())
  const speaking = ref(false)
  const ambientError = ref(false)
  let unlocked = false
  let ambient = null
  let track = null
  let fx = null
  let fadeTimer

  function volume(channel) {
    return settings.muted ? 0 : settings[channel]
  }

  function configure(node, channel) {
    if (!node) return
    const level = volume(channel)
    node.muted = level === 0
    node.volume = level
  }

  function release(node) {
    if (!node) return
    node.pause()
    node.removeAttribute('src')
    node.load()
  }

  function pauseTrack() {
    clearInterval(fadeTimer)
    track = null
    if (!ambient) return
    ambient.onerror = null
    ambient.pause()
    ambient.volume = 0
  }

  function stopTrack() {
    pauseTrack()
    release(ambient)
    ambient = null
  }

  function stopEffects() {
    release(fx)
    fx = null
  }

  function fade(node, target, done) {
    clearInterval(fadeTimer)
    const start = performance.now()
    const from = node.volume
    fadeTimer = setInterval(() => {
      const ratio = Math.min(1, (performance.now() - start) / 280)
      node.volume = from + (target - from) * ratio
      if (ratio === 1) {
        clearInterval(fadeTimer)
        done?.()
      }
    }, 25)
  }

  function syncAmbient() {
    if (!toValue(active)) {
      stopTrack()
      stopEffects()
      return
    }
    if (document.hidden || toValue(recording) || settings.muted) {
      pauseTrack()
      stopEffects()
      return
    }
    const target = unlocked && settings.ambientEnabled && !settings.muted
      ? settings.ambient * (speaking.value || toValue(previewVoice) ? .2 : 1) : 0
    const key = JSON.stringify([settings.scene, toValue(page)])
    if (track && (!target || track.key !== key)) {
      const outgoing = track
      fade(ambient, 0, () => {
        if (track !== outgoing) return
        pauseTrack()
        if (outgoing.key !== key) ambient.currentTime = 0
        syncAmbient()
      })
      return
    }
    if (!target) return
    if (track) {
      fade(ambient, target)
      return
    }
    const node = ambient ??= new Audio()
    const source = '/assets/reader-sound/' + settings.scene + '.mp3'
    const incoming = { key }
    track = incoming
    const failed = () => {
      if (track !== incoming) return
      stopTrack()
      ambientError.value = true
    }
    node.onerror = failed
    if (!node.src.endsWith(source)) node.src = source
    node.loop = true
    node.volume = 0
    node.play().catch(failed)
    fade(node, target)
  }

  function flip() {
    if (!unlocked || !toValue(active) || document.hidden || toValue(recording) || !settings.sfxEnabled || !volume('sfx')) return
    if (!fx) fx = new Audio('/assets/reader-sound/page.mp3')
    configure(fx, 'sfx')
    fx.currentTime = 0
    fx.play().catch(() => {})
  }

  function setAmbientEnabled(enabled) {
    settings.ambientEnabled = enabled
    ambientError.value = false
    // Start an explicitly enabled loop inside the checkbox's user gesture.
    syncAmbient()
  }

  function unlock(event) {
    if (!event.isTrusted || !toValue(active)) return
    if (!unlocked || ambientError.value) {
      unlocked = true
      ambientError.value = false
      syncAmbient()
    }
  }

  watch(settings, () => {
    try { localStorage.setItem(storageKey, JSON.stringify(settings)) } catch { /* Keep the session settings. */ }
    if (!settings.sfxEnabled || !volume('sfx')) stopEffects()
    else configure(fx, 'sfx')
    configure(toValue(voice), 'yayaVoice')
    configure(toValue(narration), 'narration')
    ambientError.value = false
    syncAmbient()
  })
  watch(() => toValue(page), (current, previous) => {
    syncAmbient()
    if (current?.split(':')[0] === previous?.split(':')[0]) flip()
  })
  watch([() => toValue(active), () => toValue(recording), () => toValue(previewVoice), speaking], syncAmbient, { flush: 'post' })
  watch(() => toValue(narration), node => configure(node, 'narration'))
  watch(() => toValue(voice), (node, _, cleanup) => {
    if (!node) { speaking.value = false; return }
    configure(node, 'yayaVoice')
    const setPlaying = () => { speaking.value = !node.paused && !node.ended && node.readyState >= 3 }
    const setQuiet = () => { speaking.value = false }
    const quietEvents = ['pause', 'ended', 'error', 'waiting', 'emptied']
    node.addEventListener('playing', setPlaying)
    for (const name of quietEvents) node.addEventListener(name, setQuiet)
    setPlaying()
    cleanup(() => {
      node.removeEventListener('playing', setPlaying)
      for (const name of quietEvents) node.removeEventListener(name, setQuiet)
    })
  }, { flush: 'sync' })

  onMounted(() => {
    document.addEventListener('click', unlock, true)
    document.addEventListener('keydown', unlock, true)
    document.addEventListener('visibilitychange', syncAmbient)
  })
  onScopeDispose(() => {
    document.removeEventListener('click', unlock, true)
    document.removeEventListener('keydown', unlock, true)
    document.removeEventListener('visibilitychange', syncAmbient)
    stopTrack()
    stopEffects()
  })
  return { settings, speaking, ambientError, volume, configure, setAmbientEnabled }
}
