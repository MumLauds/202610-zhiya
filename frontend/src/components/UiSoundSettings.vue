<script setup>
import { onMounted, onUnmounted, ref, useId } from 'vue'
import { playUiSound, setSoundEnabled, setSoundVolume, uiSoundSettings, unlockUiAudio } from '../utils/uiSound'

const panelId = useId()
const anchor = ref(null)
const trigger = ref(null)
const open = ref(false)

function togglePanel() {
  open.value = !open.value
  if (open.value) void playUiSound('open')
}

function closeOnOutside(event) {
  if (!anchor.value?.contains(event.target)) open.value = false
}

function dismiss(event) {
  if (event.key !== 'Escape' || !open.value) return
  event.stopPropagation()
  open.value = false
  trigger.value?.focus()
}

async function toggleSound(event) {
  const enabled = event.target.checked
  setSoundEnabled(enabled)
  if (enabled && await unlockUiAudio()) void playUiSound('toggle')
}

function preview() {
  void unlockUiAudio()
  void playUiSound('yaya')
}

onMounted(() => document.addEventListener('pointerdown', closeOnOutside))
onUnmounted(() => document.removeEventListener('pointerdown', closeOnOutside))
</script>

<template>
  <div ref="anchor" class="sound-settings" data-ui-sound="none" @keydown="dismiss">
    <button
      ref="trigger"
      class="sound-trigger"
      type="button"
      :aria-label="uiSoundSettings.enabled ? '交互音效设置，已开启' : '交互音效设置，已关闭'"
      :aria-expanded="open"
      :aria-controls="open ? panelId : undefined"
      @click="togglePanel"
    >
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M11 5 6 9H3v6h3l5 4V5Z" />
        <template v-if="uiSoundSettings.enabled">
          <path d="M19.07 4.93a10 10 0 0 1 0 14.14M15.54 8.46a5 5 0 0 1 0 7.07" />
        </template>
        <template v-else>
          <path d="m22 9-6 6m0-6 6 6" />
        </template>
      </svg>
    </button>
    <section v-if="open" :id="panelId" class="sound-panel" aria-label="交互音效设置">
      <label class="sound-switch">
        <strong>交互音效</strong>
        <input :checked="uiSoundSettings.enabled" type="checkbox" @change="toggleSound">
      </label>
      <label class="sound-volume">
        <span>音量 <span aria-hidden="true">{{ Math.round(uiSoundSettings.volume * 100) }}%</span></span>
        <input
          :value="Math.round(uiSoundSettings.volume * 100)"
          :disabled="!uiSoundSettings.enabled"
          type="range" min="0" max="100" step="1"
          @input="setSoundVolume($event.target.valueAsNumber / 100)"
        >
      </label>
      <button class="sound-preview" type="button" :disabled="!uiSoundSettings.enabled || !uiSoundSettings.volume" @click="preview">试听音效</button>
    </section>
  </div>
</template>

<style scoped>
.sound-settings { position: relative; flex: none; }
.sound-trigger {
  display: grid;
  place-items: center;
  inline-size: 36px;
  block-size: 36px;
  padding: 0;
  border: 1px solid #d7dfce;
  border-radius: 50%;
  background: #fffdf5;
  color: #2f523c;
  cursor: pointer;
}
.sound-trigger[aria-expanded="true"], .sound-trigger:hover { background: #e8efe2; }
.sound-trigger svg { inline-size: 17px; block-size: 17px; }
.sound-panel {
  position: absolute;
  inset-block-start: calc(100% + 8px);
  inset-inline-end: 0;
  z-index: 32;
  inline-size: min(220px, 64vw);
  display: grid;
  gap: 12px;
  padding: 14px;
  border: 1px solid #d7dfce;
  border-radius: 14px;
  background: #fffcf2;
  color: #2f523c;
  box-shadow: 0 8px 24px #23422e26;
  font-size: 0.88rem;
}
.sound-switch, .sound-volume > span { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.sound-volume { display: grid; gap: 4px; }
.sound-panel input { margin: 0; padding: 0; accent-color: #396249; }
.sound-panel input[type="checkbox"] { inline-size: 19px; block-size: 19px; }
.sound-panel input[type="range"] { inline-size: 100%; }
.sound-preview {
  justify-self: start;
  padding: 5px 10px;
  border: 1px solid #d0dec8;
  border-radius: 8px;
  background: #eef2e6;
  color: #2f523c;
  font: inherit;
  cursor: pointer;
}
.sound-preview:disabled { cursor: default; opacity: 0.5; }
.sound-settings :focus-visible { outline: 2px solid #467557; outline-offset: 3px; }
</style>
