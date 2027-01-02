import axios from 'axios'
import { getDeviceFp } from '@/utils/deviceFp'
import { applyPowHeader, getPowToken, waitForPowToken } from '@/utils/pow'

// 需 PoW 的敏感接口（相对 baseURL /api）：验证码、注册、找回/重置密码
const POW_ENFORCED = ['/verify/send', '/auth/login', '/auth/login-verify', '/auth/2fa/login-verify', '/auth/register', '/auth/forgot-password', '/auth/reset-password']
import { isWithinActiveWindow } from '@/utils/jwt'
import { showBanner, navigateToLoginAfterBanner } from '@/utils/banner'
import { safeRedirectPath } from '@/utils/redirect'

const api = axios.create({
  baseURL: '/api',
  timeout: 30000,
  withCredentials: true,
  headers: { 'Content-Type': 'application/json' }
})

const SAFE_METHODS = new Set(['get', 'head', 'options'])

function readCookie(name) {
  try {
    const prefix = `${name}=`
    const hit = document.cookie.split(';').map((item) => item.trim()).find((item) => item.startsWith(prefix))
    return hit ? decodeURIComponent(hit.slice(prefix.length)) : ''
  } catch {
    return ''
  }
}

// 请求拦截器 —— Cookie 会话 + CSRF 双提交头
api.interceptors.request.use(async config => {
  config.headers['X-Requested-With'] = 'XMLHttpRequest'
  if (!SAFE_METHODS.has(String(config.method || 'get').toLowerCase())) {
    const csrf = readCookie('cw_csrf')
    if (csrf) config.headers['X-CSRF-Token'] = csrf
  }
  // 注入真实设备指纹（注册防重 / 证据链）
  try {
    config.headers['X-Device-Fp'] = getDeviceFp()
  } catch {
    /* 指纹不可用时忽略，不影响请求 */
  }
  // PoW：敏感接口发送前静默等待令牌（最多 2.5s，无任何 UI）
  try {
    const url = String(config.url || '')
    if (POW_ENFORCED.some((p) => url.startsWith(p)) && !getPowToken()) {
      await waitForPowToken(2500)
    }
    applyPowHeader(config.headers)
  } catch {
    /* 忽略 */
  }
  return config
})

// 会话续签状态：避免并发多个 401 时重复刷新
let refreshingPromise = null
// 续签已明确失败（Cookie 过期/被吊销）后，本次页面生命周期内不再反复请求 /auth/refresh
let authExpired = false

/**
 * 自动续签：Cookie 会话下直接调用 /auth/refresh，由服务端轮换 HttpOnly Cookie。
 */
function tryAutoRenew() {
  if (authExpired) return Promise.resolve(false)
  if (!isWithinActiveWindow()) return Promise.resolve(false)
  if (!refreshingPromise) {
    refreshingPromise = api.post('/auth/refresh')
      .then(res => {
        const user = res.data?.user
        if (user) localStorage.setItem('cw_user', JSON.stringify(user))
        localStorage.setItem('cw_auth', '1')
        authExpired = false
        return true
      })
      .catch(err => {
        // 401 表示 Cookie 会话已经过期/被吊销，不要继续重试
        if (err?.response?.status === 401) authExpired = true
        return false
      })
      .finally(() => { refreshingPromise = null })
  }
  return refreshingPromise
}

