<script setup>
import { useOnboarding } from '../../composables/useOnboarding'
import { vModalFocus } from '../modalFocus'
import yaya from '../../assets/yaya-stickers/reading.webp'
import './onboarding.css'

const flow = useOnboarding()
const topics = [
  { title: '认识知芽', text: '和孩子一起读绘本、聊故事，把共读时光留在成长记录里。', action: '回到首页', page: 'home' },
  { title: '进入或退出全屏', text: '点顶部右上角、头像旁的全屏按钮。切换页面时会保持全屏，再点一次即可退出。桌面原生全屏也可以按 Esc 退出。' },
  { title: '儿童档案', text: '给每个孩子单独建立档案，记录年龄、兴趣和阅读进度。', action: '前往儿童档案', page: 'profile' },
  { title: '芽芽智能共读授权', text: '芽芽 2.0 的在线文字回应需要家长按档案授权，可随时撤回。基础阅读随时可用。', action: '管理智能共读授权', page: 'profile' },
  { title: '绘本馆与选书', text: '按年龄和主题找绘本，打开详情后开始亲子共读。', action: '前往绘本馆', page: 'library' },
  { title: '阅读互动', text: '边看绘本边聊聊，可以用语音、文字或贴纸分享想法。' },
  { title: '阅读小结与成长记录', text: '共读完成后查看本次小结，也可以在成长记录回看已读内容。', action: '查看成长记录', page: 'growth' },
  { title: '记忆小屋与创作工坊', text: '长期记忆需要单独授权。创作工坊可以把家长和孩子的点子做成原创绘本。',
    action: '打开记忆小屋', page: 'memory', next: '前往创作工坊' },
]
</script>

<template>
  <Teleport to="body">
    <div v-if="flow?.overlay.value === 'guide'" class="guide-backdrop" @click.self="flow.pause">
      <section v-modal-focus="flow.pause" role="dialog" aria-modal="true" aria-labelledby="onboarding-title"
        class="guide-paper guide-paper--help">
        <header class="guide-top">
          <h2 id="onboarding-title" tabindex="-1" data-modal-initial-focus>使用指南</h2>
          <button class="guide-close" type="button" aria-label="关闭使用指南" @click="flow.pause">×</button>
        </header>
        <p class="guide-help-intro"><img :src="yaya" alt="" width="48" height="48"> 有什么想了解的？芽芽陪你找一找。</p>
        <div class="guide-help">
          <details v-for="topic in topics" :key="topic.title">
            <summary>{{ topic.title }}</summary>
            <p>{{ topic.text }}</p>
            <div v-if="topic.action" class="guide-actions">
              <button class="guide-text-button" type="button" @click="flow.visit(topic.page)">{{ topic.action }}</button>
              <button v-if="topic.next" class="guide-text-button" type="button" @click="flow.visit('workshop')">{{ topic.next }}</button>
            </div>
          </details>
        </div>
        <div class="guide-actions">
          <button v-if="['PAUSED', 'IN_PROGRESS'].includes(flow.account.value.status) || ['PAUSED', 'IN_PROGRESS'].includes(flow.profileProgress.value)"
            class="guide-button" type="button" @click="flow.resume">继续新手引导 →</button>
          <button class="guide-button guide-button--quiet" type="button" @click="flow.restart">重新体验新手引导</button>
        </div>
      </section>
    </div>
  </Teleport>
</template>
