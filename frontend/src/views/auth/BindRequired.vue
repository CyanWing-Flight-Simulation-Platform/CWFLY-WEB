<template>
  <div class="bind-page">
    <router-link to="/" class="bind-back">← 返回首页</router-link>
    <main class="bind-shell">
      <header class="bind-hero">
        <p class="bind-kicker">ACCOUNT VERIFICATION</p>
        <h1>绑定 QQ 后继续使用</h1>
        <p class="bind-subtitle">
          当前功能需要先完成 QQ 绑定。按下方两步在群内发送验证码，机器人验证成功后即可继续访问。
        </p>
        <div v-if="summary" class="bind-account">
          <span>CID {{ summary.cid || '—' }}</span>
          <i aria-hidden="true"></i>
          <span>{{ summary.username || '—' }}</span>
          <template v-if="maskedEmail">
            <i aria-hidden="true"></i>
            <span>{{ maskedEmail }}</span>
          </template>
        </div>
      </header>

      <div class="bind-panel">
        <BindCodeCard
          v-if="user.bindCode && user.bindCodeExpiresAt"
          :code="user.bindCode"
          :expires-at="user.bindCodeExpiresAt"
          @expired="codeExpired = true"
        />
        <div v-else class="bind-empty">
          <div class="bind-empty__icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
              <path d="M12 3 4 7v5c0 4.6 3.3 7.7 8 9 4.7-1.3 8-4.4 8-9V7l-8-4Z" />
              <path d="M9.5 12.2 11.3 14l3.4-3.6" />
            </svg>
          </div>
          <h2>{{ user.bindLoading ? '正在生成验证码…' : '需要获取绑定验证码' }}</h2>
          <p>验证码只显示一次，刷新页面后不会恢复。请点击下方“重新生成验证码”获取。</p>
        </div>

        <p v-if="user.bindError" class="bind-message bind-message--error" role="alert">{{ user.bindError }}</p>
        <p v-if="notice" class="bind-message bind-message--info" role="status">{{ notice }}</p>

        <div class="bind-actions">
          <button type="button" class="bind-btn bind-btn--primary" :disabled="!!user.bindLoading" @click="checkBound">
            {{ user.bindLoading ? '查询中…' : '我已绑定，刷新状态' }}
          </button>
          <button type="button" class="bind-btn" :disabled="!!user.bindLoading" @click="regenerate">
            {{ user.bindLoading ? '生成中…' : '重新生成验证码' }}
          </button>
        </div>

        <p class="bind-hint">
          验证码 10 分钟内有效，仅可使用一次。绑定成功后，此页面会自动返回你刚才访问的功能。
        </p>

        <div class="bind-footer">
          <button type="button" class="bind-link" @click="handleLogout">退出登录</button>
          <span>无法完成绑定？请联系管理员处理。</span>
        </div>
      </div>
    </main>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { authApi, profileApi } from '@/api'
import { useUserStore } from '@/store/user'
import { showToast } from '@/utils/banner'
import BindCodeCard from '@/components/qq/BindCodeCard.vue'

const route = useRoute()
const router = useRouter()
const user = useUserStore()
const profileData = ref(null)
const notice = ref('')
const codeExpired = ref(false)

function safeRedirectPath(raw) {
  if (typeof raw !== 'string') return '/dashboard'
  if (!raw.startsWith('/') || raw.startsWith('//')) return '/dashboard'
  // 避免回跳到登录/注册/绑定页本身形成循环
  if (/^\/(login|register|bind)(\/|$)/.test(raw)) return '/dashboard'
  return raw
}

const targetPath = computed(() => safeRedirectPath(route.query.redirect))
const summary = computed(() => {
  const p = profileData.value || user.profile || {}
  return {
    cid: p.cid || user.cid || '',
    username: p.username || user.username || '',
    email: p.email || ''
  }
})
const maskedEmail = computed(() => {
  const email = String(summary.value.email || '').trim()
  if (!email) return ''
  const at = email.indexOf('@')
  if (at <= 0) return email
  const name = email.slice(0, at)
  const keep = name.length <= 2 ? name.slice(0, 1) : name.slice(0, 2)
  return `${keep}***${email.slice(at)}`
})

async function loadProfile() {
  try {
    const res = await profileApi.get()
    profileData.value = res.data
  } catch { /* 使用本地 profile 兜底 */ }
}

onMounted(async () => {
  if (!user.isLoggedIn) {
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/dashboard'
    router.replace({ path: '/login', query: { redirect } })
    return
  }
  await Promise.all([user.refreshBindStatus?.(), loadProfile()])
  if (user.profile?.qqBound) {
    router.replace(targetPath.value)
    return
  }
  // 新用户必须走注册成功页的强制进群绑定引导，不允许落到老用户的 /bind 文案
  if (user.profile?.qqBindRequired === true) {
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : ''
    router.replace({ path: '/register/success', query: redirect ? { redirect } : {} })
    return
  }
  // 门禁跳转过来时若内存中没有验证码（例如刷新/首次进入），自动生成一次；
  // 仍失败时保留 bindError 由页面展示，用户可手动重试。
  if (!user.bindCode) await user.issueBindCode?.()
})

