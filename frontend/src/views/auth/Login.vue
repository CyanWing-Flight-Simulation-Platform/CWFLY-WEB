<template>
  <div class="auth-page">
    <router-link to="/" class="auth-back">← 返回首页</router-link>
    <div class="auth-card card p-lg">
      <div class="text-center mb-lg">
        <router-link to="/" class="auth-logo">CWFLY</router-link>
        <p class="text-muted mt-sm">登录您的账号</p>
      </div>

      <form @submit.prevent="handleLogin" novalidate>
        <FormField
          label="CID" required for-id="login-cid"
          :error="fb.errors.cid" :shake="fb.shaking.cid"
          @animationend="fb.shaking.cid = false"
        >
          <input
            id="login-cid" v-model="form.cid" class="input"
            inputmode="numeric" maxlength="4" placeholder="4 位数字 CID"
            autocomplete="username webauthn" aria-required="true"
            :aria-invalid="!!fb.errors.cid" @input="fb.input('cid')"
            aria-describedby="login-cid-hint"
          />
          <p id="login-cid-hint" class="field-hint">CID 是注册时分配的唯一 4 位编号</p>
        </FormField>

        <FormField
          label="密码" required for-id="login-pwd"
          :error="fb.errors.password" :shake="fb.shaking.password"
          @animationend="fb.shaking.password = false"
        >
          <div class="pwd-wrap">
            <input
              id="login-pwd" v-model="form.password" class="input"
              :type="showPwd ? 'text' : 'password'" placeholder="输入密码" autocomplete="current-password"
              aria-required="true" :aria-invalid="!!fb.errors.password" @input="fb.input('password')"
            />
            <button
              type="button" class="pwd-toggle"
              :aria-label="showPwd ? '隐藏密码' : '显示密码'"
              :title="showPwd ? '隐藏密码' : '显示密码'"
              @click="showPwd = !showPwd"
            >
              <svg v-if="showPwd" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M17.94 17.94A10.94 10.94 0 0 1 12 20C5 20 2 12 2 12a20.8 20.8 0 0 1 5.06-5.94M9.9 4.24A10.6 10.6 0 0 1 12 4c7 0 10 8 10 8a21.8 21.8 0 0 1-2.16 3.19M14.12 14.12a3 3 0 1 1-4.24-4.24M1 1l22 22" />
              </svg>
              <svg v-else width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M2 12s3-8 10-8 10 8 10 8-3 8-10 8S2 12 2 12Z" />
                <circle cx="12" cy="12" r="3" />
              </svg>
            </button>
          </div>
        </FormField>

        <div class="forgot-row">
          <router-link to="/forgot-password" class="forgot-link">忘记密码？</router-link>
        </div>

        <div v-if="err" class="alert alert-err">{{ err }}</div>

        <SubmitButton :status="status" label="登 录" @settle="status = 'idle'" />

        <button
          v-if="passkeySupported"
          type="button"
          class="btn btn-outline btn-block mt-sm"
          :disabled="passkeyLoading"
          @click="loginWithPasskey"
        >
          {{ passkeyLoading ? '正在唤起 Passkey…' : '使用 Passkey 登录' }}
        </button>
        <p v-else class="text-xs mt-sm text-muted" style="text-align:center;">
          当前浏览器不支持 Passkey，请改用 Chrome / Edge，或直接密码登录
        </p>
        <p v-if="passkeyErr" class="text-xs mt-sm" style="color:var(--c-danger);text-align:center;">{{ passkeyErr }}</p>

        <!-- 新设备/IP 登录二次验证：果冻弹出邮箱验证码框 -->
        <div v-if="showVerify" class="verify-wrap">
          <div class="verify-box">
            <p class="text-sm text-muted mb-sm">
              检测到新设备/IP 登录，为保障账号安全，请通过邮箱验证码确认身份
              <b>{{ maskedEmail }}</b>
            </p>
            <div class="flex gap-sm mb-sm">
              <input v-model="verifyCode" class="input" placeholder="输入6位邮箱验证码" maxlength="6" autocomplete="one-time-code" style="flex:1;" />
              <button type="button" class="btn btn-outline btn-sm" @click="sendLoginCode" :disabled="sendingCode || codeCooldown > 0">
                {{ codeCooldown > 0 ? codeCooldown + 's' : sendingCode ? '发送中...' : '发送验证码' }}
              </button>
            </div>
            <button type="button" class="btn btn-primary btn-block" @click="confirmLoginVerify" :disabled="verifying">
              {{ verifying ? '验证中...' : '验证并登录' }}
            </button>
            <p v-if="verifyErr" class="text-xs mt-sm" style="color:var(--c-danger);">{{ verifyErr }}</p>
          </div>
        </div>
      </form>

      <TwoFactorPrompt
        v-model:open="twoFactorOpen"
        title="二级验证"
        description="该账号已开启二级验证，请输入身份验证器 App 中的 6 位动态验证码。"
        :loading="twoFactorVerifying"
        :error="twoFactorErr"
        @submit="confirmTwoFactor"
        @close="resetTwoFactor"
      />

      <div class="text-center mt-md text-sm text-muted">
        还没有账号？ <router-link to="/register">立即注册</router-link>
      </div>
      <p class="text-xs mt-sm text-muted" style="line-height:1.7;text-align:center;">
        登录即表示你已阅读并同意
        <router-link to="/user-agreement">《用户协议》</router-link> 与
        <router-link to="/privacy-policy">《隐私政策》</router-link>
      </p>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useUserStore } from '@/store/user'
