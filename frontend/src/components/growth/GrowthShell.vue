<template>
  <div class="growth-shell">
    <div class="shell-ambient" aria-hidden="true"></div>

    <header class="shell-header">
      <div class="shell-header__inner">
        <router-link to="/" class="shell-brand" aria-label="返回 CWFLY 首页">
          <span class="shell-brand__mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round">
              <path d="M4 13.4 20 5l-4.2 14.6-3.4-6L4 13.4Z" />
            </svg>
          </span>
          <span class="shell-brand__text">
            <strong>CWFLY</strong>
            <span>青翼连飞</span>
          </span>
        </router-link>

        <nav class="shell-nav" aria-label="新手与公共信息">
          <router-link to="/start">首连指南</router-link>
          <router-link to="/academy">ATC 培养学院</router-link>
          <router-link to="/trust">信任中心</router-link>
        </nav>

        <div class="shell-account">
          <template v-if="loggedIn">
            <span class="shell-account__who">{{ who }}</span>
            <router-link to="/dashboard" class="shell-link-btn">进入控制台 <span aria-hidden="true">→</span></router-link>
          </template>
          <template v-else>
            <router-link :to="{ path: '/login', query: { redirect: route.fullPath } }" class="shell-link-btn">登录</router-link>
            <router-link :to="{ path: '/register', query: { redirect: route.fullPath } }" class="shell-link-btn shell-link-btn--primary">注册</router-link>
          </template>
        </div>
      </div>
    </header>

    <main class="shell-main">
      <slot />
    </main>

    <footer class="shell-footer">
      <div class="shell-footer__inner">
        <div class="shell-footer__brand">
          <span class="shell-brand__mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round">
              <path d="M4 13.4 20 5l-4.2 14.6-3.4-6L4 13.4Z" />
            </svg>
          </span>
          <div>
            <strong>CWFLY · 青翼模拟飞行连飞平台</strong>
            <p>清晰的规则，透明的成长，可靠的连飞体验。</p>
          </div>
        </div>
        <div class="shell-footer__links">
          <router-link to="/start">首连指南</router-link>
          <router-link to="/academy">ATC 培养学院</router-link>
          <router-link to="/trust">信任中心</router-link>
          <router-link to="/download">下载客户端</router-link>
          <router-link to="/about">关于我们</router-link>
        </div>
      </div>
      <p class="shell-footer__note">制度与资格信息以站内公示为准；本页不收集、不展示任何个人敏感信息。</p>
    </footer>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { isLoggedIn, readStoredUser } from '@/views/growth/_shared'

const route = useRoute()
const loggedIn = ref(false)
const who = ref('')

onMounted(() => {
  loggedIn.value = isLoggedIn()
  const user = readStoredUser()
  if (user) who.value = user.callsign || user.username || ''
})
</script>

<style scoped>
.growth-shell {
  --g-ink: #1d1d1f;
  --g-ink-2: #424245;
  --g-ink-3: #5f6368;
  --g-line: rgba(20, 28, 40, 0.08);
  --g-line-strong: rgba(20, 28, 40, 0.14);
  --g-blue: #0071e3;
  --g-blue-dark: #0062c4;
  --g-blue-soft: rgba(0, 113, 227, 0.07);
  --g-ok: #1c7a45;
  --g-ok-bg: rgba(28, 122, 69, 0.08);
  --g-warn: #925800;
  --g-warn-bg: rgba(255, 159, 10, 0.1);
  --g-danger: #b3261e;
  --g-danger-bg: rgba(255, 69, 58, 0.07);
  --g-glass: rgba(255, 255, 255, 0.78);
  --g-shadow: 0 16px 48px rgba(20, 36, 60, 0.06), 0 2px 8px rgba(20, 36, 60, 0.035);
  --g-shadow-soft: 0 6px 22px rgba(20, 36, 60, 0.045);
  position: relative;
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  color: var(--g-ink);
  background: #fff;
  font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', 'SF Pro Text', 'PingFang SC', 'Microsoft YaHei', sans-serif;
  -webkit-font-smoothing: antialiased;
}

.growth-shell ::selection {
  background: rgba(0, 113, 227, 0.16);
}

.shell-ambient {
  position: fixed;
  inset: 0;
  z-index: 0;
  pointer-events: none;
  background:
    radial-gradient(880px 460px at 88% -6%, rgba(0, 113, 227, 0.06), transparent 64%),
    radial-gradient(720px 420px at -8% 12%, rgba(120, 160, 210, 0.055), transparent 62%),
    radial-gradient(680px 380px at 62% 110%, rgba(0, 113, 227, 0.035), transparent 66%);
}