// 响应拦截器 —— 统一错误处理 + 401 自动续签重放
api.interceptors.response.use(
  res => {
    if (res.data?.token) authExpired = false
    return res.data
  },
  async err => {
    const msg = err.response?.data?.message || '网络错误'
    // 401 未授权：登录/注册/refresh 接口自身的 401 不应续签（让页面自己处理错误显示）
    if (err.response?.status === 401) {
      const url = err.config?.url || ''
      const isAuthRequest = url.startsWith('/auth/login') || url.startsWith('/auth/register')
      const isRefreshRequest = url.startsWith('/auth/refresh')
      // 安全(2026-10-25 审计 P2-3): 同一请求最多自动重放一次, 防续签-重放死循环
      if (err.config?._retried) return Promise.reject(err)
      if (!isAuthRequest) {
        // /auth/refresh 自身返回 401 时不要再递归触发续签
        if (!isRefreshRequest) {
          // 尝试自动续签（仅 10 分钟内活跃时）；续签成功则用新 token 重放原请求
          const renewed = await tryAutoRenew()
          if (renewed) {
            const newConfig = { ...err.config, _retried: true }
            newConfig.headers = { ...(newConfig.headers || {}) }
            return api.request(newConfig)
          }
        }
        // 续签失败/超时：清除登录信息，Toast 提示登录过期后跳登录页
        const hadToken = localStorage.getItem('cw_auth') === '1'
        localStorage.removeItem('cw_auth')
        localStorage.removeItem('cw_user')
        localStorage.removeItem('cw_last_active')
        if (hadToken && !window.location.pathname.startsWith('/login')) {
          showBanner('登录已过期,请重新登录!')
          navigateToLoginAfterBanner(
            undefined,
            safeRedirectPath(
              window.location.pathname + window.location.search + window.location.hash,
            ),
          )
        }
      }
    }
    // 强制 QQ 绑定门禁：后端返回 403 bind_required 时统一引导到 /bind（保留当前站内路径供绑定后回跳）
    const isBindRequired = err.response?.status === 403 && (
      err.response?.data?.code === 'BIND_REQUIRED' ||
      err.response?.data?.detail === 'bind_required'
    )
    const isBindGuide = window.location.pathname === '/bind' || window.location.pathname === '/register/success'
    if (isBindRequired && !isBindGuide) {
      let bindRequired = false
      try { bindRequired = JSON.parse(localStorage.getItem('cw_user') || 'null')?.qqBindRequired === true } catch { bindRequired = false }
      const target = window.location.pathname + window.location.search + window.location.hash
      const guide = bindRequired ? '/register/success' : '/bind'
      window.location.href = guide + '?redirect=' + encodeURIComponent(target)
    }
    // 通用错误红横幅（401 登录相关与 403 封禁/绑定跳转类不弹，避免与登录页/封禁页冲突）
    const isBannedRedirect = err.response?.status === 403 && ['IP_BANNED', 'DEVICE_BANNED', 'INTERNET_BANNED'].includes(err.response?.data?.code)
    if (err.response?.status !== 401 && !isBannedRedirect && !isBindRequired) {
      showBanner(msg)
    }
    // 403 封禁：跳转封禁页面
    if (err.response?.status === 403 && err.response?.data?.code === 'IP_BANNED') {
      if (window.location.pathname !== '/banned') {
        window.location.href = '/banned'
      }
    }
    // 403 设备指纹封禁：跳转封禁页面
    if (err.response?.status === 403 && err.response?.data?.code === 'DEVICE_BANNED') {
      if (window.location.pathname !== '/banned') {
        window.location.href = '/banned'
      }
    }
    // 403 地区受限（网络管理黑名单）：跳转 Internet_Banned 页面
    if (err.response?.status === 403 && err.response?.data?.code === 'INTERNET_BANNED') {
      if (window.location.pathname !== '/internet-banned') {
        window.location.href = '/internet-banned'
      }
    }
    return Promise.reject(new Error(msg))
  }
)

export default api

/* ========== 各模块 API ========== */

export const authApi = {
  login: (data) => api.post('/auth/login', data),
  loginVerify: (data) => api.post('/auth/login-verify', data),
  passkeyLoginOptions: (data) => api.post('/auth/passkey/login/options', data),
  passkeyLoginVerify: (data) => api.post('/auth/passkey/login/verify', data),
  passkeyCredentials: () => api.get('/auth/passkey/credentials'),
  passkeyRegisterOptions: (data) => api.post('/auth/passkey/register/options', data),
  passkeyRegisterVerify: (data) => api.post('/auth/passkey/register/verify', data),
  passkeyDeleteCredential: (id, data) => api.delete(`/auth/passkey/credentials/${id}`, { data }),
  logout: () => api.post('/auth/logout'),
  register: (data) => api.post('/auth/register', data),
  me: () => api.get('/auth/me'),
  refresh: () => api.post('/auth/refresh')
}

export const dashboardApi = {
  stats: () => api.get('/dashboard/stats')
}

