import { assistantStickers } from './readingStickers'

const codes = {
  neutral: 'neutral_gentle',
  happy: 'happy_smile',
  curious: 'wink_playful',
  thinking: 'thinking_soft',
  surprised: 'surprised_soft',
  encouraging: 'encourage_smile',
  empathetic: 'comfort_gentle',
  excited: 'excited_shine',
}

export const neutralYaya = assistantStickers[codes.neutral].url
export const expressions = Object.fromEntries(Object.entries(codes).map(([emotion, code]) => [
  emotion, { emotion, stickerId: 'yaya_' + emotion + '_01', url: assistantStickers[code]?.url ?? neutralYaya },
]))

export function yayaExpression(emotion) {
  return Object.hasOwn(expressions, emotion) ? expressions[emotion] : expressions.neutral
}

export function useNeutralYaya(event) {
  const image = event.currentTarget
  if (image.getAttribute('src') !== neutralYaya) image.src = neutralYaya
}
