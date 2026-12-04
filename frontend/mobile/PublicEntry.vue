<script setup>
import YayaLoading from '../src/components/YayaLoading.vue'
import { onMounted, ref } from 'vue'
import App from './App.vue'
import { mobileSignInUrl } from '../src/data/mobileRoute'

const state = ref('checking')
async function checkSession() {
  state.value = 'checking'
  try {
    const response = await fetch('/api/v1/storybooks?pageSize=1&view=summary', { cache: 'no-store', signal: AbortSignal.timeout(8000) })
    if (response.status === 401) {
      window.location.replace(mobileSignInUrl(window.location.hash))
      return
    }
    state.value = response.ok ? 'ready' : 'unavailable'
  } catch {
    state.value = 'unavailable'
  }
}
onMounted(() => {
  performance.mark('zhiya:app-shell')
  return checkSession()
})
</script>

<template>
  <App v-if="state === 'ready'" public-site />
  <main v-else class="mobile-main">
    <YayaLoading v-if="state === 'checking'" label="正在确认登录状态…" />
    <template v-else>
      <p role="alert">暂时无法读取书架，请稍后重试。</p>
      <button type="button" class="button button-primary" @click="checkSession">重新连接</button>
    </template>
  </main>
</template>
