import { mount } from '@vue/test-utils'
import { defineComponent, nextTick, shallowRef } from 'vue'
import { expect, it } from 'vitest'
import { useReaderAudio } from './AudioManager'

function reply() {
  return Object.assign(new EventTarget(), { paused: false, ended: false, muted: false, volume: 1, readyState: 4 })
}

it('tracks the current voice only and applies independent gain and master mute', async () => {
  localStorage.removeItem('zhiya.reader.sound')
  const voice = shallowRef(null)
  const narration = shallowRef(null)
  let sound
  const wrapper = mount(defineComponent({
    setup() {
      sound = useReaderAudio({ active: false, page: '1:1', recording: false, voice, narration })
      return () => null
    },
  }))
  try {
    const first = reply(), second = reply()
    voice.value = first
    expect(sound.speaking.value).toBe(true)
    voice.value = second
    first.dispatchEvent(new Event('ended'))
    expect(sound.speaking.value).toBe(true)
    second.dispatchEvent(new Event('waiting'))
    expect(sound.speaking.value).toBe(false)
    second.dispatchEvent(new Event('playing'))
    expect(sound.speaking.value).toBe(true)
    second.dispatchEvent(new Event('pause'))
    expect(sound.speaking.value).toBe(false)
    narration.value = reply()
    sound.settings.yayaVoice = .4
    sound.settings.narration = .7
    await nextTick()
    expect(second.volume).toBe(.4)
    expect(narration.value.volume).toBe(.7)
    sound.settings.muted = true
    await nextTick()
    expect([second.muted, narration.value.muted]).toEqual([true, true])
    expect(JSON.parse(localStorage.getItem('zhiya.reader.sound'))).toMatchObject({ muted: true, yayaVoice: .4, narration: .7 })
    sound.settings.muted = false
    await nextTick()
    expect([second.volume, narration.value.volume]).toEqual([.4, .7])
  } finally {
    wrapper.unmount()
    localStorage.removeItem('zhiya.reader.sound')
  }
})
