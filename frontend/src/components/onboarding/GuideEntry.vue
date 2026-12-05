<script setup>
import { useOnboarding } from '../../composables/useOnboarding'
import AccountIcon from '../AccountIcon.vue'

defineProps({ compact: Boolean })
const flow = useOnboarding()
</script>

<template>
  <span v-if="flow?.available.value" class="entry-wrap">
    <button class="guide-entry" :class="{ 'guide-entry--compact': compact }"
      type="button" aria-label="使用指南" aria-haspopup="dialog" data-guide="header-help" @click="flow.openGuide">
      <AccountIcon name="book" /><span>使用指南</span>
    </button>
    <span v-if="!compact && flow.overlay.value === 'welcome'" class="entry-cue" aria-hidden="true">忘记怎么用？芽芽在这里。</span>
  </span>
</template>

<style scoped>
.entry-wrap { display: inline-flex; position: relative; flex: none; }
.entry-cue {
  position: absolute; inset: calc(100% + 10px) 0 auto auto; width: max-content; padding: .38rem .65rem;
  border-radius: .65rem; border: 1px solid #d6c895; background: #fff9e9; color: #57674a; font-size: .78rem;
  box-shadow: 0 3px 10px #53420c18; pointer-events: none;
}
.entry-cue::before {
  content: ''; position: absolute; top: -5px; right: 2.7rem; width: 8px; height: 8px;
  background: inherit; border: solid #d6c895; border-width: 1px 0 0 1px; transform: rotate(45deg);
}
@media (max-width: 900px) { .entry-cue { display: none; } }
.guide-entry {
  min-width: 44px; min-height: 44px; padding: 0 .72rem; display: inline-flex; align-items: center;
  justify-content: center; gap: .35rem; border: 1px solid #dbe6d0; border-radius: 999px;
  background: #eef4e4; color: #385b32; font-size: .88rem; font-weight: 700; white-space: nowrap;
}
.guide-entry:hover { background: #e2eed6; }
.guide-entry svg { width: 1.08rem; height: 1.08rem; flex: none; }
.guide-entry--compact { padding: 0 .55rem; }
.guide-entry--compact span { display: none; }
@media (max-width: 480px) {
  .guide-entry { padding: 0 .55rem; }
  .guide-entry span { display: none; }
}
</style>
