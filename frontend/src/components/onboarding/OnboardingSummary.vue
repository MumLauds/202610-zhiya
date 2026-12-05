<script setup>
import { nextTick, ref, watchEffect } from 'vue'
import { useOnboarding } from '../../composables/useOnboarding'
import YayaGuideBubble from './YayaGuideBubble.vue'
import './onboarding.css'

const props = defineProps({ session: Object, report: Object, target: Object })
const flow = useOnboarding()
const compact = ref(false)
watchEffect(() => flow?.observeReport(props.session, props.report))
async function viewReport() {
  compact.value = true
  await nextTick()
  props.target?.focus()
}
</script>

<template>
  <YayaGuideBubble v-if="report?.status === 'READY' && flow?.showSummary(session)" class="guide-summary"
    title="太棒啦！你和宝贝完成了一次温暖的共读。" pose="celebrate"
    :action="compact ? '' : '查看阅读小结'" dismiss="完成引导" @action="viewReport" @dismiss="flow.complete(session)">
    以后想找帮忙，点头像旁的「使用指南」，芽芽随时都在。
    <template #actions><button class="guide-text-button" type="button" @click="flow.complete(session); flow.goGrowth()">去成长记录看看</button></template>
  </YayaGuideBubble>
</template>