export const eventsApi = {
  list: (params) => api.get('/events', { params }),
  detail: (id) => api.get(`/events/${id}`),
  join: (id, data) => api.post(`/events/${id}/join`, data || {}),
  cancelRegistration: (regId) => api.delete(`/events/registrations/${regId}`),
  create: (data) => api.post('/events', data),
  update: (id, data) => api.put(`/events/${id}`, data),
  remove: (id) => api.delete(`/events/${id}`)
}

export const checkinApi = {
  do: (eventId) => api.post('/checkin', { eventId }),
  history: () => api.get('/checkin/history')
}

export const pointsApi = {
  shop: () => api.get('/points/shop'),
  redeem: (productId) => api.post('/points/shop/redeem', { productId }),
  transactions: (params) => api.get('/points/transactions', { params }),
  assets: () => api.get('/points/assets'),
  config: () => api.get('/points/config'),
  submitVideo: (data) => api.post('/points/videos', data),
  myVideos: () => api.get('/points/videos/mine')
}

export const bindApi = {
  issueCode: () => api.post('/qq/bind/code'),
  status: () => api.get('/qq/bind/status')
}

export const profileApi = {
  get: () => api.get('/profile'),
  update: (data) => api.put('/profile', data),
  updateInfo: (data) => api.put('/profile/info', data),
  uploadAvatar: (formData) => api.post('/profile/avatar', formData, {
    headers: { 'Content-Type': undefined }
  })
}

export const twoFactorApi = {
  status: () => api.get('/auth/2fa/status'),
  setup: () => api.post('/auth/2fa/setup'),
  enable: (code) => api.post('/auth/2fa/enable', { code }),
  disable: (code) => api.post('/auth/2fa/disable', { code }),
  loginVerify: (challengeToken, code) => api.post('/auth/2fa/login-verify', { challengeToken, code })
}

// 个人中心「已授权应用」（第三方授权管理）
export const userOauthApi = {
  apps: () => api.get('/user/oauth/apps'),
  revokeApp: (appId) => api.delete(`/user/oauth/apps/${encodeURIComponent(appId)}`)
}

// 第三方 OAuth 授权确认弹窗（服务端签发的 approval 令牌）
export const oauthConsentApi = {
  info: (approval) => api.get('/oauth/consent', { params: { approval } }),
  decide: (approval, decision) => api.post('/oauth/consent', { approval, decision })
}

export const weatherApi = {
  query: (icao) => api.get('/weather', { params: { icao, _t: Date.now() } })
}

export const feedbackApi = {
  list: () => api.get('/feedback'),
  create: (data) => api.post('/feedback', data)
}

export const applyApi = {
  controller: (data) => api.post('/apply/controller', data),
  staff: (data) => api.post('/apply/staff', data)
}

export const staffApi = {
  list: (params) => api.get('/staff', { params })
}

export const meetingsApi = {
  list: () => api.get('/meetings'),
  // 清除 axios 实例默认的 application/json，让浏览器自动生成 multipart boundary；
  // 否则 FastAPI 收不到 file 字段，会返回「请选择文件」。
  upload: (formData, config = {}) => api.post('/meetings/upload', formData, {
    ...config,
    headers: { ...(config.headers || {}), 'Content-Type': undefined }
  })
}

