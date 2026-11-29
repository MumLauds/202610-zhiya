import { describe, expect, it } from 'vitest'
import { STRATEGY_LABELS } from '../../mobile/api/g10.js'
import { describeYayaReceipt } from './readingQuestions.js'

describe('Yaya fallback messages', () => {
  it.each([
    ['PROFILE_NOT_AUTHORIZED', '此儿童档案尚未获准使用芽芽在线回应'],
    ['PROFILE_CONSENT_REQUIRED', '此儿童档案需要家长授权后才能使用芽芽在线回应'],
    ['MODEL_GATEWAY_UNAVAILABLE', '芽芽的回应服务暂时不可用'],
    ['BUDGET_LEDGER_UNAVAILABLE', '暂时无法确认芽芽的回应额度'],
    ['DEPENDENCY_UNAVAILABLE', '芽芽暂时无法生成回应'],
  ])('uses the same text for receipt and mobile strategy %s', (reason, label) => {
    const receipt = { version: '2.0', action: 'PAUSE', decision: 'FALLBACK', reason }
    expect(describeYayaReceipt(receipt)).toBe(`${label}。`)
    expect(STRATEGY_LABELS[reason]).toBe(label)
  })
})
