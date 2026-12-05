<script setup>
import { useOnboarding } from '../../composables/useOnboarding'
import AccountIcon from '../AccountIcon.vue'

defineProps({ compact: Boolean })
const flow = useOnboarding()
</script>

<template>
  <button v-if="flow?.available.value" class="guide-entry" :class="{ 'guide-entry--compact': compact }"
    type="button" aria-label="使用指南" aria-haspopup="dialog" data-guide="header-help" @click="flow.openGuide">
    <AccountIcon name="book" /><span>使用指南</span>
  </button>
</template>

<style scoped>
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
