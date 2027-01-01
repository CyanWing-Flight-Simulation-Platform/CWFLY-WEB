<template>
  <!-- 随北京时间变化背景层：两层叠加，按 timeBg.js 的分钟级进度淡入 -->
  <div class="bg-time" :style="{ opacity: showTimeBg ? 1 : 0 }" aria-hidden="true">
    <div class="bg-time-img" :style="{ backgroundImage: curBg ? `url('${curBg}')` : 'none' }"></div>
    <div class="bg-time-img" ref="bgLayer2" :style="{ backgroundImage: nextBg ? `url('${nextBg}')` : 'none' }"></div>
  </div>
  <!-- 固定 / 轮播预设背景：8 张图常驻，只切 opacity 做 1.5s 交叉淡入淡出 -->
  <div class="rot-bg" :style="{ opacity: showRotBg ? 1 : 0 }" aria-hidden="true">
    <div
      v-for="(preset, i) in BACKGROUND_PRESETS"
      :key="preset.id"
      class="rot-bg__img"
      :class="{ 'is-active': i === rotBgIndex }"
      :style="{ backgroundImage: `url('${preset.src}')` }"
    ></div>
  </div>
  <!-- 用户自定义背景（固定背景 → 我的图片） -->
  <div
    class="custom-bg-layer"
    :class="{ 'is-visible': showCustomBg }"
    :style="customBgStyle"
    aria-hidden="true"
  ></div>
  <!-- 默认可读性遮罩：盖在所有背景层之上，保证白底液态玻璃上的文字对比度 -->
  <div
    class="bg-readability"
    :style="{ '--bg-scrim-light': BG_READABILITY_SCRIM.light, '--bg-scrim-dark': BG_READABILITY_SCRIM.dark }"
    aria-hidden="true"
  ></div>
  <router-view />
  <!-- 全局回顶按钮（滚动 > 600px 显示，点击平滑回顶） -->
  <FloatingButton />
  <!-- 全局红色横幅（错误 / 登录过期提示） -->
  <ToastBanner />
  <!-- 站点更新提示（构建 version.json 轮询，提示用户刷新） -->
  <UpdateBanner />
  <!-- 全局动作横幅（密码输入等控件，右侧滑入无进度条） -->
  <ActionBanner />
  <!-- 隐身 PoW：不渲染任何 DOM，后台静默完成人机验证 -->
  <PoWCaptcha />
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { getSocket } from '@/utils/socket'
import { useOnlineUsersStore } from '@/store/onlineUsers'
import { getTimeBgState } from '@/utils/timeBg'
import { themeMode, scheduleApplyTheme } from '@/utils/theme'
import {
  BACKGROUND_PRESETS,
  BG_CUSTOM_KEY,
  BG_SETTINGS_KEY,
  BG_SETTINGS_EVENT,
  BG_READABILITY_SCRIM,
  CAROUSEL_INTERVAL_MS,
  DEFAULT_BACKGROUND_SETTINGS,
  loadBackgroundSettings,
  normalizeBackgroundSettings,
} from '@/utils/background'
import FloatingButton from '@/components/FloatingButton.vue'
import UpdateBanner from '@/components/UpdateBanner.vue'
// 动效层：主题圆形扩散 / reduced-motion 全站降级 / 回顶按钮过渡
import '@/styles/motion.css'

const onlineStore = useOnlineUsersStore()

// ======================= 背景设置 =======================
// 设置由个人中心写入 localStorage，并通过 cw:background-settings 事件即时通知这里。
// 本组件只读取/展示，不在路由切换时重建背景 DOM。
const settings = ref(loadBackgroundSettings())
const customBgUrl = ref(readCustomBg())
const reducedMotion = ref(false)
const rotBgIndex = ref(0)

const presetIndexById = new Map(BACKGROUND_PRESETS.map((p, i) => [p.id, i]))

function readCustomBg() {
  try {
    return (localStorage.getItem(BG_CUSTOM_KEY) || '').trim()
  } catch {
    return ''
  }
}

/** 固定模式选到 custom 但图片已被删时，回退到默认预设，避免背景空白。 */
const effectiveFixedId = computed(() => {
  const s = settings.value
  if (s.mode === 'fixed' && s.fixedId === 'custom' && !customBgUrl.value) {
    return DEFAULT_BACKGROUND_SETTINGS.fixedId
  }
  return s.fixedId
})
const showTimeBg = computed(() => settings.value.mode === 'time')
const showCustomBg = computed(() => settings.value.mode === 'fixed' && effectiveFixedId.value === 'custom')
const showRotBg = computed(() => !showCustomBg.value && settings.value.mode !== 'time')
const customBgStyle = computed(() => ({
  backgroundImage: customBgUrl.value ? `url(${JSON.stringify(customBgUrl.value)})` : 'none',
}))

