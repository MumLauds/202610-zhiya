import { assistantStickers } from './readingStickers'

const artwork = {
  neutral: 'neutral_gentle',
  happy: 'happy_smile',
  curious: 'wink_playful',
  thinking: 'thinking_soft',
  surprised: 'surprised_soft',
  encouraging: 'encourage_smile',
  empathetic: 'comfort_gentle',
  excited: 'excited_shine',
}

export function yayaExpression(value) {
  const emotion = typeof value === 'string' && Object.hasOwn(artwork, value) ? value : 'neutral'
  return { emotion, url: assistantStickers[artwork[emotion]].url }
}