import { authApi, twoFactorApi } from '@/api'
import TwoFactorPrompt from '@/components/security/TwoFactorPrompt.vue'
import { getDeviceFp } from '@/utils/deviceFp'
import { waitForPowToken } from '@/utils/pow'
import { useFieldFeedback } from '@/utils/fieldFeedback'
import { applyPostLoginPath } from '@/utils/redirect'
import { getPasskey, isPasskeyUnsupportedBrowser } from '@/utils/passkey'

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()
const postLoginPath = () => applyPostLoginPath(router, route.query.redirect)
const form = ref({ cid: '', password: '' })
const showPwd = ref(false)
const err = ref('')
const status = ref('idle')
const fb = useFieldFeedback(['cid', 'password'])
let successTimer = null

// ===== 新设备/IP 登录二次验证（邮箱验证码）=====
const showVerify = ref(false)   // 验证码框是否显示（果冻弹出）
const verifyEmail = ref('')     // 账号完整邮箱（用于发送验证码）
const verifyCode = ref('')      // 用户输入的邮箱验证码
const loginChallenge = ref('')  // 后端签发的一次性登录挑战（绑定 CID/IP）
const sendingCode = ref(false)
const codeCooldown = ref(0)
const verifying = ref(false)
const verifyErr = ref('')
let cooldownTimer = null

const passkeyLoading = ref(false)
const passkeySupported = ref(!isPasskeyUnsupportedBrowser())
const passkeyErr = ref('')

const twoFactorOpen = ref(false)
const twoFactorToken = ref('')
const twoFactorVerifying = ref(false)
const twoFactorErr = ref('')

/** 脱敏邮箱用于展示，如 ab***@x.com */
const maskedEmail = computed(() => {
  const e = verifyEmail.value
  if (!e || !e.includes('@')) return ''
  const [name, domain] = e.split('@')
  return (name.slice(0, 2) + '***@' + domain)
})

async function handleLogin() {
  if (status.value !== 'idle') return
  err.value = ''
  fb.clearAll()
  if (!/^\d{4}$/.test(String(form.value.cid || '').trim())) {
    fb.fail('cid', '请输入 4 位数字 CID')
    return
  }
  if (!form.value.password) {
    fb.fail('password', '请输入密码')
    return
  }
  status.value = 'loading'
  try {
    const res = await userStore.login(form.value.cid, form.value.password)
    // 新 IP 登录：后端要求邮箱验证码二次验证（不返回 token）
    if (res && res.needVerify) {
      status.value = 'idle'
      verifyEmail.value = res.email || ''
      loginChallenge.value = res.loginChallenge || ''
      showVerify.value = true
      verifyErr.value = ''
      sendLoginCode()
      return
    }
    if (res && res.require2FA) {
      status.value = 'idle'
      twoFactorToken.value = res.challengeToken || ''
      twoFactorErr.value = ''
      twoFactorOpen.value = true
      if (!twoFactorToken.value) twoFactorErr.value = '登录验证已失效，请重新登录'
      return
    }
    status.value = 'success'
    successTimer = setTimeout(() => postLoginPath(), 1300)
  } catch (e) {
    status.value = 'error'
    err.value = e.message || '登录失败，请检查 CID 和密码'
  }
}

