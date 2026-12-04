<script setup>
import { nextTick, ref, watch } from 'vue'
import { useOnboarding } from '../../composables/useOnboarding'
import OnboardingProgress from './OnboardingProgress.vue'
import yayaComplete from '../../assets/yaya-onboarding/complete.webp'
import './onboarding.css'

const props = defineProps({ session: Object, report: Object, target: Object })
const flow = useOnboarding()
const compact = ref(false)
watch(() => [props.session?.readingSessionId, props.session?.status, props.report?.status],
  () => flow?.observeReport(props.session, props.report), { immediate: true })
async function viewReport() {
  compact.value = true
  await nextTick()
  props.target?.focus()
}
</script>

<template>
  <section v-if="report?.status === 'READY' && flow?.showSummary(session)" class="guide-summary" aria-labelledby="guide-summary-title">
    <img v-if="!compact" class="guide-character" :src="yayaComplete" alt="" width="120" height="120">
    <div>
      <OnboardingProgress :step="5" />
      <h3 id="guide-summary-title">阅读之后，发现孩子的成长</h3>
      <p v-if="!compact">这次共读的小结已经准备好啦。一起看看读过的故事和互动，也可以在成长记录里回看。</p>
      <div class="guide-actions">
        <button v-if="!compact" class="guide-button" type="button" @click="viewReport">查看阅读小结 →</button>
        <button class="guide-button guide-button--quiet" type="button" @click="flow.goGrowth">去成长记录看看</button>
        <button class="guide-text-button" type="button" @click="flow.complete(session)">完成引导 ✓</button>
      </div>
    </div>
  </section>
</template>
