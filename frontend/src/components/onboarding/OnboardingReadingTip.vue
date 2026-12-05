<script setup>
import { useOnboarding } from '../../composables/useOnboarding'
import YayaGuideBubble from './YayaGuideBubble.vue'

defineProps({ session: Object, index: { type: Number, required: true }, stickers: Boolean })
const flow = useOnboarding()
const titles = ['听听芽芽的提问', '轮到宝贝分享啦', '完成本次共读']
const anchors = [
  '[data-guide="reader-yaya-question"]',
  '[data-guide="reader-answer-input"]:not(:disabled)',
  '[data-guide="reader-complete"]:not(:disabled)',
]
const composerHighlights = '[data-guide="reader-mic"]:not(:disabled), [data-guide="reader-sticker"]:not(:disabled)'
</script>

<template>
  <YayaGuideBubble v-if="flow?.activeTip(session) === index && flow.overlay.value !== 'guide'"
    class="reader-onboarding-tip" :title="titles[index]" :pose="index === 2 ? 'book' : 'smile'" :anchor="anchors[index]"
    :highlight="index === 1 ? composerHighlights : ''"
    :action="index < 2 ? '下一条' : ''" :dismiss="index === 2 ? '知道了' : '跳过提示'"
    @action="flow.nextTip(session)" @dismiss="flow.nextTip(session, true)">
    <span class="guide-count" :aria-label="`第 ${index + 1} 条，共 3 条`">{{ index + 1 }}/3</span>
    <template v-if="index === 0">芽芽会结合绘本提问，和宝贝一起观察、思考。</template>
    <template v-else-if="index === 1">可以用麦克风说出来、输入文字<span v-if="stickers">，或选一枚表情贴纸</span>。</template>
    <template v-else>读完就点这里完成共读，芽芽会为你整理阅读小结。</template>
  </YayaGuideBubble>
</template>

<style scoped>
.guide-count { color: #617340; font-variant-numeric: tabular-nums; margin-inline-end: .35rem; }
</style>
