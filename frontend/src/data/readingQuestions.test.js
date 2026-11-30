import { describe, expect, it } from 'vitest'
import { STRATEGY_LABELS } from '../../mobile/api/g10.js'
import { describeYayaReceipt, yayaFallbackLabels } from './readingQuestions.js'

describe('Yaya fallback messages', () => {
  it('shares every fallback code and preserves legacy and reply-only behavior', () => {
    for (const [reason, label] of Object.entries(yayaFallbackLabels)) {
      expect(STRATEGY_LABELS[reason]).toBe(label)
      expect(describeYayaReceipt({ version: '2.0', decision: 'FALLBACK', reason })).toBe(`${label}。`)
    }
    expect(STRATEGY_LABELS.TIMEOUT_FALLBACK).toBe('超时回退')
    expect(describeYayaReceipt({ version: '2.0', decision: 'REPLY_ONLY', reason: 'QUESTION_FORMAT' })).toBe('')
    expect(describeYayaReceipt({ version: '2.0', decision: 'UNCHANGED', action: 'RESPOND', state: 'CONTINUE' }))
      .toBe('可以继续共读。')
  })

  it.each([
    ['API_TIMEOUT', '芽芽这次想得有点久，可以再试一次，或者先接着看绘本'],
    ['API_HTTP_ERROR', '芽芽的回应服务暂时异常'],
    ['GUARDIAN_NOT_ENROLLED', '此账号暂未开通芽芽在线回应'],
    ['PROFILE_NOT_AUTHORIZED', '此儿童档案尚未获准使用芽芽在线回应'],
    ['PROFILE_CONSENT_REQUIRED', '此儿童档案需要家长授权后才能使用芽芽在线回应'],
    ['BOOK_SOURCE_NOT_ALLOWED', '这本绘本暂不支持芽芽在线回应'],
    ['BOOK_EVIDENCE_UNAVAILABLE', '这一页暂无可供芽芽参考的内容'],
    ['MODEL_GATEWAY_UNAVAILABLE', '芽芽的回应服务暂时不可用'],
    ['BUDGET_LEDGER_UNAVAILABLE', '暂时无法确认芽芽的回应额度'],
    ['DEPENDENCY_UNAVAILABLE', '芽芽暂时无法生成回应'],
  ])('uses the same text for receipt and mobile strategy %s', (reason, label) => {
    const receipt = { version: '2.0', action: 'PAUSE', decision: 'FALLBACK', reason }
    expect(describeYayaReceipt(receipt)).toBe(`${label}。`)
    expect(STRATEGY_LABELS[reason]).toBe(label)
  })
})
