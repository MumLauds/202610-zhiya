<script setup>
import { useOnboarding } from '../../composables/useOnboarding'
import YayaGuideBubble from './YayaGuideBubble.vue'

const flow = useOnboarding()
</script>

<template>
  <YayaGuideBubble v-if="flow?.overlay.value === 'welcome'" class="welcome-guide" title="欢迎来到知芽！" pose="wave" anchor="[data-guide='header-fullscreen']" hide-arrow
    action="开始探索" dismiss="暂时看看" @action="flow.explore" @dismiss="flow.pause">
    这里是和孩子一起探索故事的小天地。我们可以共读绘本、聊聊故事，还能记录每一次成长。
    <span class="welcome-guide-note">想全屏看？点右上角头像旁亮起的全屏按钮，再点一次就能退出。</span>
    <span class="welcome-guide-note">想再看教程，点顶部的「使用指南」。</span>
  </YayaGuideBubble>
  <YayaGuideBubble v-else-if="flow?.overlay.value === 'profiles'" title="接着准备阅读档案吧"
    action="前往儿童档案" dismiss="暂时看看" @action="flow.visit('profile')" @dismiss="flow.pause">
    选一个已有档案，或为孩子新建一个。
  </YayaGuideBubble>
</template>

<style scoped>
.welcome-guide-note { display: block; margin-top: .3rem; font-size: .8rem; }
</style>
