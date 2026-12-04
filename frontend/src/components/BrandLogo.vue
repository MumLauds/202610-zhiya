<script setup>
defineProps({ compact: Boolean })
const leafUrl = '/assets/brand-leaf.svg'
</script>

<template>
  <span class="brand-logo" :class="{ 'brand-logo--compact': compact }">
    <svg class="brand-logo__mark" viewBox="0 0 94 116" width="41" height="50" aria-hidden="true" focusable="false">
      <!-- Crop the transparent original at the collar, retaining the face and both sprouts. -->
      <svg class="brand-logo__mascot" x="10" y="1" width="74" height="68" viewBox="34 0 211 194" overflow="hidden">
        <image href="/assets/account-yaya.webp" width="279" height="400" />
      </svg>
      <image :href="leafUrl" x="0" y="63" width="94" height="53" />
      <g fill="#ffdfc4" stroke="#58613d" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M23 68c1-3 5-4 9-3 4 1 5 4 4 6-1 2-3 2-4 0 0 3-3 3-4 1-1 2-4 1-5-1-1-1-1-2 0-3Z" />
        <path d="M58 71c-1-2 0-5 3-6 4-2 8-1 10 2 1 2 0 4-2 5-2 1-3 0-4-1-1 2-4 3-5 0-1 1-2 1-2 0Z" />
      </g>
    </svg>
    <span class="brand-logo__copy"><strong>知芽绘本</strong><small>AI 亲子共读</small></span>
  </span>
</template>

<style scoped>
@font-face {
  font-family: 'Ma Shan Zheng';
  src: url('/assets/fonts/zhiya-wordmark.woff2') format('woff2');
  font-style: normal;
  font-weight: 400;
  font-display: swap;
  unicode-range: U+672C, U+77E5, U+7ED8, U+82BD;
}

.brand-logo {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  color: var(--ink, #24372d);
  text-align: left;
  white-space: nowrap;
}

.brand-logo__mark {
  display: block;
  width: auto;
  height: var(--brand-logo-height, 48px);
  flex: none;
}

.brand-logo__copy strong {
  display: block;
  color: #344a24;
  font-family: 'Ma Shan Zheng', 'Kaiti SC', KaiTi, var(--font-story);
  font-size: 24px;
  font-weight: 400;
  line-height: 1.08;
  letter-spacing: .035em;
}

.brand-logo__copy small {
  display: flex;
  align-items: center;
  gap: 5px;
  margin-top: 3px;
  color: #59684e;
  font-size: 10px;
  line-height: 1.3;
  letter-spacing: .11em;
}

.brand-logo__copy small::before,
.brand-logo__copy small::after {
  content: '';
  flex: 1 0 4px;
  height: 1px;
  background: #9eae74;
}

.brand-logo--compact { --brand-logo-height: 38px; gap: 7px; }
.brand-logo--compact strong { font-size: 20px; }

@media (max-width: 900px) {
  .brand-logo:not(.brand-logo--compact) { --brand-logo-height: 44px; }
}

@media (max-width: 640px) {
  .brand-logo:not(.brand-logo--compact) { --brand-logo-height: 40px; min-height: 42px; }
  .brand-logo:not(.brand-logo--compact) strong { font-size: 22px; }
}

@media (hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference) {
  .brand-logo__mascot { transition: transform 160ms ease-out; }
  .brand-logo:hover .brand-logo__mascot { transform: translateY(-2px); }
}
</style>
