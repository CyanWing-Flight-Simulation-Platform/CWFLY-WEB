/** 用户列表 QQ 绑定状态展示与筛选配置（纯函数，便于单测） */

export const QQ_FILTER_OPTIONS = [
  { value: '', label: '全部' },
  { value: 'bound', label: '已绑定' },
  { value: 'unbound', label: '未绑定' },
  { value: 'pending', label: '待绑定（新用户）' },
  { value: 'legacy', label: '历史未验证' },
]

/**
 * 顶部状态徽标：已绑定 > 待绑定（新用户）> 历史未验证 > 未绑定。
 * 历史 User.qq 只是遗留信息，不视为已绑定。
 */
export function qqStatusMeta(user) {
  if (user?.qqBound) return { key: 'bound', label: '已绑定', tone: 'bound' }
  if (user?.qqBindRequired) return { key: 'pending', label: '待绑定（新用户）', tone: 'pending' }
  if (user?.legacyQqMasked) return { key: 'legacy', label: '历史未验证', tone: 'legacy' }
  return { key: 'unbound', label: '未绑定', tone: 'unbound' }
}

/** 绑定方式文案；管理员解绑后 qqBindMethod 为 null */
export function bindMethodLabel(method) {
  if (method === 'code') return '群内验证码'
  if (method === 'admin') return '管理员解绑'
  return '-'
}