export const adminApi = {
  // 用户管理
  users: (params = {}) => api.get('/admin/users', { params }),
  unbindQq: (id, data) => api.delete(`/admin/qq/bindings/${id}`, { data }),
  updateUser: (cid, data) => api.put(`/admin/users/${cid}`, data),
  deleteUser: (cid, data) => api.delete(`/admin/users/${cid}`, { data }),
  resetUserPassword: (cid, data) => api.post(`/admin/users/${cid}/reset-password`, data),
  resetUserPasskey: (cid) => api.post(`/admin/users/${cid}/reset-passkey`),
  // 积分商城管理
  pointsConfig: () => api.get('/admin/points/config'),
  updatePointsConfig: (data) => api.put('/admin/points/config', data),
  pointsProducts: () => api.get('/admin/points/products'),
  createPointsProduct: (data) => api.post('/admin/points/products', data),
  updatePointsProduct: (id, data) => api.put(`/admin/points/products/${id}`, data),
  deletePointsProduct: (id) => api.delete(`/admin/points/products/${id}`),
  pointsTransactions: (params) => api.get('/admin/points/transactions', { params }),
  pointsVideos: (params) => api.get('/admin/points/videos', { params }),
  reviewPointsVideo: (id, data) => api.post(`/admin/points/videos/${id}/review`, data),
  settlePointsEvent: (id) => api.post(`/admin/points/events/${id}/settle`),
  settlePointsHours: (data) => api.post('/admin/points/hours/settle', data || {}),
  // 设备指纹封禁（删除+加入黑名单时同步拉黑，防换小号绕过）
  deviceBans: () => api.get('/admin/device-bans'),
  addDeviceBan: (data) => api.post('/admin/device-bans', data),
  deleteDeviceBan: (id) => api.delete(`/admin/device-bans/${id}`),
  // 用户删除审批（非超管删除/删除+封禁 → 提交审批）
  userDeletionRequests: () => api.get('/admin/user-deletion-requests'),
  submitUserDeletionRequest: (data) => api.post('/admin/user-deletion-requests', data),
  approveUserDeletionRequest: (id) => api.post(`/admin/user-deletion-requests/${id}/approve`),
  rejectUserDeletionRequest: (id) => api.post(`/admin/user-deletion-requests/${id}/reject`),
  addIpBan: (data) => api.post('/admin/ip-bans', data),
  updateIpBan: (id, data) => api.put(`/admin/ip-bans/${id}`, data),
  ipBans: () => api.get('/admin/ip-bans'),
  deleteIpBan: (id) => api.delete(`/admin/ip-bans/${id}`),
  // 网络管理（IP 白/黑名单）
  ipList: () => api.get('/admin/ip-list'),
  addIpList: (data) => api.post('/admin/ip-list', data),
  updateIpList: (id, data) => api.put(`/admin/ip-list/${id}`, data),
  deleteIpList: (id) => api.delete(`/admin/ip-list/${id}`),
  importIpList: (data) => api.post('/admin/ip-list/import', data),
  // 网络管理（IP 集合）
  ipGroups: () => api.get('/admin/ip-groups'),
  ipGroupSummary: () => api.get('/admin/ip-groups/summary'),
  addIpGroup: (data) => api.post('/admin/ip-groups', data),
  updateIpGroup: (id, data) => api.put(`/admin/ip-groups/${id}`, data),
  deleteIpGroup: (id) => api.delete(`/admin/ip-groups/${id}`),
  addIpGroupMember: (gid, data) => api.post(`/admin/ip-groups/${gid}/members`, data),
  deleteIpGroupMember: (gid, mid) => api.delete(`/admin/ip-groups/${gid}/members/${mid}`),
  importIpGroup: (data) => api.post('/admin/ip-groups/import', data, { timeout: 120000 }),
  // 公告管理
  announcements: () => api.get('/admin/announcements'),
  createAnnouncement: (data) => api.post('/admin/announcements', data),
  updateAnnouncement: (id, data) => api.put(`/admin/announcements/${id}`, data),
  deleteAnnouncement: (id) => api.delete(`/admin/announcements/${id}`),
  // 权限管理
  permissions: () => api.get('/admin/permissions'),
  updatePermissions: (data) => api.put('/admin/permissions', data),
  // 日志
  loginLogs: (params) => api.get('/admin/logs/login', { params }),
  registerLogs: (params) => api.get('/admin/logs/register', { params }),
  networkLogs: (params) => api.get('/admin/logs/network', { params }),
  auditLogs: (params) => api.get('/admin/logs/audit', { params }),
  // 职员管理
  staff: () => api.get('/admin/staff'),
  createStaff: (data) => api.post('/admin/staff', data),
  updateStaff: (cid, data) => api.put(`/admin/staff/${cid}`, data),
  deleteStaff: (cid) => api.delete(`/admin/staff/${cid}`),
  // 活动管理
  events: () => api.get('/admin/events'),
  createEvent: (data) => api.post('/admin/events', data),
  updateEvent: (id, data) => api.put(`/admin/events/${id}`, data),
  deleteEvent: (id) => api.delete(`/admin/events/${id}`),
  eventRegs: (id) => api.get(`/admin/events/${id}/registrations`),
  cancelEventReg: (regId) => api.delete(`/admin/events/registrations/${regId}`),
  // 机场地面数据（超管 + WEB_SECRET 密码校验）
  submitAirport: (icao, data) => api.post(`/admin/airports/${icao}`, data),
  // 申请管理
  roleApplications: () => api.get('/admin/applications/role'),
  updateRoleApp: (id, data) => api.put(`/admin/applications/role/${id}`, data),
  staffApplications: () => api.get('/admin/applications/staff'),
  updateStaffApp: (id, data) => api.put(`/admin/applications/staff/${id}`, data),
  deleteStaffApp: (id) => api.delete(`/admin/applications/staff/${id}`),
  controllerApplications: () => api.get('/admin/applications/controller'),
  updateControllerApp: (id, data) => api.put(`/admin/applications/controller/${id}`, data),
  deleteControllerApp: (id) => api.delete(`/admin/applications/controller/${id}`),
  // 论坛管理
  forum: () => api.get('/admin/forum'),
  updateForumPost: (id, data) => api.put(`/admin/forum/${id}`, data),
  deleteForumPost: (id) => api.delete(`/admin/forum/${id}`),
  // VA 管理
  va: () => api.get('/admin/va'),
  updateVA: (data) => api.put('/admin/va', data),
  // 飞行计划管理
  flightplans: (params) => api.get('/admin/flightplans', { params }),
  deleteFlightplan: (id) => api.delete(`/admin/flightplans/${id}`),
  // 工单管理
  tickets: (params) => api.get('/admin/tickets', { params }),
  updateTicket: (id, data) => api.put(`/admin/tickets/${id}`, data),
  deleteTicket: (id) => api.delete(`/admin/tickets/${id}`),
  // 管制员管理
  controllers: () => api.get('/admin/controllers'),
  updateController: (cid, data) => api.put(`/admin/controllers/${cid}`, data),
  // 在线管理
  online: () => api.get('/admin/online'),
  updateStaffOnline: (cid, data) => api.put(`/admin/online/staff/${cid}`, data)
}

