// Only public ZYPAIR/1 information is accepted; never accept proof, token or claim code.
const ID = /^[A-Za-z0-9_-]{16,64}$/
const COMMITMENT = /^[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]$/
export async function parsePublicPairing(value, subtle = globalThis.crypto?.subtle) {
  if (typeof value !== 'string' || value.length > 128 || /[^\x21-\x7e]/.test(value) || !subtle) throw new Error('配对串无效或浏览器不支持安全校验')
  const parts = value.split(':')
  if (![3, 4].includes(parts.length) || parts[0] !== 'ZYPAIR/1'
      || !ID.test(parts[1]) || !COMMITMENT.test(parts[2])) throw new Error('配对串格式不正确')
  const bytes = new Uint8Array(await subtle.digest('SHA-256', new TextEncoder().encode(parts[2])))
  const hex = [...bytes.slice(0, 4)].map(x => x.toString(16).padStart(2,'0')).join('')
  const fingerprint = hex.slice(0,4) + '-' + hex.slice(4)
  if (parts.length === 4 && parts[3] !== fingerprint) throw new Error('短纹不一致，请重新扫描设备')
  return { deviceId: parts[1], deviceCommitment: parts[2], fingerprint }
}
export function pairingIsLive(pairing) {
  return Boolean(pairing && ['PENDING','ACTIVE'].includes(pairing.status))
}
export function latestArrivalIsDevice(events) {
  return events?.findLast(event => ['STARTED','PAGE_CHANGED','BRANCH_CHOSEN'].includes(event.eventType))?.source === 'DEVICE'
}
