export const adminSections = [
  ['overview', '运营概览', 'home'],
  ['storybooks', '绘本管理', 'book'],
  ['original-review', '原创内容审核', 'edit'],
  ['users', '用户与档案', 'users'],
  ['consent', '授权管理', 'shield'],
  ['agent', '芽芽 Agent', 'robot'],
  ['knowledge', '知识库管理', 'layers'],
  ['system', '系统监控', 'bars'],
]

export const adminStatuses = {
  DRAFT: '草稿', PENDING_REVIEW: '待审核', PUBLISHED: '已上架', RETIRED: '已停用',
  WITHDRAWN: '已撤回', CHECK_FAILED: '检查未通过', APPROVED: '已审核',
  ACTIVE: '已授权', EXPIRED: '已过期', REVIEW_REQUIRED: '需要复核', NOT_GRANTED: '未授权',
  AVAILABLE: '检查通过', UNAVAILABLE: '不可用', NOT_CHECKED: '尚未检测',
  CONFIGURED: '尚无近期探测', NOT_CONFIGURED: '配置缺失',
  NOT_CONNECTED: '暂未接入', UNKNOWN: '无法确认', SUCCESS: '成功',
}

export const adminAges = { AGE_3_4: '3～4 岁', AGE_4_5: '4～5 岁', AGE_5_6: '5～6 岁' }
export const adminDate = value => value == null ? '—' : new Date(value).toLocaleString('zh-CN', { hour12: false })
