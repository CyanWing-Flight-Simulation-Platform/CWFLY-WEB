// @vitest-environment jsdom
/**
 * 个人中心「外观 / 背景」交互测试
 * 使用真实 Profile.vue 挂载，mock API / 用户 store，验证三模式切换、预设网格、
 * 轮播至少两张、恢复默认、旧自定义背景兼容与 reduced-motion 提示。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick } from 'vue'

const mocks = vi.hoisted(() => ({
  profileGet: vi.fn(),
  passkeyCredentials: vi.fn(),
  oauthApps: vi.fn(),
}))

vi.mock('@/api', () => ({
  default: {},
  authApi: { passkeyCredentials: mocks.passkeyCredentials },
  profileApi: { get: mocks.profileGet },
  twoFactorApi: {},
  userOauthApi: { apps: mocks.oauthApps },
}))

vi.mock('@/store/user', () => ({
  useUserStore: () => ({ profile: { cid: 1 }, setProfile: vi.fn() }),
}))

import Profile from '../Profile.vue'
import {
  BG_SETTINGS_KEY,
  BG_CUSTOM_KEY,
  BG_SETTINGS_EVENT,
  BACKGROUND_PRESETS,
  DEFAULT_BACKGROUND_SETTINGS,
  getTimePeriodId,
} from '@/utils/background'

let app = null
let host = null
let originalMatchMedia

async function flush() {
  await new Promise((resolve) => setTimeout(resolve, 0))
  await nextTick()
  await nextTick()
}

function modeButton(label) {
  return Array.from(document.querySelectorAll('.bg-mode-btn')).find((b) => b.textContent.trim() === label)
}
function presetButton(name) {
  return document.querySelector(`.bg-settings button[aria-label="${name}"]`)
}
function activePresets() {
  return Array.from(document.querySelectorAll('.bg-preset.active'))
}

beforeEach(() => {
  localStorage.clear()
  mocks.profileGet.mockResolvedValue({ data: { cid: 1, username: 'Test', rating: 0, email: '', qq: '' } })
  mocks.passkeyCredentials.mockResolvedValue({ data: { credentials: [] } })
  mocks.oauthApps.mockResolvedValue({ data: [] })
  originalMatchMedia = window.matchMedia
  window.matchMedia = vi.fn().mockImplementation((query) => ({
    matches: false,
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
})

afterEach(() => {
  app?.unmount()
  host?.remove()
  app = null
  host = null
  document.body.innerHTML = ''
  window.matchMedia = originalMatchMedia
  localStorage.clear()
})

async function mountProfile() {
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp({ render: () => h(Profile) })
  app.mount(host)
  await flush()
}

describe('个人中心外观 / 背景设置', () => {
  it('默认展示三模式分段控件与 8 张预设网格，不使用原生 select', async () => {
    await mountProfile()

    const modes = Array.from(document.querySelectorAll('.bg-mode-btn')).map((b) => b.textContent.trim())
    expect(modes).toEqual(['固定背景', '随北京时间变化', '轮播'])
    expect(document.querySelectorAll('.bg-settings select')).toHaveLength(0)

    expect(modeButton('轮播').getAttribute('aria-pressed')).toBe('true')
    expect(document.querySelectorAll('.bg-settings .bg-preset')).toHaveLength(8)
    expect(activePresets()).toHaveLength(8)
    expect(document.querySelector('.bg-settings').textContent).toContain('每 10 秒')
  })

  it('固定背景：缩略图单一选中，并写入 localStorage / 广播事件', async () => {
    await mountProfile()
    const events = []
    const onSetting = (e) => events.push(e.detail)
    window.addEventListener(BG_SETTINGS_EVENT, onSetting)

    try {
      modeButton('固定背景').click()
      await nextTick()
      expect(activePresets()).toHaveLength(1)
      expect(activePresets()[0].getAttribute('aria-label')).toBe('云端航迹')
      expect(events.at(-1)).toMatchObject({ mode: 'fixed', fixedId: 'bg-01' })

      presetButton('晚霞跑道').click()
      await nextTick()
      expect(activePresets()).toHaveLength(1)
      expect(activePresets()[0].getAttribute('aria-label')).toBe('晚霞跑道')
      expect(presetButton('晚霞跑道').getAttribute('aria-pressed')).toBe('true')
      expect(presetButton('云端航迹').getAttribute('aria-pressed')).toBe('false')
      expect(JSON.parse(localStorage.getItem(BG_SETTINGS_KEY))).toMatchObject({
        mode: 'fixed',
        fixedId: 'bg-08',
        intervalMs: 10000,
      })
      expect(events.at(-1)).toMatchObject({ mode: 'fixed', fixedId: 'bg-08' })
    } finally {
      window.removeEventListener(BG_SETTINGS_EVENT, onSetting)
    }
  })

  it('轮播：可多选/取消，至少保留 2 张，全部取消到 2 张时给出提示', async () => {
    await mountProfile()
    expect(activePresets()).toHaveLength(8)

    // 取消第 1 张 → 7 张
    presetButton('云端航迹').click()
    await nextTick()
    expect(activePresets()).toHaveLength(7)
    expect(JSON.parse(localStorage.getItem(BG_SETTINGS_KEY)).carouselIds).not.toContain('bg-01')

    // 继续取消到 2 张
    for (const name of ['金色机坪', '雪岭飞越', '云海之翼', '晨光登机', '晴空启航']) {
      presetButton(name).click()
      await nextTick()
    }
    expect(activePresets()).toHaveLength(2)
    const remaining = activePresets().map((el) => el.getAttribute('aria-label'))
    presetButton(remaining[0]).click()
    await nextTick()
    expect(activePresets()).toHaveLength(2)
    expect(document.querySelector('.bg-settings').textContent).toContain('至少保留 2 张')
  })

  it('随北京时间变化：四个时段预览网格、当前时段高亮', async () => {
    await mountProfile()
    modeButton('随北京时间变化').click()
    await nextTick()

    const slots = Array.from(document.querySelectorAll('.bg-preset--time'))
    expect(slots).toHaveLength(4)
    expect(slots.map((el) => el.querySelector('.bg-preset__label').textContent)).toEqual(['夜晚', '清晨', '白天', '黄昏'])
    const active = document.querySelector('.bg-preset--time.active')
    expect(active).toBeTruthy()
    expect(active.querySelector('.bg-preset__label').textContent).toBe(
      { night: '夜晚', morning: '清晨', day: '白天', dusk: '黄昏' }[getTimePeriodId()]
    )
    expect(JSON.parse(localStorage.getItem(BG_SETTINGS_KEY)).mode).toBe('time')
  })

  it('恢复默认：回到默认轮播 8 张，并清除本地设置', async () => {
    await mountProfile()
    modeButton('固定背景').click()
    await nextTick()
    presetButton('晚霞跑道').click()
    await nextTick()

    const eventPromise = new Promise((resolve) => {
      window.addEventListener(BG_SETTINGS_EVENT, (e) => resolve(e.detail), { once: true })
    })
    document.querySelector('.bg-settings__reset').click()
    await flush()
    const detail = await eventPromise

    expect(detail).toEqual(DEFAULT_BACKGROUND_SETTINGS)
    expect(modeButton('轮播').getAttribute('aria-pressed')).toBe('true')
    expect(activePresets()).toHaveLength(BACKGROUND_PRESETS.length)
    expect(document.querySelector('.bg-settings').textContent).toContain('已恢复默认背景设置')
  })

  it('旧版 cw_bg_image 兼容：显示“我的图片”并以固定模式选中', async () => {
    localStorage.setItem(BG_CUSTOM_KEY, 'data:image/jpeg;base64,AAAA')
    await mountProfile()

    expect(modeButton('固定背景').getAttribute('aria-pressed')).toBe('true')
    const custom = presetButton('我的图片')
    expect(custom).toBeTruthy()
    expect(custom.getAttribute('aria-pressed')).toBe('true')
    expect(custom.querySelector('img').getAttribute('src')).toBe('data:image/jpeg;base64,AAAA')
    expect(activePresets()).toHaveLength(1)
  })

  it('prefers-reduced-motion 时，个人中心提示轮播会停用', async () => {
    window.matchMedia = vi.fn().mockImplementation((query) => ({
      matches: query === '(prefers-reduced-motion: reduce)',
      media: query,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }))
    await mountProfile()
    expect(document.querySelector('.bg-settings').textContent).toContain('轮播将停用')
  })
})