async function regenerate() {
  notice.value = ''
  codeExpired.value = false
  const res = await user.issueBindCode?.()
  if (!res && user.bindError) showToast(user.bindError)
}

async function checkBound() {
  notice.value = ''
  const status = await user.refreshBindStatus?.()
  if (status?.bound || user.profile?.qqBound) {
    notice.value = '绑定成功，正在返回…'
    showToast('QQ 绑定成功')
    router.replace(targetPath.value)
    return
  }
  notice.value = '尚未检测到绑定。请确认已在 QQ 群内 @机器人 发送“绑定 验证码”，再刷新状态。'
  showToast('尚未检测到绑定')
}

async function handleLogout() {
  try { await authApi.logout() } catch { /* ignore */ }
  user.logout()
  router.replace('/login')
}
</script>

<style scoped>
.bind-page {
  position: relative;
  min-height: 100vh;
  padding: 84px 24px 56px;
  background: #fff;
  color: #1d1d1f;
}
.bind-back {
  position: absolute;
  top: 26px;
  left: 28px;
  color: #6b7280;
  font-size: 14px;
  text-decoration: none;
}
.bind-back:hover { color: #0071e3; }
.bind-shell { width: 100%; max-width: 720px; margin: 0 auto; }
.bind-hero { text-align: center; margin-bottom: 26px; }
.bind-kicker {
  margin: 0 0 10px;
  color: #0071e3;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: .12em;
}
.bind-hero h1 {
  margin: 0;
  color: #1d1d1f;
  font-size: clamp(25px, 4vw, 34px);
  font-weight: 700;
  letter-spacing: -.02em;
  line-height: 1.25;
}
.bind-subtitle {
  max-width: 560px;
  margin: 12px auto 0;
  color: #6b7280;
  font-size: 15px;
  line-height: 1.65;
}
.bind-account {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 10px;
  margin-top: 16px;
  padding: 7px 14px;
  border: 1px solid rgba(15, 23, 42, .08);
  border-radius: 999px;
  background: rgba(248, 249, 251, .9);
  color: #424245;
  font-size: 13px;
}
.bind-account i { width: 1px; height: 12px; background: rgba(15, 23, 42, .14); }
.bind-panel {
  padding: 22px;
  border: 1px solid rgba(15, 23, 42, .07);
  border-radius: 26px;
  background: rgba(255, 255, 255, .72);
  box-shadow: 0 20px 50px rgba(15, 23, 42, .07), inset 0 1px 0 rgba(255, 255, 255, .9);
  backdrop-filter: blur(22px) saturate(140%);
  -webkit-backdrop-filter: blur(22px) saturate(140%);
}
.bind-empty {
  padding: 30px 24px;
  border: 1px dashed rgba(15, 23, 42, .14);
  border-radius: 18px;
  background: rgba(248, 250, 252, .72);
  text-align: center;
}
.bind-empty__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 52px;
  height: 52px;
  margin-bottom: 12px;
  border-radius: 15px;
  background: rgba(0, 113, 227, .08);
  color: #0071e3;
}
.bind-empty h2 { margin: 0 0 8px; font-size: 18px; color: #1d1d1f; }
.bind-empty p { max-width: 480px; margin: 0 auto; color: #6b7280; font-size: 14px; line-height: 1.7; }
.bind-message { margin: 14px 2px 0; padding: 10px 13px; border-radius: 11px; font-size: 13px; line-height: 1.6; }
.bind-message--error { color: #b42318; background: rgba(180, 35, 24, .06); }
.bind-message--info { color: #0b5cad; background: rgba(0, 113, 227, .06); }
.bind-actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 18px; }
.bind-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 44px;
  padding: 0 18px;
  border: 1px solid rgba(15, 23, 42, .1);
  border-radius: 12px;
  background: rgba(255, 255, 255, .8);
  color: #1d1d1f;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  transition: background .16s ease, border-color .16s ease, transform .16s ease;
}
.bind-btn:hover:not(:disabled) { border-color: rgba(0, 113, 227, .32); background: rgba(0, 113, 227, .06); transform: translateY(-1px); }
.bind-btn:disabled { opacity: .55; cursor: not-allowed; }
.bind-btn--primary {
  flex: 1 1 240px;
  border-color: #0071e3;
  background: #0071e3;
  color: #fff;
  box-shadow: 0 8px 20px rgba(0, 113, 227, .18);
}
.bind-btn--primary:hover:not(:disabled) { border-color: #0062c4; background: #0062c4; }
.bind-hint { margin: 14px 2px 0; color: #6b7280; font-size: 12.5px; line-height: 1.65; }
.bind-footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid rgba(15, 23, 42, .07);
  color: #8e8e93;
  font-size: 12.5px;
}
.bind-link { padding: 0; border: 0; background: transparent; color: #0071e3; font-size: 13px; font-weight: 600; cursor: pointer; }
.bind-link:hover { text-decoration: underline; }
@media (max-width: 560px) {
  .bind-page { padding: 74px 14px 36px; }
  .bind-panel { padding: 14px; border-radius: 20px; }
  .bind-actions .bind-btn { flex: 1 1 100%; }
}
</style>
