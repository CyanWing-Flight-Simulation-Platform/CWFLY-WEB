<template>
  <Teleport to="body">
    <div
      v-if="visible"
      ref="barRef"
      class="cookie-consent-bar"
      role="dialog"
      aria-modal="true"
      aria-label="Cookie 与隐私设置"
      @keydown.esc="dismiss"
    >
      <div class="cookie-consent-bar__text">
        <span class="cookie-consent-bar__title">本网站使用必要的本地存储</span>
        <span class="cookie-consent-bar__desc">
          仅用于记住登录状态、主题与偏好，不使用广告 Cookie。
        </span>
        <router-link to="/cookie-policy" class="cookie-consent-bar__link" @click="dismiss">
          Cookie 政策
        </router-link>
        <span class="cookie-consent-bar__dot" aria-hidden="true">·</span>
        <router-link to="/privacy-policy" class="cookie-consent-bar__link" @click="dismiss">
          隐私政策
        </router-link>
      </div>
      <div class="cookie-consent-bar__actions">
        <button type="button" class="cookie-consent-bar__btn cookie-consent-bar__btn--ghost" @click="reject">
          仅必要
        </button>
        <button type="button" class="cookie-consent-bar__btn cookie-consent-bar__btn--primary" @click="accept">
          接受
        </button>
      </div>
    </div>
  </Teleport>
</template>

<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

const visible = ref(false)
const barRef = ref(null)
const COOKIE_KEY = 'cw_cookie_consent'

function onKeydown(event) {
  if (event.key === 'Escape' && visible.value) dismiss()
}

onMounted(() => {
  document.addEventListener('keydown', onKeydown)
  const saved = localStorage.getItem(COOKIE_KEY)
  if (!saved) {
    setTimeout(async () => {
      visible.value = true
      await nextTick()
      barRef.value?.querySelector('button')?.focus()
    }, 500)
  }
})

onBeforeUnmount(() => document.removeEventListener('keydown', onKeydown))

function close() {
  visible.value = false
}

function accept() {
  localStorage.setItem(COOKIE_KEY, 'accepted')
  close()
}

function reject() {
  localStorage.setItem(COOKIE_KEY, 'rejected')
  close()
}

function dismiss() {
  close()
}
</script>

<style scoped>
.cookie-consent-bar {
  position: fixed;
  right: 16px;
  bottom: 16px;
  left: 16px;
  z-index: 9999;
  display: flex;
  align-items: center;
  gap: 16px;
  width: auto;
  max-width: 980px;
  min-height: 56px;
  margin: 0 auto;
  padding: 8px 12px 8px 18px;
  border: 1px solid var(--panel-border, rgba(255, 255, 255, .18));
  border-radius: 14px;
  background: rgba(22, 27, 34, .94);
  color: #fff;
  box-shadow: 0 8px 32px rgba(0, 0, 0, .28);
  backdrop-filter: blur(18px) saturate(130%);
  -webkit-backdrop-filter: blur(18px) saturate(130%);
  animation: cookieSlideIn .24s ease both;
}

html[data-theme='light'] .cookie-consent-bar {
  background: rgba(255, 255, 255, .97);
  color: #1d1d1f;
  box-shadow: 0 8px 28px rgba(15, 23, 42, .16);
}

.cookie-consent-bar__text {
  display: flex;
  align-items: center;
  min-width: 0;
  flex: 1;
  gap: 6px;
  overflow: hidden;
  white-space: nowrap;
  font-size: 14px;
}

.cookie-consent-bar__title {
  flex-shrink: 0;
  font-weight: 650;
}

.cookie-consent-bar__desc {
  overflow: hidden;
  color: rgba(255, 255, 255, .72);
  text-overflow: ellipsis;
}

html[data-theme='light'] .cookie-consent-bar__desc {
  color: #4b5563;
}

.cookie-consent-bar__link {
  flex-shrink: 0;
  color: #79b8ff;
  font-size: 14px;
}

html[data-theme='light'] .cookie-consent-bar__link {
  color: #005bb5;
}

.cookie-consent-bar__dot {
  color: rgba(255, 255, 255, .38);
}

html[data-theme='light'] .cookie-consent-bar__dot {
  color: rgba(15, 23, 42, .35);
}

.cookie-consent-bar__actions {
  display: flex;
  flex-shrink: 0;
  gap: 8px;
}

.cookie-consent-bar__btn {
  min-height: 38px;
  padding: 0 16px;
  border-radius: 9px;
  border: 1px solid transparent;
  font: inherit;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}

.cookie-consent-bar__btn--ghost {
  color: #fff;
  border-color: rgba(255, 255, 255, .24);
  background: transparent;
}

html[data-theme='light'] .cookie-consent-bar__btn--ghost {
  color: #1d1d1f;
  border-color: rgba(15, 23, 42, .18);
}

.cookie-consent-bar__btn--primary {
  color: #fff;
  background: var(--c-primary);
}

.cookie-consent-bar__btn--primary:hover {
  background: var(--c-primary-dark);
}

.cookie-consent-bar__btn--ghost:hover {
  border-color: var(--c-primary);
  color: var(--c-primary);
}

@keyframes cookieSlideIn {
  from { opacity: 0; transform: translateY(10px); }
  to { opacity: 1; transform: translateY(0); }
}

@media (max-width: 720px) {
  .cookie-consent-bar {
    right: 10px;
    bottom: 10px;
    left: 10px;
    gap: 8px;
    min-height: 54px;
    padding: 7px 8px 7px 12px;
    border-radius: 12px;
  }

  .cookie-consent-bar__text {
    font-size: 13px;
  }

  .cookie-consent-bar__title,
  .cookie-consent-bar__link,
  .cookie-consent-bar__dot {
    display: none;
  }

  .cookie-consent-bar__desc {
    display: block;
    font-size: 13px;
  }

  .cookie-consent-bar__btn {
    min-height: 36px;
    padding: 0 10px;
    font-size: 13px;
  }
}
</style>
