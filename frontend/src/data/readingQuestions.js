export function latestReadingQuestion(events, guidance) {
  // An answer that adds no question does not replace the active prompt.
  const followup = events.findLast(event => event.eventType === 'ANSWER'
    && typeof event.followupQuestion === 'string' && event.followupQuestion.trim())
  return followup && (!guidance || followup.interactionEventId > guidance.interactionEventId)
    ? { interactionEventId: followup.interactionEventId, eventType: 'ANSWER', outputText: followup.followupQuestion }
    : guidance
}

export function canPlayYayaReply(answer, revision, latestEventId) {
  if (!answer?.replyText) return false
  // Restored ANSWER events carry their event ID. Fresh writes also carry their revision.
  const current = answer.revision == null ? answer.interactionEventId === latestEventId : answer.revision === revision
  return current && answer.agentReceipt?.version === '2.0'
    && ['RESPOND', 'ASK_FOLLOWUP'].includes(answer.agentReceipt.action)
}

export function holdsYayaPrompt(answer, question) {
  return answer?.agentReceipt?.version === '2.0'
    && ['LISTEN', 'PAUSE', 'END_TOPIC'].includes(answer.agentReceipt.state)
    && answer.interactionEventId >= (question?.interactionEventId ?? 0)
}

export const yayaFallbackLabels = {
  API_TIMEOUT: '芽芽这次想得有点久，可以再试一次，或者先接着看绘本',
  API_CONNECTION_ERROR: '芽芽暂时连不上回应服务',
  API_HTTP_ERROR: '芽芽的回应服务暂时异常',
  MODEL_OUTPUT_INVALID: '芽芽的回应没有说完整',
  QUESTION_FORMAT: '芽芽这次的提问没有整理好',
  BUDGET_LIMIT: '芽芽今天的回应额度已用完',
  GUARDIAN_CALL_LIMIT: '这个账号今天的回应次数已用完',
  SESSION_CALL_LIMIT: '本次共读的回应次数已用完',
  AGENT_BUSY: '芽芽正在忙，稍后可以再试',
  CONTEXT_LIMIT: '这次要读的内容有点多，芽芽暂时接不上',
  CLIENT_DISCONNECTED: '连接中断',
  DEPENDENCY_UNAVAILABLE: '芽芽暂时无法生成回应',
  GUARDIAN_NOT_ENROLLED: '此账号暂未开通芽芽在线回应',
  PROFILE_NOT_AUTHORIZED: '此儿童档案尚未获准使用芽芽在线回应',
  PROFILE_CONSENT_REQUIRED: '此儿童档案需要家长授权后才能使用芽芽在线回应',
  // Retained for receipts saved before source-independent admission.
  BOOK_SOURCE_NOT_ALLOWED: '这本绘本暂不支持芽芽在线回应',
  BOOK_EVIDENCE_UNAVAILABLE: '这一页暂无可供芽芽参考的内容',
  MODEL_GATEWAY_UNAVAILABLE: '芽芽的回应服务暂时不可用',
  BUDGET_LEDGER_UNAVAILABLE: '暂时无法确认芽芽的回应额度',
  SAFETY_BLOCK: '请家长先一起看看',
}

const yayaActionLabels = {
  LISTEN: '芽芽正在陪孩子看。',
  PAUSE: '共读引导已暂停。',
  CLOSE_TOPIC: '这一轮话题已结束。',
  CONTINUE: '可以继续共读。',
}

export function describeYayaReceipt(receipt) {
  if (receipt?.version !== '2.0') return ''
  const fallback = receipt.decision === 'FALLBACK' && yayaFallbackLabels[receipt.reason]
  if (fallback) return `${fallback}。`
  return yayaActionLabels[receipt.action] ?? yayaActionLabels[receipt.state] ?? ''
}

// A replay may arrive after a newer event was restored from the session snapshot.
export function mergeReadingReceipt(events, receipt) {
  const index = events.findIndex(event => event.interactionEventId >= receipt.interactionEventId)
  if (index < 0) return [...events, receipt]
  if (events[index].interactionEventId === receipt.interactionEventId) {
    return events.map((event, i) => i === index ? { ...event, ...receipt } : event)
  }
  return [...events.slice(0, index), receipt, ...events.slice(index)]
}

export function timedOutReadingTurn(event, pageNumber) {
  if (event?.pageNumber !== pageNumber || !isYayaTimeout(event) || event.agentReceipt.inputRedacted
      || !event.inputText || !['ANSWER', 'ASK'].includes(event.eventType)) return null
  return { text: event.inputText, question: event.eventType === 'ASK' }
}

export function isYayaTimeout(event) {
  return event?.agentReceipt?.version === '2.0' && event.agentReceipt.decision === 'FALLBACK'
    && event.agentReceipt.reason === 'API_TIMEOUT'
}
