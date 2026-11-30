export const avatarPresets = {
  guardian: [
    ['rabbit', '小兔'], ['bear', '小熊'], ['fox', '小狐狸'],
    ['frog', '小青蛙'], ['whale', '小鲸鱼'], ['owl', '猫头鹰'],
  ],
  child: [
    ['red-panda', '小熊猫'], ['fawn', '小鹿'], ['penguin', '小企鹅'],
    ['elephant', '小象'], ['kitten', '小猫'], ['puppy', '小狗'],
  ],
}
export const childAvatarPrefix = 'zhiya.childAvatar.'

const maxAvatarLength = 380_000
const imageTypes = ['image/jpeg', 'image/png', 'image/webp']
const imageData = /^data:image\/(png|jpeg|webp);base64,[a-z0-9+/=]+$/i

export function guardianAvatarKey(accountId) {
  return accountId ? `zhiya.guardianAvatar.${accountId}` : null
}

export function childAvatarKey(accountId, profileId) {
  return accountId && profileId ? `${childAvatarPrefix}${accountId}.${profileId}` : null
}

function isAvatarImage(value) {
  return typeof value === 'string' && value.length <= maxAvatarLength && imageData.test(value)
}

function isAvatar(key, value) {
  const kind = key.startsWith(childAvatarPrefix) ? 'child' : 'guardian'
  return avatarPresets[kind].some(([id]) => value === id) || isAvatarImage(value)
}

export function readProfileAvatar(key) {
  if (!key) return ''
  try {
    const value = localStorage.getItem(key)
    return isAvatar(key, value) ? value : ''
  } catch {
    return ''
  }
}

export function storeProfileAvatar(key, value) {
  if (!key || (value !== '' && !isAvatar(key, value))) return false
  try {
    if (value) localStorage.setItem(key, value)
    else localStorage.removeItem(key)
    return true
  } catch {
    return false
  }
}

export async function prepareProfileAvatar(file) {
  if (!imageTypes.includes(file.type)) throw new Error('请选择 JPG、PNG 或 WebP 图片。')
  if (file.size > 2 * 1024 * 1024) throw new Error('图片不能超过 2 MB，请换一张试试。')
  let bitmap
  try {
    bitmap = await createImageBitmap(file)
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 256
    const side = Math.min(bitmap.width, bitmap.height)
    canvas.getContext('2d').drawImage(bitmap, (bitmap.width - side) / 2, (bitmap.height - side) / 2,
      side, side, 0, 0, 256, 256)
    const avatar = canvas.toDataURL('image/webp', .86)
    if (!isAvatarImage(avatar)) throw new Error('invalid image')
    return avatar
  } catch {
    throw new Error('无法读取这张图片，请换一张试试。')
  } finally {
    bitmap?.close()
  }
}
