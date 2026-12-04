import { describe, it, expect } from 'vitest'
import { webcrypto } from 'node:crypto'
import { parsePublicPairing, latestArrivalIsDevice } from './devicePairing'

const commitment = 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA'
const publicString = 'ZYPAIR/1:installation-001:' + commitment

describe('public device pairing', () => {
  it('computes a public fingerprint and validates an optional exact short code', async () => {
    const decoded = await parsePublicPairing(publicString, webcrypto.subtle)
    expect(decoded.deviceId).toBe('installation-001')
    expect(decoded.deviceCommitment).toBe(commitment)
    expect(decoded.fingerprint).toMatch(/^[0-9a-f]{4}-[0-9a-f]{4}$/)
    await expect(parsePublicPairing(publicString + ':' + decoded.fingerprint, webcrypto.subtle)).resolves.toEqual(decoded)
  })
  it.each([
    publicString + '\n', publicString + '=', ' ' + publicString,
    publicString.slice(0,-1) + 'B', publicString + ':00000000',
    publicString + ':ABCD-ABCD', publicString.replace('ZYPAIR/1','ZYPAIR/2'),
    publicString + ':0000-0000:extra', '00001234'
  ])('rejects noncanonical public strings', async value => {
    await expect(parsePublicPairing(value, webcrypto.subtle)).rejects.toThrow()
  })
  it('treats device arrival as a passive arrival until a new Web arrival', () => {
    const events = [{eventType:'PAGE_CHANGED',source:'DEVICE'},{eventType:'ANSWER'}]
    expect(latestArrivalIsDevice(events)).toBe(true)
    expect(latestArrivalIsDevice([...events,{eventType:'PAGE_CHANGED'}])).toBe(false)
  })
})
