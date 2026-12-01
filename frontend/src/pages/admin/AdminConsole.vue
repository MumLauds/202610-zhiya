<script setup>
import { computed, ref } from 'vue'
import AccountIcon from '../../components/AccountIcon.vue'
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
const menu = ref(false)
const menuButton = ref(null)
const title = computed(() => adminSections.find(([key]) => key === props.section)?.[1] || '运营概览')

function closeMenu() {
  if (menu.value) menuButton.value?.focus()
  menu.value = false
}

function openSection(key) {
  closeMenu()
  emit('navigate', 'admin/' + key)
}
</script>

<template>
  <div class="management-console" @keydown.esc="closeMenu">
    <button v-if="menu" class="management-scrim" type="button" aria-label="关闭管理导航" @click="closeMenu" />
    <aside id="management-sidebar" class="management-sidebar" :class="{ 'is-open': menu }">
      <button class="management-brand" type="button" @click="openSection('overview')">
        <span class="management-mark"><AccountIcon name="sprout" /></span>
        <span><strong>知芽管理中心</strong><small>ZHIYA · Admin</small></span>
      </button>
      <nav aria-label="管理中心导航">
        <button v-for="[key, label, icon] in adminSections" :key="key" type="button"
                :aria-current="section === key ? 'page' : undefined" @click="openSection(key)">
          <AccountIcon :name="icon" />{{ label }}
        </button>
      </nav>
      <div class="management-sidebar-footer"><AccountIcon name="user" /> 系统管理员</div>
    </aside>

    <div class="management-workspace">
      <header class="management-top">
        <div>
          <button ref="menuButton" class="management-menu" type="button" aria-label="打开管理导航"
                  aria-controls="management-sidebar" :aria-expanded="menu" @click="menu = !menu">
            <AccountIcon name="grid" />
          </button>
          <span class="management-breadcrumb">管理中心 <AccountIcon name="chevron" /> {{ title }}</span>
        </div>
        <div>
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
