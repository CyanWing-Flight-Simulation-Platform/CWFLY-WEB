import { describe, expect, it } from 'vitest'
import { QQ_FILTER_OPTIONS, bindMethodLabel, qqStatusMeta } from '../qqStatus'

describe('用户管理 QQ 绑定状态', () => {
  it('四种状态的优先级与文案正确', () => {
    expect(qqStatusMeta({ qqBound: true, qqMasked: '503***17' })).toMatchObject({ key: 'bound', label: '已绑定', tone: 'bound' })
    expect(qqStatusMeta({ qqBound: false, qqBindRequired: true })).toMatchObject({ key: 'pending', label: '待绑定（新用户）', tone: 'pending' })
    expect(qqStatusMeta({ qqBound: false, legacyQqMasked: '123***78' })).toMatchObject({ key: 'legacy', label: '历史未验证', tone: 'legacy' })
    expect(qqStatusMeta({ qqBound: false })).toMatchObject({ key: 'unbound', label: '未绑定', tone: 'unbound' })
  })

  it('已绑定优先于待绑定与历史值；历史值不视为已绑定', () => {
    expect(qqStatusMeta({ qqBound: true, qqBindRequired: true, legacyQqMasked: '123***78' }).key).toBe('bound')
    expect(qqStatusMeta({ qqBound: false, qqBindRequired: true, legacyQqMasked: '123***78' }).key).toBe('pending')
    expect(qqStatusMeta({ qqBound: false, legacyQqMasked: '123***78' }).key).toBe('legacy')
  })

  it('筛选值与页面文案覆盖计划中的五档', () => {
    expect(QQ_FILTER_OPTIONS.map((o) => o.value)).toEqual(['', 'bound', 'unbound', 'pending', 'legacy'])
    expect(QQ_FILTER_OPTIONS.map((o) => o.label)).toEqual(['全部', '已绑定', '未绑定', '待绑定（新用户）', '历史未验证'])
  })

  it('绑定方式文案', () => {
    expect(bindMethodLabel('code')).toBe('群内验证码')
    expect(bindMethodLabel('admin')).toBe('管理员解绑')
    expect(bindMethodLabel(null)).toBe('-')
  })
})