.shell-header {
  position: sticky;
  top: 0;
  z-index: 30;
  background: rgba(255, 255, 255, 0.78);
  -webkit-backdrop-filter: blur(22px) saturate(160%);
  backdrop-filter: blur(22px) saturate(160%);
  border-bottom: 1px solid var(--g-line);
}

.shell-header__inner {
  width: 100%;
  max-width: 1160px;
  margin: 0 auto;
  padding: 14px 28px;
  display: flex;
  align-items: center;
  gap: 28px;
  min-height: 68px;
}

.shell-brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  color: var(--g-ink);
  text-decoration: none;
  flex: none;
}
.shell-brand:hover { text-decoration: none; }

.shell-brand__mark {
  width: 32px;
  height: 32px;
  border-radius: 11px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  background: #0071e3;
  box-shadow: 0 4px 12px rgba(0, 113, 227, 0.22), inset 0 1px 0 rgba(255, 255, 255, 0.35);
  flex: none;
}
.shell-brand__text { display: flex; flex-direction: column; line-height: 1.15; }
.shell-brand__text strong { font-size: 16px; letter-spacing: 0.06em; font-weight: 700; }
.shell-brand__text span { font-size: 11px; color: var(--g-ink-3); letter-spacing: 0.18em; margin-top: 2px; }

.shell-nav {
  display: flex;
  align-items: center;
  gap: 4px;
  flex: 1;
  min-width: 0;
  overflow-x: auto;
  scrollbar-width: none;
}
.shell-nav::-webkit-scrollbar { display: none; }
.shell-nav a {
  position: relative;
  white-space: nowrap;
  padding: 9px 14px;
  border-radius: 999px;
  font-size: 14px;
  color: var(--g-ink-2);
  text-decoration: none;
  transition: color 0.2s ease, background-color 0.2s ease;
}
.shell-nav a:hover { color: var(--g-ink); background: rgba(20, 28, 40, 0.04); text-decoration: none; }
.shell-nav a.router-link-active { color: var(--g-blue); background: var(--g-blue-soft); font-weight: 600; }

.shell-account { display: flex; align-items: center; gap: 10px; flex: none; margin-left: auto; }
.shell-account__who { font-size: 13px; color: var(--g-ink-3); max-width: 120px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.shell-link-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  min-height: 38px;
  padding: 7px 16px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 500;
  color: var(--g-ink);
  border: 1px solid transparent;
  text-decoration: none;
  transition: background-color 0.2s ease, border-color 0.2s ease, color 0.2s ease;
}
.shell-link-btn:hover { text-decoration: none; background: rgba(20, 28, 40, 0.045); color: var(--g-ink); }
.shell-link-btn--primary { background: var(--g-blue); color: #fff; box-shadow: 0 6px 18px rgba(0, 113, 227, 0.2); }
.shell-link-btn--primary:hover { background: var(--g-blue-dark); color: #fff; }

.shell-main {
  position: relative;
  z-index: 1;
  flex: 1;
  width: 100%;
  max-width: 1160px;
  margin: 0 auto;
  padding: 0 28px 96px;
}

.shell-footer {
  position: relative;
  z-index: 1;
  border-top: 1px solid var(--g-line);
  background: rgba(250, 251, 253, 0.72);
  padding: 40px 28px 30px;
}
.shell-footer__inner {
  max-width: 1104px;
  margin: 0 auto;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 28px;
  flex-wrap: wrap;
}
.shell-footer__brand { display: flex; gap: 12px; align-items: flex-start; }
.shell-footer__brand strong { font-size: 14px; font-weight: 600; color: var(--g-ink); }
.shell-footer__brand p { font-size: 13px; color: var(--g-ink-3); margin-top: 4px; }
.shell-footer__links { display: flex; flex-wrap: wrap; gap: 8px 22px; padding-top: 2px; }
.shell-footer__links a { font-size: 13px; color: var(--g-ink-2); text-decoration: none; }
.shell-footer__links a:hover { color: var(--g-blue); }
.shell-footer__note { max-width: 1104px; margin: 22px auto 0; font-size: 12px; color: var(--g-ink-3); }

@media (max-width: 860px) {
  .shell-header__inner { gap: 14px; padding: 12px 18px; flex-wrap: wrap; }
  .shell-nav { order: 3; flex-basis: 100%; }
  .shell-account { margin-left: auto; }
  .shell-account__who { display: none; }
  .shell-main { padding: 0 18px 72px; }
  .shell-footer { padding: 32px 18px 26px; }
}
</style>