/** 发送登录验证码到账号邮箱（purpose=login；H-1 加固后该用途同样强制人机验证，token 一次性） */
async function sendLoginCode() {
  verifyErr.value = ''
  if (!verifyEmail.value) { verifyErr.value = '无法获取账号邮箱'; return }
  sendingCode.value = true
  try {
    // PoW：静默等待令牌（拿不到也照常发，由后端判定）
    const powToken = await waitForPowToken(1200)
    const res = await fetch('/api/verify/send', {
      method: 'POST',
      cache: 'no-store',
      headers: {
        'Content-Type': 'application/json',
        'X-Device-Fp': getDeviceFp(),
        ...(powToken ? { 'X-PoW-Token': powToken } : {})
      },
      body: JSON.stringify({ email: verifyEmail.value, purpose: 'login' })
    })
    const data = await res.json()
    // token 已被服务端 siteverify 消耗：无论成功失败都重置，下次点击重新取新 token
    if (!data.success) {
      // 服务器冷却中(429)：用返回的剩余秒数恢复倒计时（与注册页一致）
      if (data.cooldown) startCooldown(data.cooldown)
      verifyErr.value = data.message || '发送失败'
      return
    }
    startCooldown(data.cooldown || 60)
  } catch (e) { verifyErr.value = e.message || '发送失败' }
  finally { sendingCode.value = false }
}

/** 验证码按钮倒计时 */
function startCooldown(secs) {
  if (cooldownTimer) clearInterval(cooldownTimer)
  codeCooldown.value = secs
  cooldownTimer = setInterval(() => {
    codeCooldown.value--
    if (codeCooldown.value <= 0) { clearInterval(cooldownTimer); cooldownTimer = null }
  }, 1000)
}

/** 提交邮箱验证码：通过后签发 JWT 并跳转 */
async function confirmLoginVerify() {
  verifyErr.value = ''
  if (!verifyCode.value) { verifyErr.value = '请输入邮箱验证码'; return }
  if (!loginChallenge.value) { verifyErr.value = '登录验证已失效，请重新登录'; return }
  verifying.value = true
  try {
    const res = await authApi.loginVerify({
      cid: form.value.cid,
      emailCode: verifyCode.value,
      loginChallenge: loginChallenge.value,
    })
    await userStore.applyLogin(res.data)
    postLoginPath()
  } catch (e) {
    verifyErr.value = e.message || '验证失败'
  } finally {
    verifying.value = false
  }
}

async function confirmTwoFactor(code) {
  twoFactorErr.value = ''
  if (!twoFactorToken.value) {
    twoFactorErr.value = '登录验证已失效，请重新登录'
    return
  }
  twoFactorVerifying.value = true
  try {
    const res = await twoFactorApi.loginVerify(twoFactorToken.value, code)
    await userStore.applyLogin(res.data)
    twoFactorOpen.value = false
    postLoginPath()
  } catch (e) {
    twoFactorErr.value = e?.response?.data?.message || e.message || '动态验证码错误'
  } finally {
    twoFactorVerifying.value = false
  }
}

function resetTwoFactor() {
  twoFactorToken.value = ''
  twoFactorErr.value = ''
}

/**
 * WebAuthn 错误翻译：浏览器/系统侧的原文对用户没有意义，这里按成因给出可操作提示。
 */
function describePasskeyError(e) {
  const serverMsg = e?.response?.data?.message
  if (serverMsg) return serverMsg
  const name = String(e?.name || '')
  const msg = String(e?.message || '')
  if (/credential manager/i.test(msg) || /talking to the credential/i.test(msg)) {
    return '系统凭据管理器不可用：请先在本机启用 Windows Hello（设置 → 账户 → 登录选项 → PIN/指纹），或改用手机扫码、密码登录'
  }
  if (name === 'NotAllowedError' || name === 'AbortError') {
    return 'Passkey 登录已取消或验证超时，可重试或用密码登录'
  }
  if (name === 'SecurityError') {
    return '当前页面来源与 Passkey 绑定时不一致（域名变了），请用密码登录后在个人中心重新绑定'
  }
  if (name === 'InvalidStateError') {
    return '该设备已存在同一账号的 Passkey，请直接登录'
  }
  if (name === 'NotSupportedError') {
    return '当前浏览器或系统不支持 Passkey，请改用密码登录'
  }
  return msg || 'Passkey 登录失败，请使用密码登录'
}

