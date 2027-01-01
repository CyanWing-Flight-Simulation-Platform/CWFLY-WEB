/**
 * 官网背景设置：固定 / 随北京时间变化 / 轮播
 *
 * - 图片全部使用 public 目录下的站内相对路径，不使用本机绝对路径。
 * - 用户偏好保存到 localStorage（与导航布局、主题的本地持久化方式一致）。
 * - 时间表的图片/时段定义在 utils/timeBg.js；这里提供面向个人中心的模式、
 *   预设列表和北京时间时段文案，两处使用同一套 bg-home 资源。
 * - 背景层上方始终叠加 BG_READABILITY_SCRIM，保证白底液态玻璃内容的可读性。
 */

export const BG_SETTINGS_KEY = 'cw_bg_settings_v1'
export const BG_CUSTOM_KEY = 'cw_bg_image'
export const BG_SETTINGS_EVENT = 'cw:background-settings'
export const CAROUSEL_INTERVAL_MS = 10000

export const BACKGROUND_MODES = Object.freeze([
  {
    id: 'fixed',
    label: '固定背景',
    hint: '从下方预设中固定显示一张背景。',
  },
  {
    id: 'time',
    label: '随北京时间变化',
    hint: '按北京时间（UTC+8）的清晨 / 白天 / 黄昏 / 夜晚自动切换。',
  },
  {
    id: 'carousel',
    label: '轮播',
    hint: '每 10 秒在多张背景间平滑交叉淡入淡出；页面隐藏时暂停。',
  },
])

export const BACKGROUND_PRESETS = Object.freeze([
  { id: 'bg-01', name: '云端航迹', src: '/images/backgrounds/bg-01.webp' },
  { id: 'bg-02', name: '金色机坪', src: '/images/backgrounds/bg-02.webp' },
  { id: 'bg-03', name: '雪岭飞越', src: '/images/backgrounds/bg-03.webp' },
  { id: 'bg-04', name: '云海之翼', src: '/images/backgrounds/bg-04.webp' },
  { id: 'bg-05', name: '晨光登机', src: '/images/backgrounds/bg-05.webp' },
  { id: 'bg-06', name: '晴空启航', src: '/images/backgrounds/bg-06.webp' },
  { id: 'bg-07', name: '暮色进近', src: '/images/backgrounds/bg-07.webp' },
  { id: 'bg-08', name: '晚霞跑道', src: '/images/backgrounds/bg-08.webp' },
])

/**
 * 北京时间四个展示时段（用于个人中心时段预览；实际分钟级渐变表见 timeBg.js）。
 * start/end 单位为“当天分钟”；夜晚跨午夜。
 */
export const TIME_BG_PERIODS = Object.freeze([
  { id: 'night', label: '夜晚', range: '20:00–05:00', start: 1200, end: 300, sample: '/bg-home/nt_4.webp' },
  { id: 'morning', label: '清晨', range: '05:00–08:00', start: 300, end: 480, sample: '/bg-home/mn_3.webp' },
  { id: 'day', label: '白天', range: '08:00–17:00', start: 480, end: 1020, sample: '/bg-home/aft_2.webp' },
  { id: 'dusk', label: '黄昏', range: '17:00–20:00', start: 1020, end: 1200, sample: '/bg-home/eve_3.webp' },
])

/**
 * 默认可读性遮罩：盖在所有背景图（含自定义背景）之上。
 * 白雾在整页保持高不透明度，顶部略透、下方更实，保证长页面文字对比度。
 */
export const BG_READABILITY_SCRIM = Object.freeze({
  light: 'linear-gradient(180deg, rgba(255,255,255,0.84) 0%, rgba(255,255,255,0.88) 42%, rgba(255,255,255,0.93) 100%)',
  dark: 'linear-gradient(180deg, rgba(13,17,23,0.80) 0%, rgba(13,17,23,0.86) 42%, rgba(13,17,23,0.92) 100%)',
})

/** 默认配置：8 张预设全部参与 10 秒轮播；遮罩由 App.vue 对所有模式默认叠加。 */
export const DEFAULT_BACKGROUND_SETTINGS = Object.freeze({
  mode: 'carousel',
  fixedId: 'bg-01',
  carouselIds: Object.freeze(BACKGROUND_PRESETS.map((p) => p.id)),
  intervalMs: CAROUSEL_INTERVAL_MS,
})