export const flightplanApi = {
  list: () => api.get('/flightplans'),
  get: (id) => api.get(`/flightplans/${id}`),
  getByShare: (shareId) => api.get(`/flightplans/share/${shareId}`),
  submit: (data) => api.post('/flightplans', data),
  delete: (id) => api.delete(`/flightplans/${id}`),
  syncToFsd: (id) => api.post(`/flightplans/${id}/fsd-sync`),
  simbriefImport: (simbriefId) => api.post('/flightplans/simbrief-import', { simbriefId }),
  previewIcao: (fields) => api.post('/flightplans/icao/preview', fields || {}),
  parseIcao: (icao) => api.post('/flightplans/icao/parse', { icao }),
  fsdOnline: () => api.get('/flightplans/fsd/online'),
  fsdControllers: () => api.get('/flightplans/fsd/controllers'),
  fsdBoundaries: () => api.get('/flightplans/fsd/boundaries')
}

adminApi.oauthClients = () => api.get('/admin/oauth-clients')
adminApi.createOAuthClient = (data) => api.post('/admin/oauth-clients', data)
adminApi.updateOAuthClient = (clientId, data) => api.patch(`/admin/oauth-clients/${clientId}`, data)
adminApi.rotateOAuthClientSecret = (clientId) => api.post(`/admin/oauth-clients/${clientId}/rotate`)
adminApi.deleteOAuthClient = (clientId) => api.delete(`/admin/oauth-clients/${clientId}`)

export const onlineApi = {
  clients: () => api.get('/online/clients'),
  stats: () => api.get('/online/stats'),
  message: (callsign, text) => api.post('/online/message', { callsign, text }),
  broadcast: (text) => api.post('/online/broadcast', { text }),
  kick: (callsign) => api.post('/online/kick', { callsign })
}

