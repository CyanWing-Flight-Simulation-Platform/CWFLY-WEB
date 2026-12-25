// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick } from 'vue'

const mocks = vi.hoisted(() => ({
  info: vi.fn(),
  decide: vi.fn(),
  replace: vi.fn(),
}))

vi.mock('@/api', () => ({
  oauthConsentApi: { info: mocks.info, decide: mocks.decide },
}))
vi.mock('vue-router', () => ({
  useRoute: () => ({ query: { approval: 'approval-test-token' } }),
  useRouter: () => ({ replace: mocks.replace }),
}))

import OAuthConsent from '../OAuthConsent.vue'

let app = null
let host = null

async function flush() {
  await new Promise((resolve) => setTimeout(resolve, 0))
  await nextTick()
  await nextTick()
}

async function mountPage() {
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp({ render: () => h(OAuthConsent) })
  app.mount(host)
  await flush()
  return document.body
}

beforeEach(() => {
  mocks.info.mockReset()
  mocks.decide.mockReset()
  mocks.replace.mockReset()
})

afterEach(() => {
  app?.unmount()
  host?.remove()
  app = null
  host = null
  document.body.innerHTML = ''
  document.body.style.overflow = ''
})

describe('OAuthConsent 页面字段透传', () => {
  it('把后端 redirectUri / platformAccess=true 传给弹窗并强警告', async () => {
    mocks.info.mockResolvedValue({
      success: true,
      data: {
        appName: 'Merak',
        appOrigin: 'merak.example',
        userName: 'Test Pilot',
        cid: '1234',
        scopes: [{ label: '用户名' }],
        redirectUri: 'https://merak.example/oauth/callback?state=xyz',
        platformAccess: true,
      },
    })
    const body = await mountPage()
    expect(mocks.info).toHaveBeenCalledWith('approval-test-token')
    expect(body.textContent).toContain('https://merak.example/oauth/callback?state=xyz')
    expect(body.querySelector('.oc-alert--danger')?.textContent).toContain(
      '该应用将获得完整平台登录态（等同当前登录，可调用你的全部平台 API）',
    )
  })

  it('旧后端缺字段时降级为保守提示', async () => {
    mocks.info.mockResolvedValue({
      success: true,
      data: {
        appName: 'LegacyApp',
        appOrigin: 'legacy.example',
        userName: 'Test Pilot',
        cid: '1234',
        scopes: [{ label: '用户名' }],
      },
    })
    const body = await mountPage()
    expect(body.querySelector('.oc-alert--danger')?.textContent).toContain('无法确认该应用的平台访问范围')
    expect(body.textContent).toContain('未返回回调地址')
    expect(body.textContent).not.toContain('仅可读取上方列出的资料')
  })

  it('platformAccess=false 时展示仅资料读取提示', async () => {
    mocks.info.mockResolvedValue({
      success: true,
      data: {
        appName: 'Reader',
        appOrigin: 'reader.example',
        userName: 'Test Pilot',
        cid: '1234',
        scopes: [{ label: '用户名' }],
        redirectUri: 'https://reader.example/oauth/callback',
        platformAccess: false,
      },
    })
    const body = await mountPage()
    expect(body.textContent).toContain('https://reader.example/oauth/callback')
    expect(body.querySelector('.oc-warn')?.textContent).toContain('仅可读取上方列出的资料')
    expect(body.querySelector('.oc-alert--danger')).toBeNull()
  })
})
