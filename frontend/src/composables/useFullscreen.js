import { inject, onBeforeUnmount, onMounted, provide, readonly, ref } from 'vue'

const fullscreenContext = Symbol('fullscreen')

export function provideFullscreen() {
  const root = document.documentElement
  const mode = ref('')
  const pending = ref(false)
  const notice = ref('')
  let noticeTimer
  let mounted = false

  function setMode(value) {
    mode.value = value
    if (value) root.dataset.zhiyaFullscreen = value
    else delete root.dataset.zhiyaFullscreen
  }

  function sync() {
    if (document.fullscreenElement === root) setMode('native')
    else if (mode.value === 'native') setMode('')
  }

  function showNotice(message) {
    clearTimeout(noticeTimer)
    notice.value = message
    if (message) noticeTimer = setTimeout(() => { notice.value = '' }, 4500)
  }

  function escapeViewport(event) {
    if (event.key !== 'Escape' || event.defaultPrevented || mode.value !== 'viewport' ||
        document.querySelector('dialog:modal, [role="dialog"][aria-modal="true"]')) return
    setMode('')
    showNotice('')
  }

  async function toggle() {
    if (pending.value) return
    showNotice('')
    if (mode.value === 'viewport') {
      setMode('')
      return
    }
    const exiting = document.fullscreenElement === root
    if (!exiting && (document.fullscreenEnabled === false || typeof root.requestFullscreen !== 'function' ||
        typeof document.exitFullscreen !== 'function')) {
      setMode('viewport')
      showNotice('已进入视口模式，浏览器栏仍可见。')
      return
    }
    pending.value = true
    try {
      if (exiting) await document.exitFullscreen()
      else await root.requestFullscreen()
      if (mounted) sync()
    } catch {
      if (mounted) {
        sync()
        if (exiting) showNotice('暂时无法退出全屏，可按 Esc 退出。')
        else if (mode.value !== 'native') {
          setMode('viewport')
          showNotice('浏览器拒绝了原生全屏，已切换为视口模式。')
        }
      }
    } finally {
      pending.value = false
    }
  }

  onMounted(() => {
    mounted = true
    sync()
    document.addEventListener('fullscreenchange', sync)
    document.addEventListener('keydown', escapeViewport)
  })
  onBeforeUnmount(() => {
    mounted = false
    document.removeEventListener('fullscreenchange', sync)
    document.removeEventListener('keydown', escapeViewport)
    clearTimeout(noticeTimer)
    setMode('')
  })

  const fullscreen = { mode: readonly(mode), pending: readonly(pending), notice: readonly(notice), toggle }
  provide(fullscreenContext, fullscreen)
  return fullscreen
}

export function useFullscreen() {
  return inject(fullscreenContext, null)
}
