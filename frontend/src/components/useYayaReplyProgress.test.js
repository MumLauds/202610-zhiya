import { effectScope } from 'vue'
import { expect, it, vi } from 'vitest'
import { useYayaReplyProgress } from './useYayaReplyProgress.js'

it('shows elapsed-time cues only while a reply is pending', () => {
  vi.useFakeTimers()
  const scope = effectScope()
  try {
    const progress = scope.run(useYayaReplyProgress)
    progress.start()
    expect(progress.message.value).toBe('正在接收孩子的表达…')
    vi.advanceTimersByTime(350)
    expect(progress.message.value).toBe('芽芽正在思考…')
    vi.advanceTimersByTime(4150)
    expect(progress.message.value).toBe('芽芽还在组织回应…')
    progress.start()
    progress.stop()
    vi.advanceTimersByTime(5000)
    expect(progress.message.value).toBe('')
    progress.start()
    scope.stop()
    vi.advanceTimersByTime(5000)
    expect(progress.message.value).toBe('')
  } finally {
    scope.stop()
    vi.useRealTimers()
  }
})