export function defaultBackgroundSettings() {
  return {
    mode: DEFAULT_BACKGROUND_SETTINGS.mode,
    fixedId: DEFAULT_BACKGROUND_SETTINGS.fixedId,
    carouselIds: [...DEFAULT_BACKGROUND_SETTINGS.carouselIds],
    intervalMs: DEFAULT_BACKGROUND_SETTINGS.intervalMs,
  }
}

function clampInterval(value) {
  const n = Number(value)
  if (!Number.isFinite(n)) return CAROUSEL_INTERVAL_MS
  return Math.min(60000, Math.max(3000, Math.round(n)))
}

/** 校验/归一化一份设置：未知模式回退默认；轮播至少 2 张；顺序统一按预设顺序。 */
export function normalizeBackgroundSettings(raw) {
  const base = defaultBackgroundSettings()
  if (!raw || typeof raw !== 'object') return base

  const mode = BACKGROUND_MODES.some((m) => m.id === raw.mode) ? raw.mode : base.mode
  const validIds = new Set(BACKGROUND_PRESETS.map((p) => p.id))

  const fixedId = raw.fixedId === 'custom' || validIds.has(raw.fixedId) ? raw.fixedId : base.fixedId
  let carouselIds = base.carouselIds
  if (Array.isArray(raw.carouselIds)) {
    const wanted = new Set(raw.carouselIds)
    const ordered = BACKGROUND_PRESETS.map((p) => p.id).filter((id) => wanted.has(id))
    if (ordered.length >= 2) carouselIds = ordered
  }

  return {
    mode,
    fixedId,
    carouselIds,
    intervalMs: clampInterval(raw.intervalMs),
  }
}

function getStore(storage) {
  if (storage !== undefined) return storage
  try {
    return typeof localStorage !== 'undefined' ? localStorage : null
  } catch {
    return null
  }
}

/**
 * 读取用户背景偏好。
 * - 没有设置记录时返回默认配置（轮播）。
 * - 兼容旧版只有 cw_bg_image、没有 cw_bg_settings_v1 的用户：
 *   他们此前的自定义背景继续生效，视为“固定背景 → 我的图片”。
 * - JSON 损坏/读取失败不抛错，回退默认。
 */
export function loadBackgroundSettings(storage) {
  const store = getStore(storage)
  const base = defaultBackgroundSettings()
  if (!store) return base
  try {
    const raw = store.getItem(BG_SETTINGS_KEY)
    const hasCustom = !!(store.getItem(BG_CUSTOM_KEY) || '').trim()
    if (raw) {
      try {
        const parsed = normalizeBackgroundSettings(JSON.parse(raw))
        // 自定义图片若已在其它页面/清理中删除，回退到默认预设，避免固定背景空白
        if (parsed.fixedId === 'custom' && !hasCustom) parsed.fixedId = base.fixedId
        return parsed
      } catch {
        /* 损坏记录按无记录继续尝试旧版兼容 */
      }
    }
    if (hasCustom) {
      return { ...base, mode: 'fixed', fixedId: 'custom' }
    }
  } catch {
    /* 隐私模式等存储不可用：返回默认 */
  }
  return base
}

/** 保存并返回归一化后的设置；存储不可用时仍返回归一化对象，界面不会崩。 */
export function saveBackgroundSettings(settings, storage) {
  const normalized = normalizeBackgroundSettings(settings)
  const store = getStore(storage)
  if (store) {
    try {
      store.setItem(BG_SETTINGS_KEY, JSON.stringify(normalized))
    } catch {
      /* 存储满 / 隐私模式：设置仅本次页面会话生效 */
    }
  }
  return normalized
}

/** 北京时间小时（0–23），不依赖运行机器的系统时区。 */
export function getBeijingHourForDate(date = new Date()) {
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: 'Asia/Shanghai',
      hour: '2-digit',
      hourCycle: 'h23',
    }).formatToParts(date)
    const hourPart = parts.find((p) => p.type === 'hour')
    if (hourPart) return Number(hourPart.value)
  } catch {
    /* Intl 不支持时区时退回 UTC+8 固定偏移 */
  }
  return (date.getUTCHours() + 8) % 24
}

/** 当前北京时间落在哪个展示时段：morning / day / dusk / night。 */
export function getTimePeriodId(date = new Date()) {
  const h = getBeijingHourForDate(date)
  const period = TIME_BG_PERIODS.find((p) => {
    if (p.start > p.end) return h >= Math.floor(p.start / 60) || h < Math.floor(p.end / 60)
    return h >= Math.floor(p.start / 60) && h < Math.floor(p.end / 60)
  })
  return period ? period.id : 'night'
}
