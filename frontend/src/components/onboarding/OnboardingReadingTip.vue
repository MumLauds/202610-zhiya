<script setup>
import { nextTick } from 'vue'
import { useOnboarding } from '../../composables/useOnboarding'
import OnboardingProgress from './OnboardingProgress.vue'
import './onboarding.css'

defineProps({ session: Object, index: { type: Number, required: true } })
const flow = useOnboarding()
async function advance(session) {
  flow.nextTip(session)
  await nextTick()
  document.querySelector('[data-onboarding-tip]')?.focus()
}
const tips = [
  ['听听芽芽的提问', '读到有趣的地方，芽芽会根据绘本开个话头。'],
  ['说说孩子的想法', '可以用麦克风说出来，也可以用文字告诉芽芽。'],
  ['结束这次共读', '读完就点这里，生成后可以查看这次阅读的小结。'],
]
</script>

<template>
  <aside v-if="flow?.activeTip(session) === index" class="guide-reading-tip" tabindex="-1" data-onboarding-tip aria-label="芽芽共读提示"
    @keydown.esc.stop="flow.nextTip(session, true)">
    <div class="guide-reading-copy" aria-live="polite">
      <strong>{{ tips[index][0] }}</strong>
      <p>{{ tips[index][1] }}</p>
    </div>
    <div class="guide-tip-actions">
      <OnboardingProgress :step="4" />
      <button v-if="index < 2" class="guide-text-button" type="button" @click="advance(session)">下一条</button>
      <button class="guide-text-button" type="button" @click="flow.nextTip(session, true)">{{ index === 2 ? '知道了' : '跳过提示' }}</button>
    </div>
  </aside>
</template>