const preloadedUrls = new Set()
function preloadImg(url) {
  if (!url) return Promise.resolve(false)
  return new Promise((resolve) => {
    const im = new Image()
    im.onload = () => resolve(true)
    im.onerror = () => resolve(false)
    im.src = url
  })
}
function preloadPresetImages(ids) {
  ids.forEach((id) => {
    const preset = BACKGROUND_PRESETS.find((p) => p.id === id)
    if (!preset || preloadedUrls.has(preset.src)) return
    preloadedUrls.add(preset.src)
    const img = new Image()
    img.decoding = 'async'
    img.src = preset.src
  })
}

function getCarouselDeck(s = settings.value) {
  const wanted = new Set(Array.isArray(s.carouselIds) ? s.carouselIds : [])
  const deck = BACKGROUND_PRESETS.map((p) => p.id).filter((id) => wanted.has(id))
  return deck.length >= 2 ? deck : BACKGROUND_PRESETS.map((p) => p.id)
}

let carouselTimer = null
let carouselStep = 0
let heartbeatTimer = null

function stopCarousel() {
  if (carouselTimer) {
    clearInterval(carouselTimer)
    carouselTimer = null
  }
}

function startCarousel() {
  stopCarousel()
  if (settings.value.mode !== 'carousel' || reducedMotion.value) return
  if (typeof document !== 'undefined' && document.hidden) return
  const deck = getCarouselDeck()
  if (deck.length < 2) return

  // 从当前已经显示的那张继续轮播（从隐藏/系统动效设置恢复时不会跳图）
  const activeId = BACKGROUND_PRESETS[rotBgIndex.value]?.id
  const pos = deck.indexOf(activeId)
  if (pos >= 0) {
    carouselStep = pos
  } else {
    carouselStep = 0
    rotBgIndex.value = presetIndexById.get(deck[0]) ?? 0
  }

  const interval = Number(settings.value.intervalMs) || CAROUSEL_INTERVAL_MS
  carouselTimer = setInterval(() => {
    if (settings.value.mode !== 'carousel' || reducedMotion.value) return
    if (typeof document !== 'undefined' && document.hidden) return
    const currentDeck = getCarouselDeck()
    if (currentDeck.length < 2) return
    carouselStep = (carouselStep + 1) % currentDeck.length
    rotBgIndex.value = presetIndexById.get(currentDeck[carouselStep]) ?? 0
  }, interval)
}

/** 设置变化后：停/启轮播计时器，固定模式直接把高亮切到选中的预设。 */
function syncBackgroundFromSettings({ resetCarousel = true } = {}) {
  if (settings.value.mode === 'fixed') {
    const idx = presetIndexById.get(effectiveFixedId.value)
    rotBgIndex.value = idx === undefined ? (presetIndexById.get(DEFAULT_BACKGROUND_SETTINGS.fixedId) ?? 0) : idx
    stopCarousel()
  } else if (settings.value.mode === 'carousel') {
    const deck = getCarouselDeck()
    preloadPresetImages(deck)
    if (resetCarousel) {
      rotBgIndex.value = presetIndexById.get(deck[0]) ?? 0
      carouselStep = 0
    }
    startCarousel()
  } else {
    stopCarousel()
  }
}

function applyBackgroundSettings(raw) {
  settings.value = normalizeBackgroundSettings(raw)
  customBgUrl.value = readCustomBg()
  syncBackgroundFromSettings({ resetCarousel: true })
}

function onBackgroundSettings(e) {
  const raw = e && e.detail ? e.detail : loadBackgroundSettings()
  applyBackgroundSettings(raw)
}

function onStorage(e) {
  if (e.key !== null && e.key !== BG_SETTINGS_KEY && e.key !== BG_CUSTOM_KEY) return
  settings.value = loadBackgroundSettings()
  customBgUrl.value = readCustomBg()
  syncBackgroundFromSettings({ resetCarousel: true })
}

function onVisibilityChange() {
  if (document.hidden) stopCarousel()
  else if (settings.value.mode === 'carousel') startCarousel()
}

let motionQuery = null
function onMotionChange(e) {
  reducedMotion.value = !!e.matches
  if (reducedMotion.value) stopCarousel()
  else if (settings.value.mode === 'carousel') startCarousel()
}

// ======================= 随北京时间变化 =======================
const curBg = ref('')
const nextBg = ref('')
const nextLoaded = ref(false)
const bgLayer2 = ref(null)
let fade = 0
let bgLoadToken = 0
let bgTimer = null

function applyFade() {
  if (!bgLayer2.value) return
  bgLayer2.value.style.opacity = nextLoaded.value ? String(fade) : '0'
}

