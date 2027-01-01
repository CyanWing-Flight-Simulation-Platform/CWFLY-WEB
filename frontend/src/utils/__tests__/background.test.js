/**
 * background.js 单元测试（背景设置：默认值 / 归一化 / 持久化 / 兼容旧自定义背景 / 北京时间时段）
 */
import { describe, it, expect, beforeEach } from 'vitest'
import {
  BACKGROUND_PRESETS,
  BACKGROUND_MODES,
  TIME_BG_PERIODS,
  DEFAULT_BACKGROUND_SETTINGS,
  BG_SETTINGS_KEY,
  BG_CUSTOM_KEY,
  BG_READABILITY_SCRIM,
  CAROUSEL_INTERVAL_MS,
  defaultBackgroundSettings,
  normalizeBackgroundSettings,
  loadBackgroundSettings,
  saveBackgroundSettings,
  getBeijingHourForDate,
  getTimePeriodId,
} from '../background.js'

function memoryStorage(initial = {}) {
  const data = new Map(Object.entries(initial))
  return {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key),
    dump: () => Object.fromEntries(data.entries()),
  }
}

describe('默认背景配置', () => {
  it('默认轮播 8 张预设、10 秒切换，固定默认第一张', () => {
    expect(DEFAULT_BACKGROUND_SETTINGS).toMatchObject({
      mode: 'carousel',
      fixedId: 'bg-01',
      intervalMs: 10000,
    })
    expect(BACKGROUND_PRESETS).toHaveLength(8)
    expect(DEFAULT_BACKGROUND_SETTINGS.carouselIds).toEqual(BACKGROUND_PRESETS.map((p) => p.id))
    expect(CAROUSEL_INTERVAL_MS).toBe(10000)
    expect(BACKGROUND_MODES.map((m) => m.id)).toEqual(['fixed', 'time', 'carousel'])
  })

  it('默认配置包含可读性白雾/暗色渐变遮罩，且不透明', () => {
    expect(BG_READABILITY_SCRIM.light).toContain('linear-gradient')
    expect(BG_READABILITY_SCRIM.light).toContain('rgba(255,255,255,0.84)')
    expect(BG_READABILITY_SCRIM.dark).toContain('linear-gradient')
    expect(BG_READABILITY_SCRIM.dark).toContain('rgba(13,17,23,0.80)')
  })

  it('预设图片使用站内相对路径，不含本机绝对路径', () => {
    for (const p of BACKGROUND_PRESETS) {
      expect(p.src.startsWith('/images/backgrounds/')).toBe(true)
      expect(p.src).not.toMatch(/^[A-Za-z]:\\|^file:|localhost/i)
    }
    for (const p of TIME_BG_PERIODS) {
      expect(p.sample.startsWith('/bg-home/')).toBe(true)
    }
  })

  it('defaultBackgroundSettings 返回独立副本，修改不会污染默认值', () => {
    const a = defaultBackgroundSettings()
    a.carouselIds.push('bg-99')
    expect(defaultBackgroundSettings().carouselIds).not.toContain('bg-99')
  })
})

describe('normalizeBackgroundSettings', () => {
  it('未知模式/未知预设/非法间隔回退到安全值', () => {
    const s = normalizeBackgroundSettings({
      mode: 'unknown',
      fixedId: 'nope',
      carouselIds: ['nope'],
      intervalMs: 'bad',
    })
    expect(s.mode).toBe('carousel')
    expect(s.fixedId).toBe('bg-01')
    expect(s.carouselIds).toEqual(DEFAULT_BACKGROUND_SETTINGS.carouselIds)
    expect(s.intervalMs).toBe(10000)
  })

  it('轮播图片按预设顺序去重，少于 2 张时回退到默认 8 张', () => {
    const one = normalizeBackgroundSettings({ carouselIds: ['bg-03', 'bg-03'] })
    expect(one.carouselIds).toHaveLength(8)

    const three = normalizeBackgroundSettings({ carouselIds: ['bg-05', 'bg-02', 'bg-05', 'bg-01'] })
    expect(three.carouselIds).toEqual(['bg-01', 'bg-02', 'bg-05'])
  })

  it('允许 fixedId=custom；间隔限制在 3–60 秒', () => {
    expect(normalizeBackgroundSettings({ fixedId: 'custom' }).fixedId).toBe('custom')
    expect(normalizeBackgroundSettings({ intervalMs: 100 }).intervalMs).toBe(3000)
    expect(normalizeBackgroundSettings({ intervalMs: 999999 }).intervalMs).toBe(60000)
    expect(normalizeBackgroundSettings({ intervalMs: 12000 }).intervalMs).toBe(12000)
  })

  it('null/非对象回退默认', () => {
    expect(normalizeBackgroundSettings(null)).toEqual(defaultBackgroundSettings())
    expect(normalizeBackgroundSettings('x')).toEqual(defaultBackgroundSettings())
  })
})

