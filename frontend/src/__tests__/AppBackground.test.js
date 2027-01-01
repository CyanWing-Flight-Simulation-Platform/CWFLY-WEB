// @vitest-environment jsdom
/**
 * App.vue 背景控制器测试：
 * 默认 10s 轮播、设置事件即时切换模式、document.hidden 暂停、
 * prefers-reduced-motion 禁用轮播、自定义背景层与遮罩。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick } from 'vue'

const mocks = vi.hoisted(() => ({
  socket: { on: vi.fn(), emit: vi.fn() },
  setOnlineCount: vi.fn(),
  setOnlineList: vi.fn(),
}))

vi.mock('@/utils/socket', () => ({ getSocket: () => mocks.socket }))
vi.mock('@/store/onlineUsers', () => ({
  useOnlineUsersStore: () => ({ setOnlineCount: mocks.setOnlineCount, setOnlineList: mocks.setOnlineList }),
}))
vi.mock('@/components/FloatingButton.vue', () => ({ default: { render: () => null } }))
vi.mock('@/components/UpdateBanner.vue', () => ({ default: { render: () => null } }))

import App from '../App.vue'
import {
  BG_SETTINGS_EVENT,
  BG_CUSTOM_KEY,
  BACKGROUND_PRESETS,
  DEFAULT_BACKGROUND_SETTINGS,
  defaultBackgroundSettings,
} from '@/utils/background'

let app = null
let host = null
let originalMatchMedia
let originalHidden
let mediaListeners = []
let mediaMatches = false

function setupMatchMedia(matches) {
  mediaMatches = matches
  mediaListeners = []
  window.matchMedia = vi.fn().mockImplementation((query) => ({
    matches: query === '(prefers-reduced-motion: reduce)' ? mediaMatches : false,
    media: query,
    addEventListener: (type, fn) => mediaListeners.push(fn),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
  }))
}

async function tick() {
  await nextTick()
  await Promise.resolve()
  await nextTick()
}

function activeRotIndex() {
  return Array.from(document.querySelectorAll('.rot-bg__img')).findIndex((el) => el.classList.contains('is-active'))
}

function opacity(selector) {
  const el = document.querySelector(selector)
  return el ? el.style.opacity : undefined
}

async function mountApp() {
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp({ render: () => h(App) })
  app.component('RouterView', { render: () => h('div', { class: 'route-stub' }) })
  app.component('ToastBanner', { render: () => null })
  app.component('ActionBanner', { render: () => null })
  app.component('PoWCaptcha', { render: () => null })
  app.mount(host)
  await tick()
}

beforeEach(() => {
  vi.useFakeTimers()
  localStorage.clear()
  mocks.socket.on.mockReset()
  mocks.socket.emit.mockReset()
  originalMatchMedia = window.matchMedia
  originalHidden = Object.getOwnPropertyDescriptor(document, 'hidden')
  setupMatchMedia(false)
})

afterEach(() => {
  app?.unmount()
  host?.remove()
  app = null
  host = null
  document.body.innerHTML = ''
  vi.useRealTimers()
  window.matchMedia = originalMatchMedia
  if (originalHidden) Object.defineProperty(document, 'hidden', originalHidden)
  else delete document.hidden
  localStorage.clear()
})

describe('App.vue 全局背景控制器', () => {
  it('默认渲染 8 张预设、带默认可读性遮罩，并每 10 秒轮播一次', async () => {
    await mountApp()
    expect(document.querySelectorAll('.rot-bg__img')).toHaveLength(BACKGROUND_PRESETS.length)
    expect(document.querySelector('.bg-readability')).toBeTruthy()
    expect(document.querySelector('.bg-readability').getAttribute('style')).toContain('--bg-scrim-light')
    expect(document.querySelector('.bg-readability').getAttribute('style')).toContain('--bg-scrim-dark')

    expect(opacity('.rot-bg')).toBe('1')
    expect(opacity('.bg-time')).toBe('0')
    expect(activeRotIndex()).toBe(0)

    vi.advanceTimersByTime(10000)
    await tick()
    expect(activeRotIndex()).toBe(1)

    vi.advanceTimersByTime(7 * 10000)
    await tick()
    expect(activeRotIndex()).toBe(0)
  })

  it('cw:background-settings 事件即时切换：固定 → 时间 → 自定义', async () => {
    await mountApp()
    const fire = (detail) => window.dispatchEvent(new CustomEvent(BG_SETTINGS_EVENT, { detail }))

    // 固定 bg-08
    fire({ ...defaultBackgroundSettings(), mode: 'fixed', fixedId: 'bg-08' })
    await tick()
    expect(activeRotIndex()).toBe(7)
    expect(opacity('.rot-bg')).toBe('1')
    vi.advanceTimersByTime(30000)
    await tick()
    expect(activeRotIndex()).toBe(7) // 固定不轮播

    // 切到随北京时间变化
    fire({ ...defaultBackgroundSettings(), mode: 'time' })
    await tick()
    expect(opacity('.bg-time')).toBe('1')
    expect(opacity('.rot-bg')).toBe('0')
    expect(document.querySelector('.bg-time-img').style.backgroundImage).toContain('/bg-home/')

    // 切到自定义图片（固定 → 我的图片）
    localStorage.setItem(BG_CUSTOM_KEY, 'data:image/jpeg;base64,AAAA')
    fire({ ...defaultBackgroundSettings(), mode: 'fixed', fixedId: 'custom' })
    await tick()
    expect(document.querySelector('.custom-bg-layer').classList.contains('is-visible')).toBe(true)
    expect(opacity('.rot-bg')).toBe('0')
    expect(document.querySelector('.custom-bg-layer').style.backgroundImage).toContain('data:image/jpeg;base64,AAAA')
  })

  it('document.hidden 时暂停轮播，恢复可见后继续', async () => {
    await mountApp()
    expect(activeRotIndex()).toBe(0)

    Object.defineProperty(document, 'hidden', { configurable: true, value: true })
    document.dispatchEvent(new Event('visibilitychange'))
    vi.advanceTimersByTime(30000)
    await tick()
    expect(activeRotIndex()).toBe(0) // 隐藏期间不推进

    Object.defineProperty(document, 'hidden', { configurable: true, value: false })
    document.dispatchEvent(new Event('visibilitychange'))
    vi.advanceTimersByTime(10000)
    await tick()
    expect(activeRotIndex()).toBe(1) // 恢复后继续下一张
  })

  it('prefers-reduced-motion 开启时禁用轮播，保持一张静态背景；时间模式仍可用', async () => {
    setupMatchMedia(true)
    await mountApp()
    expect(activeRotIndex()).toBe(0)
    vi.advanceTimersByTime(30000)
    await tick()
    expect(activeRotIndex()).toBe(0)

    window.dispatchEvent(
      new CustomEvent(BG_SETTINGS_EVENT, {
        detail: { ...DEFAULT_BACKGROUND_SETTINGS, mode: 'time' },
      })
    )
    await tick()
    expect(opacity('.bg-time')).toBe('1')
    expect(opacity('.rot-bg')).toBe('0')
  })
})