/** 每 10 秒按 timeBg.js 的北京时间表刷新一次渐变进度；切换目标图前先预加载。 */
function updateTimeBg() {
  const s = getTimeBgState()
  curBg.value = s.curBg
  if (s.nextBg !== nextBg.value) {
    nextBg.value = s.nextBg
    nextLoaded.value = false
    const token = ++bgLoadToken
    if (s.nextBg) {
      preloadImg(s.nextBg).then(() => {
        if (token !== bgLoadToken) return
        nextLoaded.value = true
        applyFade()
      })
    } else {
      nextLoaded.value = true
    }
  }
  fade = s.fade
  applyFade()
  if (s.preload) preloadImg(s.preload)
}

// 主题只影响配色与可读性遮罩；背景由个人中心的三模式设置独立决定。
// TopBar 自己会走 View Transition；PortalNavbar 只改 themeMode，所以这里兜底调度配色应用。
watch(themeMode, () => {
  scheduleApplyTheme(120)
})

onMounted(() => {
  // 预加载全部预设（8 张）并启动默认轮播；时间背景仍按 10s 更新缓存。
  preloadPresetImages(BACKGROUND_PRESETS.map((p) => p.id))
  if (typeof window.matchMedia === 'function') {
    motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
    reducedMotion.value = !!motionQuery.matches
    if (motionQuery.addEventListener) motionQuery.addEventListener('change', onMotionChange)
    else if (motionQuery.addListener) motionQuery.addListener(onMotionChange)
  }
  window.addEventListener(BG_SETTINGS_EVENT, onBackgroundSettings)
  window.addEventListener('storage', onStorage)
  document.addEventListener('visibilitychange', onVisibilityChange)

  updateTimeBg()
  bgTimer = setInterval(updateTimeBg, 10000)
  syncBackgroundFromSettings({ resetCarousel: true })

  const socket = getSocket()
  socket.on('online:count', (n) => {
    onlineStore.setOnlineCount(n)
  })
  socket.on('online:list', (list) => {
    onlineStore.setOnlineList(list)
  })
  socket.on('connect', () => {
    socket.emit('user:online')
  })
  heartbeatTimer = setInterval(() => socket.emit('user:heartbeat'), 60000)
})

onUnmounted(() => {
  if (bgTimer) clearInterval(bgTimer)
  if (heartbeatTimer) clearInterval(heartbeatTimer)
  stopCarousel()
  window.removeEventListener(BG_SETTINGS_EVENT, onBackgroundSettings)
  window.removeEventListener('storage', onStorage)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  if (motionQuery) {
    if (motionQuery.removeEventListener) motionQuery.removeEventListener('change', onMotionChange)
    else if (motionQuery.removeListener) motionQuery.removeListener(onMotionChange)
  }
})
</script>

<style scoped>
/* 随北京时间变化背景层：置于内容之下、pointer-events 穿透 */
.bg-time {
  position: fixed;
  inset: 0;
  z-index: -1;
  pointer-events: none;
  overflow: hidden;
  transition: opacity 1.2s ease;
}
.bg-time-img {
  position: absolute;
  inset: 0;
  background-position: center;
  background-attachment: fixed;
  background-size: cover;
  background-repeat: no-repeat;
  transition: opacity 3s ease;
}

/* 固定 / 轮播预设背景：8 张图绝对定位叠加，只切 opacity（1.5s 交叉淡入），不重建 DOM。 */
.rot-bg {
  position: fixed;
  inset: 0;
  z-index: -1;
  overflow: hidden;
  pointer-events: none;
  background: #dbe4ee;
  transition: opacity 1.2s ease;
}
.rot-bg__img {
  position: absolute;
  inset: 0;
  background-position: center;
  background-repeat: no-repeat;
  background-size: cover;
  opacity: 0;
  transition: opacity 1.5s ease-in-out;
  will-change: opacity;
}
.rot-bg__img.is-active {
  opacity: 1;
}

/* 默认可读性遮罩：固定满屏、位于所有背景层（含自定义图片）之上、内容之下。
   颜色渐变由 background.js 的 BG_READABILITY_SCRIM 提供，默认浅色为 84%→93% 白雾。 */
.bg-readability {
  position: fixed;
  inset: 0;
  z-index: -1;
  pointer-events: none;
  background: var(--bg-scrim-light);
}
html[data-theme='dark'] .bg-readability {
  background: var(--bg-scrim-dark);
}

/* 用户自定义背景层（固定背景 → 我的图片）：置于预设背景之上、遮罩之下 */
.custom-bg-layer {
  position: fixed;
  inset: 0;
  z-index: -1;
  pointer-events: none;
  background-position: center;
  background-size: cover;
  background-repeat: no-repeat;
  opacity: 0;
  transition: opacity 1.25s ease;
}
.custom-bg-layer.is-visible {
  opacity: 1;
}

@media (prefers-reduced-motion: reduce) {
  .bg-time,
  .bg-time-img,
  .rot-bg,
  .rot-bg__img,
  .custom-bg-layer {
    transition: none;
  }
}
</style>