export const messageApi = {
  unread: () => api.get('/messages/unread-count'),
  conversations: () => api.get('/messages/conversations'),
  thread: (peerCid) => api.get(`/messages/${peerCid}`),
  send: (toCid, body) => api.post('/messages', { toCid, body })
}

export const chartApi = {
  query: (icao, provider = 'jeppesen', rules = 'IFR') => api.get('/charts', { params: { icao, provider, rules } }),
  route: (dep, arr, xt) => api.get('/charts/route', { params: { dep, arr, xt } }),
}

export const ticketApi = {
  list: (params) => api.get('/tickets', { params }),
  upload: (formData) => api.post('/tickets/upload', formData, {
    headers: { 'Content-Type': undefined }
  }),
  create: (data) => api.post('/tickets', data),
  get: (id) => api.get(`/tickets/${id}`),
  update: (id, data) => api.put(`/tickets/${id}`, data),
  delete: (id) => api.delete(`/tickets/${id}`)
}

/* ========== 增长模块（首连 / 履历 / 活动 2.0 / ATC 学院 / 信任中心 / 运营后台） ==========
   说明：axios 响应拦截器已返回 response.data（形如 {success,data,message}），
   页面用 dataOf() 取 data；错误时 catch(err) 的 message 即后端 message。
   这里只做路由与参数拼接，不做业务判断。 */
