import { onMounted, onScopeDispose, reactive, ref, toValue, watch } from 'vue'
import { createReaderMixer } from './ReaderAudioMixer'

const storageKey = 'zhiya.reader.sound'
export const scenes = { breeze: '林间微风', rain: '轻轻下雨' }
export const channels = { ambient: '环境音', sfx: '翻页音效', yayaVoice: '芽芽语音', narration: '绘本朗读' }
const defaults = {
  ambientEnabled: false, ambient: .25, scene: 'breeze', sfxEnabled: true, sfx: .45,
  yayaVoice: 1, narration: 1, master: 1, muted: false,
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
  const mixer = createReaderMixer(Object.keys(channels))
  const sources = new Set()
  let disposed = false
  let unlocked = false
  let gestureAt, unlockedAt, ambient, effect, effectVersion = 0

  function volume(channel) {
    return settings.muted ? 0 : settings[channel] * settings.master
  }

  function configure(element, channel) {
    if (!element) return
    const mixed = mixer.attach(element, channel)
    element.muted = mixed ? false : volume(channel) === 0
    element.volume = mixed ? 1 : volume(channel)
  }

  function updateGains() {
    const context = mixer.context
    if (!context) return
    const time = context.currentTime
    mixer.master.gain.setValueAtTime(settings.muted ? 0 : settings.master, time)
    mixer.channels.yayaVoice.gain.setValueAtTime(settings.yayaVoice, time)
    mixer.channels.narration.gain.setValueAtTime(settings.narration, time)
    mixer.channels.sfx.gain.setValueAtTime(settings.sfx, time)
    const ducking = speaking.value || toValue(previewVoice)
    mixer.channels.ambient.gain.setTargetAtTime(settings.ambient * (ducking ? .2 : 1), time, .04)
  }

  function playback(buffer, channel, loop) {
    const context = mixer.context
    const source = context.createBufferSource()
    const envelope = context.createGain()
    const time = context.currentTime
    source.buffer = buffer
    source.loop = loop
    source.connect(envelope)
    envelope.connect(mixer.channels[channel])
    envelope.gain.setValueAtTime(loop ? 0 : 1, time)
    if (loop) envelope.gain.linearRampToValueAtTime(1, time + .22)
    const player = { source, envelope, dispose() {
      source.onended = null
      source.disconnect()
      envelope.disconnect()
      sources.delete(player)
    } }
    sources.add(player)
    source.onended = player.dispose
    try { source.start() } catch (error) { player.dispose(); throw error }
    return player
  }

  function stop(player, fade = false) {
    if (!player || !sources.has(player)) return
    const now = mixer.context.currentTime
    if (fade && mixer.context.state === 'running') {
      const gain = player.envelope.gain
      if (gain.cancelAndHoldAtTime) gain.cancelAndHoldAtTime(now)
      else gain.cancelScheduledValues(now)
      gain.setTargetAtTime(0, now, .04)
      player.source.stop(now + .24)
    } else {
      player.source.stop()
      player.dispose()
    }
  }

  function endProbe(track) {
    clearTimeout(track.deadline)
    clearInterval(track.poll)
    if (track.analyser) {
      track.player.envelope.disconnect(track.analyser)
      track.analyser.disconnect()
      track.player.envelope.connect(mixer.channels.ambient)
      track.analyser = null
    }
  }

  function stopAmbient(fade = false) {
    const track = ambient
    ambient = null
    if (!track) return
    endProbe(track)
    stop(track.player, fade)
  }

  function stopEffects() {
    effectVersion++
    stop(effect)
    effect = null
  }

  function reportTiming(track, result) {
    window.dispatchEvent(new CustomEvent('zhiya:ambient-playback', { detail: {
      scene: track.scene, ...track.timing, ...track.asset?.timing, result,
    } }))
  }

  function fail(track, phase) {
    if (ambient !== track) return
    if (track.player) track.timing.contextTimeObserved = mixer.context.currentTime
    reportTiming(track, phase)
    stopAmbient()
    ambientError.value = true
  }

  function measureStart(track) {
    const context = mixer.context
    const analyser = context.createAnalyser()
    track.analyser = analyser
    analyser.fftSize = 256
    track.player.envelope.disconnect(mixer.channels.ambient)
    track.player.envelope.connect(analyser)
    analyser.connect(mixer.channels.ambient)
    const samples = new Float32Array(analyser.fftSize)
    track.poll = setInterval(() => {
      analyser.getFloatTimeDomainData(samples)
      if (!samples.some(value => Math.abs(value) > .0001)) return
      track.timing.firstSignalAt = performance.now()
      track.timing.contextTimeObserved = context.currentTime
      const output = context.getOutputTimestamp?.()
      if (output?.performanceTime) {
        track.timing.estimatedOutputAt = output.performanceTime + (context.currentTime - output.contextTime) * 1000
      }
      reportTiming(track, 'playing')
      endProbe(track)
    }, 16)
  }

  function canPlay() {
    return unlocked && !document.hidden && toValue(active) && !toValue(recording) && !settings.muted
  }

  function syncAmbient() {
    updateGains()
    if (!canPlay()) {
      stopAmbient()
      stopEffects()
      // Scene changes leave the previous loop fading until its scheduled stop.
      for (const player of sources) stop(player)
      return
    }
    if (!settings.ambientEnabled || !volume('ambient')) {
      stopAmbient(true)
      return
    }
    if (ambientError.value) return
    const key = JSON.stringify([settings.scene, toValue(page)])
    if (ambient?.key !== key) stopAmbient(true)
    const context = mixer.context
    if (!context) { ambientError.value = true; return }
    if (!ambient) {
      const scene = settings.scene
      const track = ambient = { key, scene, asset: mixer.buffer(scene), timing: {
        clickedAt: gestureAt, startRequestedAt: performance.now(),
      } }
      track.deadline = setTimeout(() => fail(track,
        context.state !== 'running' ? 'unlock' : track.player ? 'no-signal' : 'timeout'), 10000)
      void track.asset.loaded.then(buffer => {
        track.buffer = buffer
        if (ambient === track) syncAmbient()
      }, error => fail(track, error.message))
    }
    const track = ambient
    if (!track.buffer || track.player || context.state !== 'running') return
    try {
      track.timing.unlockedAt = unlockedAt ?? performance.now()
      track.timing.contextTimeStarted = context.currentTime
      track.player = playback(track.buffer, 'ambient', true)
      track.timing.startedAt = performance.now()
      measureStart(track)
    } catch { fail(track, 'play') }
  }

  function flip() {
    if (!canPlay() || !settings.sfxEnabled || !volume('sfx') || mixer.context?.state !== 'running') return
    stopEffects()
    const version = effectVersion
    void mixer.buffer('page').loaded.then(buffer => {
      if (version === effectVersion && canPlay() && mixer.context.state === 'running') effect = playback(buffer, 'sfx', false)
    }).catch(() => {})
  }

  function onContextState() {
    if (disposed) return
    if (mixer.context.state === 'running') {
      unlockedAt ??= performance.now()
      configure(toValue(voice), 'yayaVoice')
      configure(toValue(narration), 'narration')
    } else {
      unlockedAt = undefined
      // Discard the old render clock. The cached loop can restart on resume.
      if (ambient?.player) stopAmbient()
    }
    syncAmbient()
  }

  function resume() {
    const created = mixer.context
    const resumed = mixer.unlock()
    if (!created && mixer.context) mixer.context.addEventListener('statechange', onContextState)
    if (mixer.context?.state === 'running' && unlockedAt == null) unlockedAt = performance.now()
    void resumed.then(() => {
      if (!disposed && mixer.context?.state === 'running' && (unlockedAt == null || !ambient?.player)) onContextState()
    }, () => {
      if (ambient && mixer.context?.state !== 'running') fail(ambient, 'unlock')
    })
  }

  function unlock(event) {
    if (!event.isTrusted || !toValue(active)) return
    gestureAt = performance.now()
    unlocked = true
    if (mixer.context?.state !== 'running') resume()
    syncAmbient()
  }

  function setAmbientEnabled(enabled) {
    settings.ambientEnabled = enabled
    ambientError.value = false
    syncAmbient()
  }

  function retryAmbient() {
    ambientError.value = false
    syncAmbient()
  }

  function prepareAmbient(open) {
    if (open && mixer.context) mixer.buffer(settings.scene)
  }

  function visibilityChanged() {
    if (!document.hidden && unlocked && toValue(active) && mixer.context?.state !== 'running') resume()
    syncAmbient()
  }

  watch(settings, () => {
    try { localStorage.setItem(storageKey, JSON.stringify(settings)) } catch { /* Keep the session settings. */ }
    if (!settings.sfxEnabled || !volume('sfx')) stopEffects()
    configure(toValue(voice), 'yayaVoice')
    configure(toValue(narration), 'narration')
    syncAmbient()
  })
  watch(() => settings.scene, () => { ambientError.value = false }, { flush: 'sync' })
  watch(() => toValue(page), (current, previous) => {
    syncAmbient()
    if (current?.split(':')[0] === previous?.split(':')[0]) flip()
  })
  watch([() => toValue(active), () => toValue(previewVoice), speaking], syncAmbient, { flush: 'post' })
  watch(() => toValue(recording), recordingNow => {
    if (recordingNow) syncAmbient()
    else visibilityChanged()
  }, { flush: 'post' })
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
    document.addEventListener('visibilitychange', visibilityChanged)
  })
  onScopeDispose(() => {
    disposed = true
    document.removeEventListener('click', unlock, true)
    document.removeEventListener('keydown', unlock, true)
    document.removeEventListener('visibilitychange', visibilityChanged)
    mixer.context?.removeEventListener('statechange', onContextState)
    stopAmbient()
    stopEffects()
    for (const player of sources) stop(player)
    mixer.dispose()
  })
  return { settings, speaking, ambientError, volume, configure, setAmbientEnabled, retryAmbient, prepareAmbient }
}