describe('loadBackgroundSettings / saveBackgroundSettings', () => {
  let store
  beforeEach(() => {
    store = memoryStorage()
  })

  it('无记录返回默认配置', () => {
    expect(loadBackgroundSettings(store)).toEqual(defaultBackgroundSettings())
  })

  it('保存后可完整读回', () => {
    const saved = saveBackgroundSettings(
      { mode: 'fixed', fixedId: 'bg-06', carouselIds: ['bg-02', 'bg-04', 'bg-06'], intervalMs: 12000 },
      store
    )
    expect(saved.mode).toBe('fixed')
    expect(loadBackgroundSettings(store)).toEqual({
      mode: 'fixed',
      fixedId: 'bg-06',
      carouselIds: ['bg-02', 'bg-04', 'bg-06'],
      intervalMs: 12000,
    })
  })

  it('兼容旧版只有 cw_bg_image 的用户：变为固定 → 我的图片', () => {
    store.setItem(BG_CUSTOM_KEY, 'data:image/jpeg;base64,abc')
    expect(loadBackgroundSettings(store)).toMatchObject({ mode: 'fixed', fixedId: 'custom' })
  })

  it('已有新设置时以 cw_bg_settings_v1 为准', () => {
    store.setItem(BG_CUSTOM_KEY, 'data:image/jpeg;base64,abc')
    store.setItem(BG_SETTINGS_KEY, JSON.stringify({ mode: 'time' }))
    expect(loadBackgroundSettings(store).mode).toBe('time')
  })

  it('fixedId=custom 但自定义图片已被删除时回退到默认预设', () => {
    store.setItem(BG_SETTINGS_KEY, JSON.stringify({ mode: 'fixed', fixedId: 'custom' }))
    expect(loadBackgroundSettings(store)).toMatchObject({ mode: 'fixed', fixedId: 'bg-01' })
  })

  it('损坏 JSON 不抛错，回退默认', () => {
    store.setItem(BG_SETTINGS_KEY, '{bad json')
    expect(loadBackgroundSettings(store)).toEqual(defaultBackgroundSettings())
  })

  it('存储不可用不抛错', () => {
    const broken = { getItem() { throw new Error('denied') }, setItem() { throw new Error('denied') } }
    expect(loadBackgroundSettings(broken)).toEqual(defaultBackgroundSettings())
    expect(saveBackgroundSettings({ mode: 'fixed' }, broken).mode).toBe('fixed')
  })
})

describe('北京时间时段', () => {
  it('按 Asia/Shanghai 换算小时（UTC+8）', () => {
    expect(getBeijingHourForDate(new Date('2027-01-01T01:00:00Z'))).toBe(9)
    expect(getBeijingHourForDate(new Date('2027-01-01T16:30:00Z'))).toBe(0)
  })

  it.each([
    ['00:00', 'night'],
    ['04:59', 'night'],
    ['05:00', 'morning'],
    ['07:59', 'morning'],
    ['08:00', 'day'],
    ['16:59', 'day'],
    ['17:00', 'dusk'],
    ['19:59', 'dusk'],
    ['20:00', 'night'],
    ['23:59', 'night'],
  ])('%s（北京时间）→ %s', (time, expected) => {
    const [h, m] = time.split(':').map(Number)
    const date = new Date(Date.UTC(2027, 0, 1, h - 8, m))
    expect(getTimePeriodId(date)).toBe(expected)
  })
})
