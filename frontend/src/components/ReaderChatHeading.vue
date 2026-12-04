<script setup>
import { computed } from 'vue'
import YayaAvatar from './YayaAvatar.vue'

const props = defineProps({
  titleId: String, media: Object, speaking: Boolean, thinking: Boolean, listening: Boolean, error: Boolean,
  autoplay: Boolean, showAutoplay: Boolean, avatar3d: { type: Boolean, default: true },
})
const state = computed(() => {
  if (props.listening) return 'listening'
  if (props.speaking) return 'speaking'
  if (props.thinking) return 'thinking'
  return props.error ? 'error' : 'idle'
})
defineEmits(['toggle-autoplay'])
</script>

<template>
  <header class="reader-chat-heading">
    <YayaAvatar compact :enabled="avatar3d" :data-yaya-state="state" :media="state === 'speaking' ? media : null"
      :speaking="state === 'speaking'" :thinking="state === 'thinking'" :listening="state === 'listening'" />
    <div class="reader-chat-title">
      <h2 :id="titleId">和芽芽聊聊</h2>
      <p class="reader-chat-intro">看到什么、想到什么，都可以和芽芽说。</p>
    </div>
    <button v-if="showAutoplay" class="reader-autoplay" type="button" role="switch" aria-label="芽芽回复自动播音"
            :aria-checked="autoplay" @click="$emit('toggle-autoplay')">
      <span>回复自动播音</span><span class="reader-autoplay-track" aria-hidden="true"></span>
    </button>
  </header>
</template>

<style scoped>
.reader-chat-heading { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; padding-block-end: 7px; border-bottom: 1px solid #ebdfcd; }
.reader-chat-title { flex: 1 1 150px; min-width: 0; }
.reader-chat-title h2 { margin: 0; }
.reader-chat-title p { margin: 4px 0 0; color: #695747; font-size: .82rem; line-height: 1.5; }
.reader-autoplay { display: flex; align-items: center; justify-content: space-between; gap: 6px; min-height: 44px; margin-inline-start: auto; padding: 4px; background: transparent; border: 0; color: #5d574b; font-size: .8rem; }
.reader-autoplay-track { display: inline-block; width: 34px; height: 19px; padding: 2px; border-radius: 12px; background: #73776e; }
.reader-autoplay-track::before { display: block; content: ""; width: 15px; height: 15px; background: white; border-radius: 50%; }
.reader-autoplay[aria-checked="true"] .reader-autoplay-track { background: #3c6a4b; }
.reader-autoplay[aria-checked="true"] .reader-autoplay-track::before { margin-inline-start: auto; }
@media (max-width: 560px) {
  .reader-chat-title { flex-basis: calc(100% - 68px); }
  .reader-autoplay { width: 100%; margin: 0; border-top: 1px solid #ebdfcd; }
}
</style>
