// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, h, nextTick } from 'vue'
import OAuthConsentModal from '../OAuthConsentModal.vue'

const mounted = []

async function mountModal(props = {}) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  const app = createApp({
    render: () => h(OAuthConsentModal, {
      open: true,
      appName: 'Merak',
      appOrigin: 'merak.example',
      userName: 'Test Pilot',
      cid: '1234',
      scopes: [{ label: '用户名' }, { label: 'CID' }],
      ...props,
    }),
  })
  app.mount(host)
  mounted.push({ app, host })
  await nextTick()
  await nextTick()
  return document.body
}

afterEach(() => {
  while (mounted.length) {
    const { app, host } = mounted.pop()
    app.unmount()
    host.remove()
  }
  document.body.innerHTML = ''
  document.body.style.overflow = ''
})

describe('OAuthConsentModal 安全提示', () => {
  it('展示后端返回的真实回调地址与完整平台登录态强警告', async () => {
    const redirectUri = 'https://merak.example/oauth/callback?next=%2Fflights&state=abc'
    const body = await mountModal({ redirectUri, platformAccess: true })

    expect(body.textContent).toContain(redirectUri)
    const alert = body.querySelector('.oc-alert--danger')
    expect(alert).not.toBeNull()
    expect(alert.getAttribute('role')).toBe('alert')
    expect(alert.textContent).toContain('该应用将获得完整平台登录态（等同当前登录，可调用你的全部平台 API）')
    expect(body.textContent).not.toContain('仅可读取上方列出的资料')
  })

  it('platformAccess === false 时明确为仅资料读取范围', async () => {
    const body = await mountModal({
      redirectUri: 'https://merak.example/oauth/callback',
      platformAccess: false,
    })

    expect(body.querySelector('.oc-alert--danger')).toBeNull()
    const warn = body.querySelector('.oc-warn')
    expect(warn).not.toBeNull()
    expect(warn.textContent).toContain('仅可读取上方列出的资料')
    expect(warn.textContent).toContain('不会获得你的完整平台登录态')
    expect(body.textContent).not.toContain('该应用将获得完整平台登录态')
  })

  it('旧后端缺 platformAccess/redirectUri 时保守提示，不淡化权限', async () => {
    const body = await mountModal({ redirectUri: undefined, platformAccess: null })

    const alert = body.querySelector('.oc-alert--danger')
    expect(alert).not.toBeNull()
    expect(alert.textContent).toContain('无法确认该应用的平台访问范围')
    expect(alert.textContent).toContain('可能获得完整平台登录态')
    expect(alert.textContent).toContain('可调用你的全部平台 API')
    expect(body.textContent).toContain('未返回回调地址')
    expect(body.textContent).not.toContain('仅可读取上方列出的资料')
  })

  it('回调地址按纯文本渲染并安全换行，不注入 HTML', async () => {
    const redirectUri = 'https://merak.example/callback?x=<img src=x onerror="window.__xss=1">'
    const body = await mountModal({ redirectUri, platformAccess: false })

    const uri = body.querySelector('.oc-callback__uri')
    expect(uri).not.toBeNull()
    expect(uri.textContent).toBe(redirectUri)
    expect(uri.querySelector('img')).toBeNull()
    expect(window.__xss).toBeUndefined()
  })
})
