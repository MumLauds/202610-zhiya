// The audition has a separate audio context and does not read production preferences.
export function createPlayer(onStatus) {
  let context
  let effects
  let volume = 0.2
  let playId = 0
  const buffers = new Map()
  const playing = new Set()

  function setVolume(value) {
    volume = value
    if (effects) effects.volume.gain.value = volume
  }

  async function unlock() {
    if (!context) {
      const Audio = window.AudioContext || window.webkitAudioContext
      if (!Audio) throw new Error('当前浏览器不支持 Web Audio。')
      context = new Audio()
      const duck = context.createGain()
      const output = context.createGain()
      duck.connect(output)
      output.connect(context.destination)
      effects = { duck, volume: output }
      setVolume(volume)
    }
    if (context.state !== 'running') await context.resume()
    if (context.state !== 'running') throw new Error('浏览器还没有解锁声音，请重试。')
  }

  function load(url) {
    if (buffers.has(url)) return buffers.get(url)
    const audio = context
    const pending = fetch(url).then(async response => {
      if (!response.ok) throw new Error('音频无法读取，请重试。')
      const bytes = await response.arrayBuffer()
      return new Promise((resolve, reject) => audio.decodeAudioData(bytes, resolve, reject))
    }).catch(error => {
      if (buffers.get(url) === pending) buffers.delete(url)
      throw error
    })
    buffers.set(url, pending)
    return pending
  }

  function stop() {
    playId += 1
    for (const source of playing) {
      source.onended = null
      source.stop()
      source.disconnect()
    }
    playing.clear()
    if (effects) {
      effects.duck.gain.cancelScheduledValues(context.currentTime)
      effects.duck.gain.setValueAtTime(1, context.currentTime)
    }
  }

  async function play(steps, label, narrationUrl = null) {
    stop()
    const request = playId
    onStatus('正在加载 · ' + label, true)
    try {
      await unlock()
      const [narration, ...clips] = await Promise.all([narrationUrl && load(narrationUrl), ...steps.map(({ url }) => load(url))])
      if (request !== playId || document.hidden) return
      const start = context.currentTime + 0.025
      if (narration) {
        effects.duck.gain.setValueAtTime(0.3, start)
        effects.duck.gain.setValueAtTime(1, start + narration.duration)
        schedule(narration, context.destination, start, request)
      }
      clips.forEach((clip, index) => schedule(clip, effects.duck, start + steps[index].at, request))
      onStatus('正在播放 · ' + label, true)
    } catch (error) {
      if (request !== playId) return
      stop()
      onStatus(error.message || '音频无法播放，请重试。', false)
    }
  }

  function schedule(buffer, output, at, request) {
    const source = context.createBufferSource()
    source.buffer = buffer
    source.connect(output)
    source.onended = () => {
      playing.delete(source)
      source.disconnect()
      if (request === playId && !playing.size) onStatus('播放结束。', false)
    }
    playing.add(source)
    source.start(at)
  }

  function dispose() {
    stop()
    if (context && context.state !== 'closed') void context.close().catch(() => {})
    buffers.clear()
    context = effects = undefined
  }

  return { play, stop, setVolume, dispose }
}
