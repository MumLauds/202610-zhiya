<script setup>
import { channels, scenes } from '../audio/AudioManager'

const props = defineProps({ sound: { type: Object, required: true }, nativeSpeech: Boolean })
const settings = props.sound.settings
</script>

<template>
  <details class="reader-sound" @toggle="sound.prepareAmbient($event.target.open)">
    <summary>共读声音</summary>
    <div class="sound-settings">
      <label><input v-model="settings.muted" type="checkbox"> 总静音</label>
      <label><input :checked="settings.ambientEnabled" type="checkbox"
        @change="sound.setAmbientEnabled($event.target.checked)"> 开启环境音</label>
      <label class="sound-row">
        <span>环境音场景</span>
        <select v-model="settings.scene" :disabled="!settings.ambientEnabled">
          <option v-for="(label, key) in scenes" :key="key" :value="key">{{ label }}</option>
        </select>
      </label>
      <p v-if="settings.ambientEnabled && sound.ambientError.value" role="status">环境音暂未播放。
        <button type="button" class="text-button" @click="sound.retryAmbient">重试</button>
      </p>
      <label><input v-model="settings.sfxEnabled" type="checkbox"> 开启翻页音效</label>
      <label v-for="(label, channel) in channels" :key="channel" class="sound-row">
        <span>{{ label }}</span>
        <input v-model.number="settings[channel]" type="range" min="0" max="1" step=".05"
               :disabled="channel === 'ambient' && !settings.ambientEnabled || channel === 'sfx' && !settings.sfxEnabled"
               :aria-valuetext="Math.round(settings[channel] * 100) + '%'">
        <output>{{ Math.round(settings[channel] * 100) }}%</output>
      </label>
      <p v-if="nativeSpeech">浏览器语音在每次开始时应用音量。播放中可用总静音停止。</p>
      <label class="sound-row">
        <span>总音量</span>
        <input v-model.number="settings.master" type="range" min="0" max="1" step=".05"
               :aria-valuetext="Math.round(settings.master * 100) + '%'">
        <output>{{ Math.round(settings.master * 100) }}%</output>
      </label>
    </div>
  </details>
</template>

<style scoped>
.reader-sound { color: #43523c; font-size: .85rem; }
.reader-sound > summary {
  display: flex; align-items: center; gap: 7px; width: fit-content; min-height: 44px;
  cursor: pointer; font-size: .9rem; font-weight: 650; list-style: none;
}
.reader-sound > summary::-webkit-details-marker { display: none; }
.reader-sound > summary::before { content: '›'; font-size: 1.15em; transform-origin: center; }
.reader-sound[open] > summary::before { transform: rotate(90deg); }
.reader-sound > summary:focus-visible { outline: 2px solid #52745d; outline-offset: 2px; }
.sound-settings { display: grid; gap: 10px; padding: 8px 12px 12px; border-radius: 12px; background: #f6f4e9; }
.sound-settings input { accent-color: #467352; }
.sound-settings label { min-width: 0; vertical-align: middle; }
.sound-row { display: grid; grid-template-columns: 5em minmax(0, 1fr) auto; gap: 8px; align-items: center; }
.sound-row input, .sound-row select { min-width: 0; width: 100%; }
.sound-row output { min-width: 4ch; text-align: end; font-variant-numeric: tabular-nums; }
.sound-settings p { margin: 0; }
</style>
