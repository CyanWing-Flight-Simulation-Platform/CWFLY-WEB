import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { authApi, bindApi } from '@/api'

export const useUserStore = defineStore('user', () => {
  // 登录凭证由服务端 HttpOnly Cookie 保存，前端不再持久化 JWT
  const token = ref('')
  const profile = ref(JSON.parse(localStorage.getItem('cw_user') || 'null'))
  const authMarker = ref(localStorage.getItem('cw_auth') === '1')

  // QQ 绑定状态：验证码明文只保存在 Pinia 内存，绝不写入 localStorage/URL
  const bindCode = ref('')
  const bindCodeExpiresAt = ref('')
  const bindStatus = ref({
    bound: false,
    qqMasked: null,
    boundAt: null,
    legacyQqMasked: null,
    qqBindRequired: false,
    codeActive: false,
    codeExpiresAt: null,
    enforce: false,
  })
  const bindLoading = ref(false)
  const bindError = ref('')

  const isLoggedIn = computed(() => authMarker.value || !!profile.value)
  // 管理员判定改为 rating >= 11（原 role==='admin' 字段已移除）
  const isAdmin = computed(() => (profile.value?.rating ?? 0) >= 11)

  /** 当前用户的 rating（平台权限等级），用于节点权限控制
   *  0=普通用户 8=协管 9=高级协管 11=管理员 12=超级管理员 */
  const rating = computed(() => profile.value?.rating ?? 0)

  /** 当前用户的 fsdLevel（FSD 协议等级），仅用于 FSD 连飞
   *  0=SUSPENDED 1=OBS 2=S1 3=S2 4=S3 5=C1 6=C2 7=C3 8=I1 9=I2 10=I3 11=SUP 12=ADM */
  const fsdLevel = computed(() => profile.value?.fsdLevel ?? 1)



  /** 当前用户的细分权限列表（逗号分隔） */
  const permissions = computed(() => (profile.value?.permissions || '').split(',').filter(Boolean))

  /** 检查当前用户是否满足最低 rating 要求 */
  function hasRating(minLevel = 0) {
    // 管理员(11)/超级管理员(12) 自动拥有所有权限
    if (rating.value >= 11) return true
    return rating.value >= minLevel
  }

  /** 检查当前用户是否有指定的细分权限 */
  function hasPermission(perm) {
    // 管理员(11)/超级管理员(12) 自动拥有所有权限
    if (rating.value >= 11) return true
    return permissions.value.includes(perm)
  }

  /** 检查当前用户是否有任意细分权限
   *  管理后台访问完全基于细分权限，不再依赖 rating */
  function hasAnyPermission() {
    return permissions.value.length > 0
  }

  const username = computed(() => profile.value?.username || '飞友')
  const cid = computed(() => profile.value?.cid || '---')

  function save() {
    // JWT 只存在 HttpOnly Cookie；localStorage 仅保存非敏感的资料与登录标记
    if (profile.value) {
      localStorage.setItem('cw_user', JSON.stringify(profile.value))
      localStorage.setItem('cw_auth', '1')
      authMarker.value = true
    } else {
      localStorage.removeItem('cw_user')
      localStorage.removeItem('cw_auth')
      authMarker.value = false
    }
  }

  async function login(cidVal, password) {
    const res = await authApi.login({ cid: cidVal, password })
    // 新设备/IP 登录：后端要求邮箱验证码二次验证（needVerify 在响应顶层，未返回 token）
    if (res && res.needVerify) {
      return {
        needVerify: true,
        email: res.data?.email || '',
        loginChallenge: res.data?.loginChallenge || '',
      }
    }
    if (res && res.require2FA) {
      return {
        require2FA: true,
        challengeToken: res.data?.challengeToken || '',
      }
    }
    profile.value = res.data.user
    save()
    localStorage.setItem('cw_last_active', String(Date.now()))
    await refreshBindStatus()
    return res.data
  }

  /** 应用登录成功数据（二次验证通过后调用；Cookie 已由服务端写入） */
  async function applyLogin(data) {
    profile.value = data.user
    save()
    localStorage.setItem('cw_last_active', String(Date.now()))
    await refreshBindStatus()
  }

  async function register(data) {
    const res = await authApi.register(data)
    profile.value = res.data.user
    save()
    localStorage.setItem('cw_last_active', String(Date.now()))
    await refreshBindStatus()
    return res.data
  }

  function _bindErrorMessage(e) {
    const retry = e?.response?.data?.retryAfterSeconds
    const base = e?.message || '操作失败'
    return retry ? `${base}（${retry} 秒后可重试）` : base
  }

  function _mergeBindStatus(status) {
    bindStatus.value = { ...bindStatus.value, ...(status || {}) }
    if (profile.value) {
      profile.value = {
        ...profile.value,
        qqBound: !!bindStatus.value.bound,
        qqMasked: bindStatus.value.qqMasked || null,
        qqBindRequired: !!bindStatus.value.qqBindRequired,
        qqBindEnforced: !!bindStatus.value.enforce
      }
      save()
    }
  }

  /** 查询绑定状态（失败不抛出，由页面展示 bindError） */
  async function refreshBindStatus() {
    try {
      const res = await bindApi.status()
      _mergeBindStatus(res || {})
      bindError.value = ''
      return bindStatus.value
    } catch (e) {
      bindError.value = _bindErrorMessage(e)
      return null
    }
  }

  /** 发码：成功后将明文暂存内存；失败写入 bindError */
  async function issueBindCode() {
    if (bindLoading.value) return null
    bindLoading.value = true
    bindError.value = ''
    try {
      const res = await bindApi.issueCode()
      bindCode.value = res?.code || ''
      bindCodeExpiresAt.value = res?.expiresAt || ''
      _mergeBindStatus({
        bound: false,
        qqMasked: null,
        boundAt: null,
        codeActive: true,
        codeExpiresAt: res?.expiresAt || null
      })
      return res
    } catch (e) {
      bindError.value = _bindErrorMessage(e)
      return null
    } finally {
      bindLoading.value = false
    }
  }

  function clearBindCode() {
    bindCode.value = ''
    bindCodeExpiresAt.value = ''
  }

  function logout() {
    token.value = ''
    profile.value = null
    bindCode.value = ''
    bindCodeExpiresAt.value = ''
    bindError.value = ''
    bindStatus.value = {
      bound: false, qqMasked: null, boundAt: null, legacyQqMasked: null, qqBindRequired: false,
      codeActive: false, codeExpiresAt: null, enforce: false
    }
    save()
    localStorage.removeItem('cw_last_active')
    localStorage.removeItem('cw_token')
  }

  function setProfile(p) {
    profile.value = p
    save()
  }

  return {
    token, profile, isLoggedIn, isAdmin, rating, fsdLevel, permissions,
    hasRating, hasPermission, hasAnyPermission, username, cid,
    bindCode, bindCodeExpiresAt, bindStatus, bindLoading, bindError,
    refreshBindStatus, issueBindCode, clearBindCode,
    login, applyLogin, register, logout, setProfile
  }
})
