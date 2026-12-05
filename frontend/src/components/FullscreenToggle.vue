<script setup>
import { computed } from 'vue'
import { useFullscreen } from '../composables/useFullscreen'

const fullscreen = useFullscreen()
const label = computed(() => fullscreen?.mode.value === 'native' ? '退出全屏' :
  fullscreen?.mode.value === 'viewport' ? '退出视口模式' : '进入全屏')
</script>

<template>
  <button v-if="fullscreen" class="fullscreen-toggle" type="button" data-guide="header-fullscreen" :title="label" :aria-label="label"
    :aria-pressed="Boolean(fullscreen.mode.value)" :disabled="fullscreen.pending.value" @click="fullscreen.toggle">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"
      stroke-linejoin="round" aria-hidden="true">
      <path v-if="fullscreen.mode.value" d="M9 3v6H3m12-6v6h6M3 15h6v6m12-6h-6v6" />
      <path v-else d="M9 3H3v6m12-6h6v6m-18 6v6h6m12-6v6h-6" />
    </svg>
  </button>
  <Teleport v-if="fullscreen" to="body">
    <p class="fullscreen-notice" :class="{ 'fullscreen-notice--visible': fullscreen.notice.value }" role="status">
      {{ fullscreen.notice.value }}
    </p>
  </Teleport>
</template>

<style scoped>
.fullscreen-toggle {
  display: grid;
  place-items: center;
  flex: none;
  width: 44px;
  height: 44px;
  padding: 0;
  border: 1px solid var(--line, #e4d8c7);
  border-radius: 50%;
  color: var(--leaf-deep, #365846);
  background: #fffdf8;
  cursor: pointer;
}
.fullscreen-toggle svg { width: 19px; height: 19px; }
.fullscreen-toggle:hover:not(:disabled),
.fullscreen-toggle[aria-pressed="true"] { background: #e8efe5; border-color: #cfdcc9; }
.fullscreen-toggle:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
.fullscreen-notice {
  position: fixed;
  z-index: 85;
  inset: auto auto calc(16px + env(safe-area-inset-bottom)) 50%;
  transform: translateX(-50%);
  max-width: calc(100vw - 32px);
  width: max-content;
  margin: 0;
  pointer-events: none;
}
.fullscreen-notice--visible {
  padding: .6rem .9rem;
  border-radius: 12px;
  color: #fff;
  background: #365846;
}
</style>
