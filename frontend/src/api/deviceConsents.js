// Separate build-time opt-in, never implied by Web Agent consent or pairing UI.
export const deviceConsentUiEnabled = import.meta.env?.VITE_ZHIYA_DEVICE_CONSENT_UI === 'true'
export const deviceConsentOperations = Object.freeze(['ask', 'asr', 'tts'])
const statuses = new Set(['NOT_GRANTED', 'REVIEW_REQUIRED', 'EXPIRED'])
export function parseSealedConsent(data) {
  const capabilities = data?.capabilities
  if (!capabilities || Object.keys(capabilities).length !== 3) throw new Error('设备授权状态无法确认')
  return Object.fromEntries(deviceConsentOperations.map(op => {
    const entry = capabilities[op]
    if (!entry || !statuses.has(entry.status) || entry.deploymentEligible !== false || entry.grantAvailable !== false)
      throw new Error('设备授权状态无法确认')
    return [op, entry.status]
  }))
}
export async function manageDeviceConsent(request, profileId, signal, operation = null) {
  if (!Number.isSafeInteger(profileId) || profileId <= 0 ||
      (operation !== null && !deviceConsentOperations.includes(operation)))
    throw new Error('档案或能力无效')
  const root = '/child-profiles/' + profileId + '/device-consents'
  const result = await request(root + (operation === null ? '' : '/' + operation), {
    method: operation === null ? 'GET' : 'DELETE', cache: 'no-store',
    timeoutMs: 6000, redirect: 'error', signal,
  })
  return parseSealedConsent(result?.data)
}
