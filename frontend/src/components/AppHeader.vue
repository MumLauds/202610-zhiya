<script setup>
import { computed } from 'vue'
import BrandLogo from './BrandLogo.vue'
import FullscreenToggle from './FullscreenToggle.vue'
import ProfileAvatar from './ProfileAvatar.vue'
import GuideEntry from './onboarding/GuideEntry.vue'

const props = defineProps({
  route: { type: Object, required: true },
  auth: { type: Object, required: true },
  guardianAvatar: { type: String, default: '' },
})

const emit = defineEmits(['navigate'])

const readerItems = [
  { label: '首页', path: 'home', icon: '/assets/figma-prototype/icon-house.svg' },
  { label: '绘本馆', path: 'library', icon: '/assets/figma-prototype/icon-bookmark.svg' },
  { label: '创作工坊', path: 'workshop', icon: '/assets/figma-prototype/icon-spark.svg' },
  { label: '个人中心', path: 'account/overview', icon: '/assets/figma-prototype/icon-users.svg' },
]
const items = computed(() => props.auth.role === 'ADMIN'
  ? [
      { label: '首页', path: 'home', icon: '/assets/figma-prototype/icon-house.svg' },
      { label: '管理中心', path: 'admin/overview', icon: '/assets/figma-prototype/icon-bookmark.svg' },
    ]
  : readerItems)

function current(path) {
  if (path === 'home') return ['home'].includes(props.route.name)
  if (path.startsWith('admin')) return props.route.name === 'admin'
  if (path === 'library') return ['library', 'detail', 'reader'].includes(props.route.name)
  if (path === 'workshop') return props.route.name === 'workshop'
  return path === 'account/overview' && props.route.name === 'account'
}
</script>

<template>
  <header class="site-header">
    <div class="page-width header-inner">
      <button class="brand-button" type="button" aria-label="返回知芽绘本首页" @click="emit('navigate', 'home')">
        <BrandLogo />
      </button>
      <nav class="top-nav" aria-label="主导航">
        <button
          v-for="item in items"
          :key="item.path"
          class="nav-button"
          :class="{ active: current(item.path) }"
          :aria-current="current(item.path) ? 'page' : undefined"
          type="button"
          @click="emit('navigate', item.path)"
        >
          <img class="nav-icon" :src="item.icon" alt="">
          <span>{{ item.label }}</span>
        </button>
      </nav>
      <div class="header-spacer" />
      <div class="header-family">
        <GuideEntry v-if="auth.authenticated && auth.role === 'GUARDIAN'" />
        <FullscreenToggle />
        <button class="avatar-button" type="button" aria-label="打开账号" @click="emit('navigate', auth.authenticated ? (auth.role === 'ADMIN' ? 'admin/overview' : 'account/overview') : 'auth')">
          <ProfileAvatar :avatar="guardianAvatar" :nickname="auth.nickname" />
        </button>
      </div>
    </div>
  </header>
</template>

<style scoped>
.avatar-button { padding: 0; }
.header-family { display: flex; align-items: center; gap: 8px; flex: none; }
.avatar-button > .profile-avatar-art { width: 100%; height: 100%; }
</style>
