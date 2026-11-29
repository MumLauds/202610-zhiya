import { onScopeDispose, ref } from 'vue'

export function useYayaReplyProgress() {
  const message = ref('')
  let timers = []

  function stop() {
    timers.forEach(timer => clearTimeout(timer))
    timers = []
    message.value = ''
  }

  function start() {
    stop()
    // Elapsed-time cues for a non-streaming request.
    message.value = '正在接收孩子的表达…'
    timers = [
      setTimeout(() => { message.value = '芽芽正在思考…' }, 350),
      setTimeout(() => { message.value = '芽芽还在组织回应…' }, 4500),
    ]
  }

  onScopeDispose(stop)
  return { message, start, stop }
}
