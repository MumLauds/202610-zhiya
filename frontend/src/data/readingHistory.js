export const historyStatusLabels = { CREATED: '未开始', IN_PROGRESS: '阅读中', FINISHED: '已完成', INTERRUPTED: '已中断' }
export const historyStatusIcons = { CREATED: 'clock', IN_PROGRESS: 'play', FINISHED: 'check', INTERRUPTED: 'pause' }

const timeFormat = new Intl.DateTimeFormat('sv-SE', {
  dateStyle: 'short', timeStyle: 'short', timeZone: 'Asia/Shanghai',
})

export function historyTime(value) {
  return value && Number.isFinite(Date.parse(value)) ? timeFormat.format(new Date(value)) : '—'
}

export function historyPage(data, expectedPage) {
  if (data?.page !== expectedPage || !Array.isArray(data.items) || typeof data.hasMore !== 'boolean' ||
      data.items.some(item => !Number.isSafeInteger(item?.storybookId) || !Number.isFinite(Date.parse(item.lastReadAt)))) {
    throw new Error('阅读历史数据不完整，请重新读取。')
  }
  return data
}
