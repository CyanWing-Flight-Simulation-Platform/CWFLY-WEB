// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick } from 'vue'

const mocks = vi.hoisted(() => ({ oauthClients: vi.fn(), showToast: vi.fn() }))

vi.mock('@/api', () => ({ adminApi: { oauthClients: mocks.oauthClients } }))
vi.mock('@/utils/banner', () => ({ showToast: mocks.showToast }))

import OAuthClients from '../OAuthClients.vue'

let app = null
let host = null

async function flush() {
  await new Promise((resolve) => setTimeout(resolve, 0))
  await nextTick()
  await nextTick()
}

function rowFor(clientId) {
  return Array.from(document.querySelectorAll('.oc-row'))
    .filter((row) => !row.classList.contains('oc-row--head'))
    .find((row) => row.textContent.includes(clientId))
}

beforeEach(() => {
  mocks.oauthClients.mockReset()
  mocks.showToast.mockReset()
})

afterEach(() => {
  app?.unmount()
  host?.remove()
  app = null
  host = null
  document.body.innerHTML = ''
})

describe('管理端 OAuth 客户端列表', () => {
  it('builtin/env 均显示内置标签且只读，普通 DB 客户端保留操作', async () => {
    mocks.oauthClients.mockResolvedValue({
      success: true,
      data: {
        items: [
          { clientId: 'builtin-db', name: '内置数据库客户端', source: 'builtin', editable: false, enabled: true, redirectUris: ['https://builtin.example/cb'], scopes: ['profile'] },
          { clientId: 'builtin-missing-flag', name: '内置缺 editable', source: 'builtin', editable: undefined, enabled: true, redirectUris: ['https://builtin2.example/cb'], scopes: ['profile'] },
          { clientId: 'env-client', name: '环境变量客户端', source: 'env', editable: false, enabled: true, redirectUris: ['https://env.example/cb'], scopes: ['openid'] },
          { clientId: 'db-client', name: 'Merak', source: 'db', editable: true, enabled: true, redirectUris: ['https://merak.example/cb'], scopes: ['openid', 'profile'] },
        ],
        scopeChoices: ['profile', 'openid'],
      },
    })
    host = document.createElement('div')
    document.body.appendChild(host)
    app = createApp({ render: () => h(OAuthClients) })
    app.mount(host)
    await flush()

    expect(mocks.oauthClients).toHaveBeenCalledTimes(1)

    const builtin = rowFor('builtin-db')
    expect(builtin).toBeTruthy()
    expect(builtin.querySelector('.oc-tag')?.textContent).toBe('内置')
    expect(builtin.querySelectorAll('button')).toHaveLength(0)
    expect(builtin.textContent).toContain('内置客户端，只读')
    expect(builtin.textContent).not.toContain('环境变量管理')

    const builtinMissingFlag = rowFor('builtin-missing-flag')
    expect(builtinMissingFlag.querySelector('.oc-tag')?.textContent).toBe('内置')
    expect(builtinMissingFlag.querySelectorAll('button')).toHaveLength(0)

    const env = rowFor('env-client')
    expect(env.querySelector('.oc-tag')?.textContent).toBe('内置')
    expect(env.querySelectorAll('button')).toHaveLength(0)
    expect(env.textContent).toContain('环境变量管理')

    const db = rowFor('db-client')
    expect(db.querySelector('.oc-tag')).toBeNull()
    const labels = Array.from(db.querySelectorAll('button')).map((btn) => btn.textContent.trim())
    expect(labels).toEqual(['编辑', '轮换密钥', '停用', '删除'])
  })
})
