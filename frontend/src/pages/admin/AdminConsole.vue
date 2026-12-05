<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import AccountIcon from '../../components/AccountIcon.vue'
import FullscreenToggle from '../../components/FullscreenToggle.vue'
import { adminSections } from '../../data/adminSections'
import AdminEditorial from '../AdminPage.vue'
import AdminOverview from './AdminOverview.vue'
import AdminReadPanel from './AdminReadPanel.vue'
import './admin-console.css'

defineOptions({ inheritAttrs: false })
const props = defineProps({
  section: { type: String, default: 'overview' },
  auth: { type: Object, required: true },
})
const emit = defineEmits(['navigate', 'sign-out'])
const viewport = window.matchMedia?.('(max-width: 850px)')
const narrow = ref(viewport?.matches ?? false)
const menu = ref(false)
const menuButton = ref(null)
const sidebar = ref(null)
const title = computed(() => adminSections.find(([key]) => key === props.section)?.[1] || '运营概览')

function focusSection() {
  sidebar.value?.querySelector('[aria-current="page"]')?.focus()
}

function openMenu() {
  sidebar.value.showModal()
  menu.value = true
  focusSection()
}

function closeMenu() {
  if (!menu.value) return
  sidebar.value.close()
  menu.value = false
  menuButton.value.focus()
}

function dismissBackdrop(event) {
  if (!menu.value || event.target !== sidebar.value) return
  const { left, right, top, bottom } = sidebar.value.getBoundingClientRect()
  if (event.clientX < left || event.clientX >= right || event.clientY < top || event.clientY >= bottom) closeMenu()
}

async function resizeNavigation() {
  const restoreFocus = menu.value || sidebar.value?.contains(document.activeElement) || menuButton.value === document.activeElement
  closeMenu()
  narrow.value = viewport.matches
  await nextTick()
  if (restoreFocus) {
    if (narrow.value) menuButton.value?.focus()
    else focusSection()
  }
}

onMounted(() => viewport?.addEventListener('change', resizeNavigation))
onBeforeUnmount(() => viewport?.removeEventListener('change', resizeNavigation))

function openSection(key) {
  closeMenu()
  emit('navigate', 'admin/' + key)
}
</script>

<template>
  <div class="management-console">
    <component :is="narrow ? 'dialog' : 'aside'" id="management-sidebar" ref="sidebar" class="management-sidebar"
               aria-label="管理中心导航" @cancel.prevent="closeMenu" @click="dismissBackdrop">
      <button class="management-brand" type="button" @click="openSection('overview')">
        <span class="management-mark"><AccountIcon name="sprout" /></span>
        <span><strong>知芽管理中心</strong><small>ZHIYA · Admin</small></span>
      </button>
      <button v-if="narrow" class="secondary" type="button" @click="closeMenu">关闭导航</button>
      <nav aria-label="管理中心导航">
        <button v-for="[key, label, icon] in adminSections" :key="key" type="button"
                :aria-current="section === key ? 'page' : undefined" @click="openSection(key)">
          <AccountIcon :name="icon" />{{ label }}
        </button>
      </nav>
      <div class="management-sidebar-footer"><AccountIcon name="user" /> 系统管理员</div>
    </component>

    <div class="management-workspace">
      <header class="management-top">
        <div>
          <button ref="menuButton" class="management-menu" type="button" aria-label="打开管理导航"
                  aria-controls="management-sidebar" aria-haspopup="dialog" :aria-expanded="menu" @click="openMenu">
            <AccountIcon name="grid" />
          </button>
          <span class="management-breadcrumb">管理中心 <AccountIcon name="chevron" /> {{ title }}</span>
        </div>
        <div>
          <FullscreenToggle />
          <span class="management-identity"><AccountIcon name="user" />管理员<span v-if="auth.accountId"> #{{ auth.accountId }}</span></span>
          <button class="secondary" type="button" @click="emit('sign-out')">退出登录</button>
        </div>
      </header>

      <main class="management-main">
        <AdminOverview v-if="section === 'overview'" />
        <template v-else>
          <h1>{{ title }}</h1>
          <AdminEditorial v-if="section === 'storybooks' || section === 'knowledge'" :key="section" :section="section" v-bind="$attrs" />
          <section v-else-if="section === 'original-review'" class="management-panel">
            <h2>平台审核队列暂未开放</h2>
            <p>家庭原创绘本由家长在创作工坊管理。平台队列需要独立的内容提交与授权流程。</p>
          </section>
          <AdminReadPanel v-else :key="section" :section="section" />
        </template>
      </main>
    </div>
  </div>
</template>
