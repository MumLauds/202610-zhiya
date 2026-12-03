// A code identifies a feeling. Artwork is presentation and can change independently.
const child = {
  happy: ['开心', 'laugh'], love: ['喜欢', 'love'], scared: ['害怕', 'scared'], sad: ['难过', 'sad'],
  angry: ['生气', 'worried', '生气'], surprised: ['惊讶', 'surprised'], confused: ['困惑', 'think'],
  shy: ['害羞', 'smile', '害羞'], cheer: ['加油', 'encourage'], hug: ['抱抱', 'hug'],
}
const assistant = {
  neutral_gentle: ['温柔倾听', 'reading'], happy_smile: ['开心微笑', 'smile'], laugh_happy: ['开心大笑', 'laugh'],
  wink_playful: ['俏皮眨眼', 'wink'], encourage_smile: ['鼓励', 'encourage'], thinking_soft: ['思考', 'think'],
  surprised_soft: ['惊讶', 'surprised'], comfort_gentle: ['安慰', 'comfort'], worried_soft: ['担心', 'worried'],
  sad_soft: ['难过', 'sad'], excited_shine: ['期待', 'excited'], hug_comfort: ['抱抱', 'hug'],
}

function catalog(entries) {
  return Object.fromEntries(Object.entries(entries).map(([code, [label, image, badge]]) => [
    code, { code, label, url: new URL(`../assets/yaya-stickers/${image}.webp`, import.meta.url).href, badge },
  ]))
}
export const childStickers = catalog(child)
export const assistantStickers = catalog(assistant)

/** @typedef {{type: 'text', text: string} | {type: 'sticker', sticker_code: string, sameMessage?: true}} ReadingSegment */

/** @param {string | ReadingSegment[]} value */
export function readingInput(value, soloAnswer = false) {
  if (typeof value === 'string') {
    const text = value.trim()
    return text && [...text].length <= 200 ? { inputText: text } : null
  }
  if (!Array.isArray(value) || !value.length || value.length > 3) return null
  let texts = 0
  let stickers = 0
  let length = value.length - 1
  for (const segment of value) {
    if (segment?.type === 'text' && typeof segment.text === 'string' && segment.text.trim()) {
      length += [...segment.text].length
      texts++
    } else if (segment?.type === 'sticker' && Object.hasOwn(child, segment.sticker_code)) {
      length += [...`〔表情：${child[segment.sticker_code][0]}〕`].length
      stickers++
    } else return null
  }
  if (soloAnswer) {
    const option = value.find(segment => segment.type === 'text')
    return stickers === 1 && texts <= 1 && (!option || [...option.text].length <= 200) ? { segments: value } : null
  }
  return texts <= 2 && stickers <= 1 && length <= 200 ? { segments: value } : null
}