async function loginWithPasskey() {
  passkeyErr.value = ''
  const cid = String(form.value.cid || '').trim()
  // Passkey 注册为可发现凭据（residentKey=required），CID 可不填：
  // 不填时浏览器直接列出本站的 Passkey 供选择；填了则只匹配该账号已绑定的凭据。
  passkeyLoading.value = true
  try {
    const optionsRes = await authApi.passkeyLoginOptions(cid ? { cid } : {})
    const options = optionsRes.data?.options || {}
    const credential = await getPasskey(options)
    const verifyRes = await authApi.passkeyLoginVerify({
      ...(cid ? { cid } : {}),
      challenge: optionsRes.data?.challenge || options.challenge,
      credential,
    })
    await userStore.applyLogin(verifyRes.data)
    postLoginPath()
  } catch (e) {
    passkeyErr.value = describePasskeyError(e)
  } finally {
    passkeyLoading.value = false
  }
}

onUnmounted(() => {
  if (cooldownTimer) clearInterval(cooldownTimer)
  if (successTimer) clearTimeout(successTimer)
})
</script>

<style scoped>
.auth-page {
  position: relative;
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--c-bg);
  padding: 24px;
}
.auth-card {
  width: 100%;
  max-width: 400px;
}
.auth-back {
  position: absolute;
  top: 22px;
  left: 22px;
  color: var(--c-text-secondary);
  font-size: 14px;
}
.auth-back:hover { color: var(--c-primary); text-decoration: none; }
.auth-logo {
  font-size: 22px;
  font-weight: 800;
  color: var(--c-primary);
  text-decoration: none;
}
.auth-logo:hover { text-decoration: none; }
.field-hint { margin: 7px 0 0; color: var(--c-text-muted); font-size: 14px; line-height: 1.5; }
.pwd-wrap { position: relative; }
.pwd-wrap .input { padding-right: 46px; }
.pwd-toggle { position: absolute; top: 50%; right: 8px; display: inline-flex; align-items: center; justify-content: center; width: 36px; height: 36px; transform: translateY(-50%); border: 0; border-radius: 8px; background: transparent; color: var(--c-text-muted); cursor: pointer; }
.pwd-toggle:hover { color: var(--c-primary); background: var(--c-primary-light); }
.forgot-row { display: flex; justify-content: flex-end; margin: -6px 0 14px; }
.forgot-link { font-size: 14px; color: var(--c-primary); }
.forgot-link:hover { text-decoration: underline; }

.error-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 16px;
  margin-bottom: 16px;
  border-radius: 8px;
  border-left: 4px solid var(--c-danger, #ff453a);
  background: rgba(255, 69, 58, 0.08);
  font-size: 14px;
  color: var(--c-text);
  line-height: 1.5;
}
.error-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: var(--c-danger, #ff453a);
  color: #fff;
  font-size: 14px;
  font-weight: bold;
  flex-shrink: 0;
}

/* ===== 新设备/IP 二次验证框：果冻弹出 ===== */
.verify-wrap {
  margin-top: 16px;
  animation: loginJellyIn .5s cubic-bezier(.34, 1.56, .64, 1) both;
}
.verify-box {
  padding: 16px;
  border: 1px solid var(--c-border-light, rgba(128,128,128,.2));
  border-radius: 10px;
  background: var(--c-bg-soft, rgba(128,128,128,.06));
}
@keyframes loginJellyIn {
  0%   { opacity: 0; transform: translateY(-16px) scaleY(.2); }
  55%  { opacity: 1; transform: translateY(3px) scaleY(1.06); }
  75%  { opacity: 1; transform: translateY(-1px) scaleY(.97); }
  100% { opacity: 1; transform: translateY(0) scaleY(1); }
}
</style>