export const growthApi = {
  // —— 首连与规则入门 ——
  onboardingStatus: () => api.get('/onboarding/status'),
  onboardingStart: () => api.post('/onboarding/attempts/start'),
  onboardingSubmit: (id, answers) => api.post(`/onboarding/attempts/${id}/submit`, { answers }),
  onboardingOverview: () => api.get('/onboarding/admin/overview'),
  onboardingCreateVersion: (data) => api.post('/onboarding/admin/versions', data),
  onboardingAddExemption: (data) => api.post('/onboarding/admin/exemptions', data),

  // —— 会话与履历 ——
  mySessions: () => api.get('/sessions/me'),
  sessionsLeaderboard: (params) => api.get('/sessions/leaderboard', { params }),
  sessionsAdminList: (params) => api.get('/sessions/admin/list', { params }),
  sessionInvalidate: (id, reason) => api.post(`/sessions/admin/${id}/invalidate`, { reason }),
  sessionRestore: (id) => api.post(`/sessions/admin/${id}/restore`),
  sessionsRecompute: () => api.post('/sessions/recompute'),

  // —— 活动 2.0 ——
  events: (params) => api.get('/event-ops/events', { params }),
  eventDetail: (id) => api.get(`/event-ops/events/${id}`),
  eventMe: (id) => api.get(`/event-ops/events/${id}/me`),
  eventJoin: (id, data) => api.post(`/event-ops/events/${id}/join`, data),
  eventCancel: (id) => api.delete(`/event-ops/events/${id}/join`),
  eventPrefill: (id) => api.post(`/event-ops/events/${id}/prefill`),
  eventAppeal: (id, reason) => api.post(`/event-ops/events/${id}/appeals`, { reason }),
  eventAppealsMy: () => api.get('/event-ops/appeals/my'),
  eventAdminAppeals: (params) => api.get('/event-ops/admin/appeals', { params }),
  eventResolveAppeal: (id, data) => api.post(`/event-ops/appeals/${id}/resolve`, data),
  eventTemplates: () => api.get('/event-ops/templates'),
  createEventTemplate: (data) => api.post('/event-ops/templates', data),
  updateEventTemplate: (id, data) => api.put(`/event-ops/templates/${id}`, data),
  deleteEventTemplate: (id) => api.delete(`/event-ops/templates/${id}`),
  eventConfigure: (id, data) => api.post(`/event-ops/events/${id}/configure`, data),
  eventSetStatus: (id, target) => api.post(`/event-ops/events/${id}/status`, { target }),
  eventSettle: (id) => api.post(`/event-ops/events/${id}/settle`),
  eventStats: (id) => api.get(`/event-ops/events/${id}/stats`),

  // —— ATC 培养学院 ——
  academyStatus: () => api.get('/academy/status'),
  academyMe: () => api.get('/academy/me'),
  academyApply: (data) => api.post('/academy/apply', data),
  academyWithdraw: (id) => api.post(`/academy/applications/${id}/withdraw`),
  academyTheoryStart: (id) => api.post(`/academy/applications/${id}/theory/start`),
  academyTheorySubmit: (id, answers) => api.post(`/academy/applications/${id}/theory/submit`, { answers }),
  academyBook: (id, data) => api.post(`/academy/applications/${id}/bookings`, data),
  academyBookingsMy: () => api.get('/academy/bookings/my'),
  academyCancelBooking: (id) => api.post(`/academy/bookings/${id}/cancel`),
  academyAdminGate: () => api.get('/academy/admin/gate'),
  academyAdminConfig: (data) => api.put('/academy/admin/config', data),
  academyAdminQuestions: () => api.get('/academy/admin/theory/questions'),
  academyCreateQuestion: (data) => api.post('/academy/admin/theory/questions', data),
  academyUpdateQuestion: (id, data) => api.put(`/academy/admin/theory/questions/${id}`, data),
  academyDeleteQuestion: (id) => api.delete(`/academy/admin/theory/questions/${id}`),
  academyImportQuestions: (questions) => api.post('/academy/admin/theory/questions/import', { questions }),
  academyAdminApplications: (params) => api.get('/academy/admin/applications', { params }),
  academyAdminApplication: (id) => api.get(`/academy/admin/applications/${id}`),
  academyInterview: (id, data) => api.post(`/academy/admin/applications/${id}/interview`, data),
  academyCompleteBooking: (id, data) => api.post(`/academy/admin/bookings/${id}/complete`, data),
  academyInternship: (id, data) => api.post(`/academy/admin/applications/${id}/internship`, data),
  academyReleaseApprove: (id, data) => api.post(`/academy/admin/applications/${id}/release/approve`, data),

  // —— 统一资格 / 治理 ——
  myAccess: () => api.get('/me/access'),
  adminQualifications: (params) => api.get('/access/admin/qualifications', { params }),
  grantQualification: (data) => api.post('/access/admin/qualifications/grant', data),
  revokeQualification: (data) => api.post('/access/admin/qualifications/revoke', data),
  shadowReport: () => api.get('/access/admin/shadow-report'),
  governanceRequests: (params) => api.get('/governance/requests', { params }),
  approveGovernance: (id, note) => api.post(`/governance/requests/${id}/approve`, note ? { note } : {}),
  rejectGovernance: (id, note) => api.post(`/governance/requests/${id}/reject`, { note }),

  // —— 信任中心与发布 ——
  trustDocs: (params) => api.get('/trust/docs', { params }),
  trustDoc: (slug, params) => api.get(`/trust/docs/${encodeURIComponent(slug)}`, { params }),
  trustChangelog: () => api.get('/trust/changelog'),
  trustStatus: () => api.get('/trust/status'),
  trustRoster: () => api.get('/trust/roster'),
  trustAppeal: (data) => api.post('/trust/appeals', data),
  trustAppealsMy: () => api.get('/trust/appeals/me'),
  trustAdminDocs: () => api.get('/trust/admin/docs'),
  trustCreateDoc: (data) => api.post('/trust/admin/docs', data),
  trustCreateChangelog: (data) => api.post('/trust/admin/changelog', data),
  trustUpdateStatus: (data) => api.put('/trust/admin/status', data),
  trustCreateIncident: (data) => api.post('/trust/admin/incidents', data),
  trustResolveIncident: (id) => api.post(`/trust/admin/incidents/${id}/resolve`),
  trustAdminAppeals: (params) => api.get('/trust/admin/appeals', { params }),
  trustResolveAppeal: (id, data) => api.post(`/trust/appeals/${id}/resolve`, data),

  adminReleases: () => api.get('/open/admin/releases'),
  createRelease: (data) => api.post('/open/admin/releases', data),
  publishRelease: (id) => api.post(`/open/admin/releases/${id}/publish`),
  unpublishRelease: (id) => api.post(`/open/admin/releases/${id}/unpublish`),
  deleteRelease: (id) => api.delete(`/open/admin/releases/${id}`),
  publicReleases: (params) => api.get('/public/v1/releases', { params })
}
