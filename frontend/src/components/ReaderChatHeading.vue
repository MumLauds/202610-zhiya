<script setup>
import { computed } from 'vue'
import YayaAvatar from './YayaAvatar.vue'
import ReaderAvatarToggle from './ReaderAvatarToggle.vue'
import { avatar3d } from '../data/yayaAvatarPreference'

const props = defineProps({
  titleId: String, thinking: Boolean, listening: Boolean, error: Boolean,
})
const state = computed(() => {
  if (props.listening) return 'listening'
  if (props.thinking) return 'thinking'
  return props.error ? 'error' : 'idle'
})
</script>

<template>
  <header class="reader-chat-heading">
    <YayaAvatar compact :enabled="avatar3d" :data-yaya-state="state"
      :thinking="state === 'thinking'" :listening="state === 'listening'" />
    <div class="reader-chat-title">
      <h2 :id="titleId">和芽芽聊聊</h2>
      <p class="reader-chat-intro">看到什么、想到什么，都可以和芽芽说。</p>
    </div>
    <ReaderAvatarToggle />
  </header>
</template>

<style scoped>
.reader-chat-heading { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; padding-block-end: 7px; border-bottom: 1px solid #ebdfcd; }
.reader-chat-title { flex: 1 1 150px; min-width: 0; }
.reader-chat-title h2 { margin: 0; }
.reader-chat-title p { margin: 4px 0 0; color: #695747; font-size: .82rem; line-height: 1.5; }
@media (max-width: 560px) {
  .reader-chat-title { flex-basis: 135px; }
}
</style>
