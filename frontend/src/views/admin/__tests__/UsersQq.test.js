// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick } from 'vue'

const mocks = vi.hoisted(() => ({ users: vi.fn(), unbindQq: vi.fn(), showToast: vi.fn() }))
const store = { rating: 12, cid: '999' }

vi.mock('@/api', () => ({ adminApi: mocks }))
vi.mock('@/store/user', () => ({ useUserStore: () => store }))
vi.mock('@/utils/confirm', () => ({ confirmDialog: vi.fn().mockResolvedValue(true) }))

import Users from '../Users.vue'

let app = null
let host = null

async function flush() {
  await new Promise((resolve) => setTimeout(resolve, 10))
  await nextTick()
  await nextTick()
}

const AppModalStub = {
  props: ['open', 'title'],
  setup(props, { slots }) {
    return () => props.open
      ? h('div', { class: 'modal-stub' }, [slots.default?.(), h('div', { class: 'modal-foot-stub' }, slots.footer?.())])
      : null
  },
}

function mountUsers() {
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp({ render: () => h(Users) })
  app.component('AppModal', AppModalStub)
  app.component('EmptyState', { render: () => null })
  app.component('Skeleton', { render: () => null })
  app.component('UserTag', { render: () => h('span', 'tag') })
  app.component('SelectMenu', { render: () => null })
  app.component('CheckBox', { render: () => null })
  app.directive('sort', {})
  app.mount(host)
  return host
}

const sampleUsers = [
  {
    id: 1, cid: 4310, username: 'bound_user', rating: 0, permissions: '', fsdLevel: 0,
    createdAt: '2027-01-03 09:00:00', qqBindRequired: true, qqBound: true,
    qqMasked: '503***17', qqBoundAt: '2027-01-03T09:05:00+08:00', qqBoundGroupId: '868785291',
    qqBindMethod: 'code', legacyQqMasked: null,
  },
  {
    id: 2, cid: 4311, username: 'pending_user', rating: 0, permissions: '', fsdLevel: 0,
    createdAt: '2027-01-03 09:10:00', qqBindRequired: true, qqBound: false,
    qqMasked: null, legacyQqMasked: null,
  },
]

beforeEach(() => {
  mocks.users.mockReset()
  mocks.unbindQq.mockReset()
  mocks.users.mockResolvedValue({ data: sampleUsers })
  mocks.unbindQq.mockResolvedValue({ success: true, data: { unbound: true, user_id: 1 } })
})

afterEach(() => {
  app?.unmount()
  host?.remove()
  app = null
  host = null
  document.body.innerHTML = ''
})

describe('用户管理页 QQ 绑定', () => {
  it('展示四种状态对应的列与筛选，切换筛选会携带 qqStatus 重新请求', async () => {
    mountUsers()
    await flush()

    const rows = host.querySelectorAll('tbody tr')
    expect(rows).toHaveLength(2)
    expect(rows[0].querySelector('.qq-badge')?.textContent).toBe('已绑定')
    expect(rows[0].querySelector('.qq-masked')?.textContent).toBe('503***17')
    expect(rows[1].querySelector('.qq-badge')?.textContent).toBe('待绑定（新用户）')
    expect(mocks.users).toHaveBeenCalledWith({})

    const select = host.querySelector('#users-qq-filter')
    select.value = 'pending'
    select.dispatchEvent(new Event('change'))
    await flush()
    expect(mocks.users).toHaveBeenLastCalledWith({ qqStatus: 'pending' })
  })

  it('解绑需要 2–200 字原因，成功后关闭弹窗并按当前筛选刷新列表', async () => {
    mountUsers()
    await flush()

    const select = host.querySelector('#users-qq-filter')
    select.value = 'pending'
    select.dispatchEvent(new Event('change'))
    await flush()

    host.querySelector('.users-action--edit').click()
    await flush()
    const unbindEntry = document.querySelector('.users-unbind-btn')
    expect(unbindEntry).toBeTruthy()
    unbindEntry.click()
    await flush()

    const textarea = document.getElementById('qq-unbind-reason')
    const confirmBtn = Array.from(document.querySelectorAll('.cw-modal-foot button')).find((b) => b.textContent.trim() === '确认解绑')
    expect(textarea).toBeTruthy()
    expect(confirmBtn).toBeTruthy()

    textarea.value = 'x'
    textarea.dispatchEvent(new Event('input'))
    confirmBtn.click()
    await flush()
    expect(mocks.unbindQq).not.toHaveBeenCalled()
    expect(document.querySelector('.unbind-error')?.textContent).toContain('2–200')

    textarea.value = '用户申诉换绑'
    textarea.dispatchEvent(new Event('input'))
    confirmBtn.click()
    await flush()
    expect(mocks.unbindQq).toHaveBeenCalledWith(1, { reason: '用户申诉换绑' })
    expect(mocks.users).toHaveBeenLastCalledWith({ qqStatus: 'pending' })
    await new Promise((resolve) => setTimeout(resolve, 350))
    await nextTick()
    expect(document.getElementById('qq-unbind-reason')).toBeNull()
  })
})
