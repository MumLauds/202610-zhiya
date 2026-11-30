import { reactive, readonly } from 'vue'

const storageKey = 'zhiya.uiSound'
const clickClip = 'click-arseniiv'
const selectClip = 'select-troube'
const events = {
  click: clickClip,
  pageFlip: 'paper-beussa',
  navigate: clickClip,
  select: selectClip,
  success: 'success-giddster',
  open: clickClip,
  toggle: selectClip,
  yaya: 'yaya-giddster',
}
const soundFiles = [...new Set(Object.values(events))]
const settings = reactive({ enabled: true, volume: 0.2 })
export const uiSoundSettings = readonly(settings)

function readSettings(raw) {
  try {
    const saved = JSON.parse(raw)
    settings.enabled = typeof saved?.enabled === 'boolean' ? saved.enabled : true
    settings.volume = Number.isFinite(saved?.volume) ? Math.min(1, Math.max(0, saved.volume)) : 0.2
  } catch { /* an unusable preference does not prevent interaction */ }
}
try { readSettings(window.localStorage.getItem(storageKey)) } catch { /* storage is optional */ }

let context
let mix
let loads
let unlocking
let generation = 0
let speaking = false
let recording = false
let lastAccepted = -Infinity
const clips = new Map()
const playing = new Set()
const pending = new Set()

function updateGain() {
  if (mix) mix.gain.value = settings.volume * (speaking ? 0.3 : 1)
}

function stopSounds() {
  generation += 1
  pending.clear()
  for (const source of playing) {
    source.onended = null
    source.stop()
    source.disconnect()
  }
  playing.clear()
}

function persistSettings() {
  try { window.localStorage.setItem(storageKey, JSON.stringify(settings)) } catch { /* private mode */ }
}

export function setSoundEnabled(enabled) {
  settings.enabled = Boolean(enabled)
  if (!settings.enabled) stopSounds()
  persistSettings()
}

export function setSoundVolume(volume) {
  if (!Number.isFinite(volume)) return
  settings.volume = Math.min(1, Math.max(0, volume))
  if (!settings.volume) stopSounds()
  updateGain()
  persistSettings()
}

export function setUiSpeechActivity(isSpeaking, isRecording) {
  speaking = isSpeaking
  if (isRecording && !recording) stopSounds()
  recording = isRecording
  updateGain()
}

function loadClip(file) {
  if (clips.has(file)) return clips.get(file)
  const audio = context
  const base = import.meta.env.VITE_ASSET_BASE || import.meta.env.BASE_URL
  const clip = fetch(`${base}audio/ui/${file}.mp3`, { signal: loads.signal })
    .then(response => {
      if (!response.ok) throw new Error('UI sound unavailable')
      return response.arrayBuffer()
    })
    .then(bytes => new Promise((resolve, reject) => {
      // The callback form works in older WebKit as well as promise-based implementations.
      audio.decodeAudioData(bytes, resolve, reject)
    }))
    .catch(() => {
      if (clips.get(file) === clip) clips.delete(file)
      return null
    })
  clips.set(file, clip)
  return clip
}

export function preloadUiSounds() {
  if (context?.state !== 'running' || !settings.enabled) return Promise.resolve([])
  return Promise.all(soundFiles.map(loadClip))
}

export function unlockUiAudio() {
  if (!settings.enabled || document.hidden) return Promise.resolve(false)
  if (context?.state === 'running') return Promise.resolve(true)
  if (unlocking) return unlocking

  try {
    if (!context) {
      const AudioContext = window.AudioContext || window.webkitAudioContext
      if (!AudioContext) return Promise.resolve(false)
      context = new AudioContext()
      mix = context.createGain()
      mix.connect(context.destination)
      loads = new AbortController()
      updateGain()
    }
    const audio = context
    // Call resume synchronously inside the trusted gesture, including after iOS interruption.
    const attempt = Promise.resolve(audio.resume()).then(() => {
      if (context !== audio || audio.state !== 'running') return false
      void preloadUiSounds()
      return true
    }, () => false).finally(() => { if (unlocking === attempt) unlocking = null })
    unlocking = attempt
    return attempt
  } catch {
    return Promise.resolve(false)
  }
}

export async function playUiSound(name) {
  const file = Object.prototype.hasOwnProperty.call(events, name) ? events[name] : null
  if (!file || !settings.enabled || !settings.volume || recording
    || document.hidden || !context || playing.size + pending.size >= 2 || pendingHas(file)) return false

  const now = performance.now()
  if (now - lastAccepted < 85) return false
  lastAccepted = now
  const audio = context
  const turn = generation
  const request = { file }
  pending.add(request)
  try {
    if (audio.state !== 'running' && !await unlocking) return false
    const buffer = await loadClip(file)
    if (!buffer || generation !== turn || audio.state !== 'running' || document.hidden
      || performance.now() - now > 500) return false
    const source = audio.createBufferSource()
    source.buffer = buffer
    source.connect(mix)
    source.onended = () => {
      playing.delete(source)
      source.disconnect()
    }
    source.start()
    playing.add(source)
    return true
  } catch {
    return false
  } finally {
    pending.delete(request)
  }
}

function pendingHas(file) {
  return [...pending].some(request => request.file === file)
}

export function disposeUiSounds() {
  stopSounds()
  loads?.abort()
  clips.clear()
  const audio = context
  context = mix = loads = unlocking = null
  speaking = recording = false
  lastAccepted = -Infinity
  if (audio && audio.state !== 'closed') void audio.close().catch(() => {})
}

const controls = 'button, a[href], input[type="button"], [role="button"]'

export function initUiSounds() {
  const listeners = new AbortController()
  const options = { capture: true, signal: listeners.signal }
  const unlock = (event) => { if (event.isTrusted) void unlockUiAudio() }
  document.addEventListener('pointerup', unlock, options)
  document.addEventListener('touchend', unlock, { ...options, passive: true })
  document.addEventListener('keydown', unlock, options)
  document.addEventListener('click', (event) => {
    if (!event.isTrusted || event.button !== 0) return
    unlock(event)
    const control = event.target.closest?.(controls)
    if (!control || control.matches(':disabled, [aria-disabled="true"], [aria-current="page"]')) return
    const sound = control.closest('[data-ui-sound]')?.dataset.uiSound
    if (!sound && (control.type === 'submit' || control.matches('a[href]'))) return
    void playUiSound(sound || 'click')
  }, options)
  document.addEventListener('visibilitychange', () => { if (document.hidden) stopSounds() }, options)
  window.addEventListener('pagehide', (event) => { if (event.persisted) stopSounds(); else disposeUiSounds() }, options)
  window.addEventListener('storage', (event) => {
    if (event.key !== storageKey && event.key !== null) return
    readSettings(event.newValue)
    if (!settings.enabled || !settings.volume) stopSounds()
    updateGain()
  }, options)
  return () => { listeners.abort(); disposeUiSounds() }
}
