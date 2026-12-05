export const emptyProfile = { childProfileId: null, nickname: '', ageBand: 'AGE_4_5', interests: '', preferredMinutes: 15 }

export function profilePayload(form) {
  return {
    nickname: form.nickname || null,
    ageBand: form.ageBand,
    interests: form.interests.split(/[、,，]/).map(item => item.trim()).filter(Boolean),
    preferredMinutes: Number(form.preferredMinutes),
  }
}
