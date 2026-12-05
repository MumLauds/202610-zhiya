<script setup>
import { nextTick, ref, watch } from 'vue'
import { childStickers } from '../data/readingStickers'
import ReadingSticker from './ReadingSticker.vue'
const props = defineProps({ disabled: Boolean, selectOnly: Boolean })
const emit = defineEmits(['select'])
const open = ref(false)
const trigger = ref(null)
function close() {
  open.value = false
  nextTick(() => trigger.value?.focus())
}
function select(code) {
  close()
  emit('select', code)
}
watch(() => props.disabled, disabled => { if (disabled) open.value = false })
</script>
<template>
  <div class="feelings" @keydown.esc.stop="close" @focusout="!$event.currentTarget.contains($event.relatedTarget) && (open = false)">
    <button ref="trigger" class="feelings-toggle" type="button" data-guide="reader-sticker" :disabled="disabled" :aria-expanded="open"
        aria-label="选择共读表情" title="选择共读表情" @click="open = !open">
      <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true">
        <circle cx="12" cy="12" r="9" />
        <path d="M8.2 13.5a4.2 4.2 0 0 0 7.6 0" />
        <g fill="currentColor" stroke="none"><circle cx="9" cy="9.5" r="1" /><circle cx="15" cy="9.5" r="1" /></g>
      </svg>
    </button>
    <div v-if="open" class="feelings-panel" role="group" aria-label="共读表情">
      <button v-for="sticker in childStickers" :key="sticker.code" type="button" :aria-label="(selectOnly ? '选择' : '发送') + sticker.label + '表情'"
          @click="select(sticker.code)"><ReadingSticker :sticker="sticker" /><span>{{ sticker.label }}</span></button>
    </div>
  </div>
</template>
<style scoped>
.feelings-toggle {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: #51674c;
  cursor: pointer;
}
@media (hover: hover) {
  .feelings-toggle:enabled:hover { background: #eff2e4; color: #34553a; }
}
.feelings-toggle:enabled:active, .feelings-toggle[aria-expanded="true"] { background: #e4ebd7; color: #34553a; }
.feelings-toggle:focus-visible { outline: 2px solid #58764e; outline-offset: -3px; }
.feelings-toggle:disabled { opacity: .5; cursor: default; }
.feelings-panel {
  position: absolute;
  z-index: 6;
  bottom: calc(100% + 6px);
  inset-inline-end: clamp(0px, 100% - 280px, 64px);
  box-sizing: border-box;
  width: min(280px, 100%);
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  padding: 6px;
  background: #fffcf5;
  border: 1px solid #d9dfce;
  border-radius: 14px;
  box-shadow: 0 5px 20px #35482926;
}
.feelings-panel button { display: grid; justify-items: center; border: 0; border-radius: 8px; padding: 3px; background: #faf7ec; color: #36563d; cursor: pointer; font: inherit; font-size: .75rem; }
.feelings-panel :deep(small) { display: none; }
.feelings-panel button:hover { background: #e7efd9; }
.feelings-panel :deep(.reading-sticker) { width: 2.2rem; height: 2.2rem; line-height: 2.2rem; }
</style>
