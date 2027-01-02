import { createRouter, createWebHistory } from 'vue-router'
import { touchLastActive } from '@/utils/jwt'
import { loginLocation, safeRedirectPath } from '@/utils/redirect'

const routes = [
  /* ========== 首页 ========== */
  {
    path: '/',
    component: () => import('@/components/portal/PortalLayout.vue'),
    children: [
      { path: '', name: 'PortalHome', meta: { title: '首页' }, component: () => import('@/views/portal/PortalHome.vue') },
      { path: 'about', name: 'AboutUs', meta: { title: '关于我们' }, component: () => import('@/views/portal/AboutUs.vue') },
      { path: 'meetings', name: 'MeetingRecords', meta: { title: '会议记录' }, component: () => import('@/views/portal/MeetingRecords.vue') },
      { path: 'controller-public', name: 'ControllerPublic', meta: { title: '职员公示' }, component: () => import('@/views/portal/Staff.vue') },
      { path: 'cookie-policy', name: 'CookiePolicy', meta: { title: 'Cookie 政策' }, component: () => import('@/views/portal/CookiePolicy.vue') },
      { path: 'privacy-policy', name: 'PrivacyPolicy', meta: { title: '隐私政策' }, component: () => import('@/views/portal/PrivacyPolicy.vue') },
      { path: 'user-agreement', name: 'UserAgreement', meta: { title: '用户协议' }, component: () => import('@/views/portal/UserAgreement.vue') },
      { path: 'security', name: 'Security', meta: { title: '安全漏洞披露' }, component: () => import('@/views/portal/Security.vue') },
      { path: 'download', name: 'Download', meta: { title: '下载客户端' }, component: () => import('@/views/portal/Download.vue') }
    ]
  },

  /* ========== 登录 / 注册 ========== */
  { path: '/login', name: 'Login', meta: { title: '登录' }, component: () => import('@/views/auth/Login.vue') },
  { path: '/register', name: 'Register', meta: { title: '注册' }, component: () => import('@/views/auth/Register.vue') },
  { path: '/register/success', name: 'RegisterSuccess', meta: { title: '注册成功' }, component: () => import('@/views/auth/RegisterSuccess.vue') },
  { path: '/bind', name: 'BindRequired', meta: { title: '绑定 QQ' }, component: () => import('@/views/auth/BindRequired.vue') },
  { path: '/forgot-password', name: 'ForgotPassword', meta: { title: '找回密码' }, component: () => import('@/views/auth/ForgotPassword.vue') },
  { path: '/oauth/authorize', name: 'OAuthAuthorize', meta: { title: '授权登录' }, component: () => import('@/views/auth/OAuthAuthorize.vue') },
  { path: '/oauth/consent', name: 'OAuthConsent', meta: { title: '授权确认' }, component: () => import('@/views/auth/OAuthConsent.vue') },
  { path: '/banned', name: 'Banned', meta: { title: '账号已封禁' }, component: () => import('@/views/err/Banned.vue') },
  { path: '/internet-banned', name: 'InternetBanned', meta: { title: '访问受限' }, component: () => import('@/views/err/Internet_Banned.vue') },

  /* ========== 增长模块：公开页面（首连入门 / ATC 学院 / 信任中心） ========== */
  { path: '/start', name: 'StartGuide', meta: { title: '首连入门' }, component: () => import('@/views/growth/StartGuide.vue') },
  { path: '/academy', name: 'Academy', meta: { title: 'ATC 学院' }, component: () => import('@/views/growth/Academy.vue') },
  { path: '/trust', name: 'TrustCenter', meta: { title: '信任中心' }, component: () => import('@/views/growth/Trust.vue') },

  /* ========== 主应用（登录后） ========== */
  {
    path: '/',
    component: () => import('@/components/layout/AppLayout.vue'),
    children: [
      { path: '', redirect: '/dashboard' },
      { path: 'dashboard', name: 'Dashboard', meta: { title: '仪表盘' }, component: () => import('@/views/Dashboard.vue') },
      { path: 'events', name: 'Events', meta: { title: '飞行活动' }, component: () => import('@/views/Events.vue') },
      { path: 'checkin', name: 'CheckIn', meta: { title: '活动签到' }, component: () => import('@/views/CheckIn.vue') },
      { path: 'profile', name: 'Profile', meta: { title: '个人中心' }, component: () => import('@/views/Profile.vue') },
      { path: 'map', name: 'OnlineMap', meta: { title: '在线地图' }, component: () => import('@/views/OnlineMap.vue') },
      { path: 'network', name: 'NetworkFlight', meta: { title: '连飞活动' }, component: () => import('@/views/NetworkFlight.vue') },
      { path: 'feedback', name: 'Feedback', meta: { title: '投诉与反馈' }, component: () => import('@/views/Feedback.vue') },
      { path: 'tickets', name: 'Tickets', meta: { title: '工单中心' }, component: () => import('@/views/Tickets.vue') },
      { path: 'apply/controller', name: 'ApplyController', meta: { title: '管制员申请' }, component: () => import('@/views/ApplyController.vue') },
      { path: 'apply/staff', name: 'ApplyStaff', meta: { title: '职员申请' }, component: () => import('@/views/ApplyStaff.vue') },
      { path: 'staff-display', name: 'StaffDisplay', meta: { title: '职员公示' }, component: () => import('@/views/StaffDisplay.vue') },
      { path: 'flight-plan', name: 'FlightPlan', meta: { title: '飞行计划' }, component: () => import('@/views/FlightPlan.vue') },
      { path: 'flight-plan/share/:shareId', name: 'FlightPlanShare', meta: { title: '共享飞行计划' }, component: () => import('@/views/FlightPlan.vue') },
      { path: 'charts', name: 'Charts', meta: { title: '航情查询' }, component: () => import('@/views/Charts.vue') },
          // 新功能页面
      { path: 'notifications', name: 'Notifications', meta: { title: '通知中心' }, component: () => import('@/views/notifications/Notifications.vue') },
      { path: 'flight-archive', name: 'FlightArchive', meta: { title: '飞行档案' }, component: () => import('@/views/flight/FlightArchive.vue') },
  { path: 'online-clients', name: 'OnlineClients', meta: { title: '在线客户端' }, component: () => import('@/views/OnlineClients.vue') },
  { path: 'admin/oauth-clients', name: 'AdminOAuthClients', meta: { title: 'OAuth2 客户端', requiresAuth: true }, component: () => import('@/views/admin/OAuthClients.vue') },
  { path: 'admin/online-clients', name: 'AdminOnlineClients', meta: { title: '在线客户端管理', requiresAuth: true }, component: () => import('@/views/admin/OnlineClientsAdmin.vue') },
      { path: 'points', name: 'Points', meta: { title: '积分成就' }, component: () => import('@/views/points/Points.vue') },
      { path: 'shop', name: 'Shop', meta: { title: '积分商城' }, component: () => import('@/views/points/Shop.vue') },
      { path: 'leaderboard', name: 'Leaderboard', meta: { title: '排行榜' }, component: () => import('@/views/points/Leaderboard.vue') },
      { path: 'forum', name: 'ForumBoards', beforeEnter() { window.open('https://cwforum.org', '_blank'); return '/dashboard' } },
      { path: 'forum/board/:boardId', beforeEnter() { window.open('https://cwforum.org', '_blank'); return '/dashboard' } },
      { path: 'forum/post/:postId', beforeEnter() { window.open('https://cwforum.org', '_blank'); return '/dashboard' } },
      { path: 'forum/new', beforeEnter() { window.open('https://cwforum.org', '_blank'); return '/dashboard' } },
      { path: 'knowledge', name: 'KnowledgeBase', meta: { title: '知识库' }, component: () => import('@/views/knowledge/KnowledgeBase.vue') },
      { path: 'knowledge/:id', name: 'ArticleDetail', meta: { title: '文章详情' }, component: () => import('@/views/knowledge/ArticleDetail.vue') },
      { path: 'airport/:icao', name: 'AirportDetail', meta: { title: '机场详情' }, component: () => import('@/views/airport/AirportDetail.vue') },
      // 修复(2026-10-30): AirportDetail 的「查看气象」跳 /weather?icao=xxx，但此前该路由不存在 → 404；补上路由
      { path: 'weather', name: 'Weather', meta: { title: '气象报文' }, component: () => import('@/views/Weather.vue') },
      { path: 'search', name: 'SearchPage', meta: { title: '搜索' }, component: () => import('@/views/search/SearchPage.vue') },
      { path: 'training', name: 'TrainingCenter', meta: { title: '培训中心' }, component: () => import('@/views/training/TrainingCenter.vue') },
      { path: 'training/exam/:examId', name: 'TrainingExam', meta: { title: '在线考试' }, component: () => import('@/views/training/TrainingExam.vue') },
      { path: 'schedule', name: 'ControllerSchedule', meta: { title: '管制排班' }, component: () => import('@/views/schedule/ControllerSchedule.vue') },
      { path: 'my-applications', name: 'MyApplications', meta: { title: '我的申请' }, component: () => import('@/views/applications/MyApplications.vue') },
      { path: 'my-registrations', name: 'MyRegistrations', meta: { title: '我的报名' }, component: () => import('@/views/registrations/MyRegistrations.vue') },
      // 增长模块（登录后）：履历与活动 2.0
      { path: 'logbook', name: 'Logbook', meta: { title: '我的履历' }, component: () => import('@/views/growth/Logbook.vue') },
      { path: 'events-v2', name: 'EventsV2', meta: { title: '活动中心 2.0' }, component: () => import('@/views/growth/EventsV2.vue') }
    ]
  },

  /* ========== 管理后台（作为侧边栏子路由，不跳转独立UI） ========== */
  {
    path: '/admin',
      component: () => import('@/components/layout/AppLayout.vue'),
    children: [
      { path: '', redirect: '/admin/users' },
      { path: 'users', name: 'AdminUsers', meta: { title: '用户管理', requiredPermission: 'user' }, component: () => import('@/views/admin/Users.vue') },
      { path: 'announcements', name: 'AdminAnnouncements', meta: { title: '公告管理', requiredPermission: 'staff' }, component: () => import('@/views/admin/Announcements.vue') },
      { path: 'meetings', name: 'AdminMeetings', meta: { title: '会议记录管理', requiredRating: 11 }, component: () => import('@/views/admin/MeetingsManage.vue') },
      { path: 'permissions', name: 'AdminPermissions', meta: { title: '权限等级', requiredPermission: 'user' }, component: () => import('@/views/admin/Permissions.vue') },
      { path: 'rating', name: 'AdminRating', meta: { title: '权限管理', requiredPermission: 'user' }, component: () => import('@/views/admin/RatingManage.vue') },
      { path: 'login-logs', name: 'AdminLoginLogs', meta: { title: '登录日志', requiredPermission: 'online', requiredRating: 12 }, component: () => import('@/views/admin/LoginLogs.vue') },
      { path: 'register-logs', name: 'AdminRegisterLogs', meta: { title: '注册日志', requiredPermission: 'online', requiredRating: 12 }, component: () => import('@/views/admin/RegisterLogs.vue') },
      { path: 'network-logs', name: 'AdminNetworkLogs', meta: { title: '网络日志', requiredPermission: 'online', requiredRating: 12 }, component: () => import('@/views/admin/NetworkLogs.vue') },
      { path: 'audit-logs', name: 'AdminAuditLogs', meta: { title: '审计日志', requiredPermission: 'online', requiredRating: 12 }, component: () => import('@/views/admin/AuditLogs.vue') },
      { path: 'events', name: 'AdminEvents', meta: { title: '活动管理', requiredPermission: 'event' }, component: () => import('@/views/admin/EventsManage.vue') },
      { path: 'role-applications', name: 'AdminRoleApplications', meta: { title: '角色变更审批', requiredPermission: 'staff', requiredRating: 12 }, component: () => import('@/views/admin/RoleApplications.vue') },
      { path: 'staff-applications', name: 'AdminStaffApplications', meta: { title: '职员申请管理', requiredPermission: 'staff' }, component: () => import('@/views/admin/StaffApplications.vue') },
      { path: 'controller-applications', name: 'AdminControllerApplications', meta: { title: '管制申请', requiredPermission: 'controller' }, component: () => import('@/views/admin/ControllerApplications.vue') },
      { path: 'flightplans', name: 'AdminFlightPlans', meta: { title: '飞行计划管理', requiredPermission: 'flightplan' }, component: () => import('@/views/admin/FlightPlans.vue') },
      { path: 'tickets', name: 'AdminTickets', meta: { title: '工单管理', requiredPermission: 'ticket' }, component: () => import('@/views/admin/Tickets.vue') },
      { path: 'controllers', name: 'AdminControllers', meta: { title: '管制员管理', requiredPermission: 'controller' }, component: () => import('@/views/admin/Controllers.vue') },
      { path: 'config', name: 'AdminSystemConfig', meta: { title: '系统配置', requiredPermission: 'user', requiredRating: 12 }, component: () => import('@/views/admin/AdminSystemConfig.vue') },
      { path: 'points', name: 'AdminPoints', meta: { title: '积分商城管理', requiredPermission: 'user' }, component: () => import('@/views/admin/AdminPoints.vue') },
      { path: 'deletion-approvals', name: 'AdminDeletionApprovals', meta: { title: '删除账户审批', requiredPermission: 'user', requiredRating: 12 }, component: () => import('@/views/admin/UserApprovals.vue') },
      // 增长运营后台：页面按 /me/access capabilities 过滤可见能力；入口仍由守卫要求 rating >= 8
      { path: 'growth', name: 'AdminGrowth', meta: { title: '增长运营' }, component: () => import('@/views/growth/AdminGrowth.vue') }
    ]
  }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

/**
 * 平台权限等级定义
 *   0  = 普通用户
 *   8  = 协管员
 *   9  = 高级协管员
 *   11 = 管理员
 *   12 = 超级管理员
 */
// 路由守卫：检查登录状态和 rating 节点权限；token 过期时前端判定续签
async function hasCookieSession() {
  try {
    const res = await fetch('/api/auth/me', {
      method: 'GET',
      credentials: 'include',
      headers: { 'X-Requested-With': 'XMLHttpRequest' }
    })
    return res.ok
  } catch {
    return false
  }
}

function clearStaleAuthMarker() {
  localStorage.removeItem('cw_auth')
  localStorage.removeItem('cw_user')
  localStorage.removeItem('cw_last_active')
  localStorage.removeItem('cw_token')
}

router.beforeEach(async (to, from, next) => {
  // 公开页
  const publicPages = ['/', '/about', '/meetings', '/controller-public', '/cookie-policy', '/privacy-policy', '/user-agreement', '/security', '/download', '/login', '/register', '/oauth/authorize', '/banned', '/internet-banned', '/start', '/academy', '/trust']

  const loggedIn = localStorage.getItem('cw_auth') === '1'
  // 兼容 /download/ 这类尾斜杠访问；否则会误走受保护分支跳登录页。
  const currentPath = to.path.replace(/\/+$/, '') || '/'

  // 不存在的页面：已登录 → 返回仪表盘；未登录 → 跳转登录页
  if (!to.matched.length) {
    next(loggedIn ? '/dashboard' : '/login')
    return
  }

  // 公开页面直接放行（但登录页也记录一下活跃时间，方便回登录后判定）
  if (publicPages.includes(currentPath)) {
    if (loggedIn) {
      touchLastActive()
      // 已登录再访问登录/注册页：直接回到目标页，避免「明明登录了还要再登一次」
      if (currentPath === '/login' || currentPath === '/register') {
        const target = safeRedirectPath(to.query && to.query.redirect) || '/dashboard'
        // cw_auth 只是前端标记；HttpOnly cookie 可能已过期。
        // 否则 OAuth 会在 /api/oauth/authorize -> /login 之间无限循环。
        if (!(await hasCookieSession())) {
          clearStaleAuthMarker()
          next()
          return
        }
        if (target.startsWith('/api/')) {
          window.location.replace(target)
          return
        }
        next(target)
        return
      }
    }
    next()
    return
  }

  // 未登录访问受保护页面 → 跳转登录，并携带安全的站内回跳地址
  if (!loggedIn) {
    next(loginLocation(to.fullPath))
    return
  }

  // Cookie 会话下不再从 JWT 读取身份；权限数据来自登录时服务端返回的 profile。
  // 真正的权限校验始终由后端 get_verified_user 完成，前端只做入口收敛。
  touchLastActive()
  let user = null
  try { user = JSON.parse(localStorage.getItem('cw_user') || 'null') } catch { user = null }
  const userRating = user?.rating ?? 0
  // 基于 JWT 的权限检查
  // 管理后台路由：整体要求 rating >= 8（协管员及以上），再检查细分权限
  const isAdminRoute = to.path.startsWith('/admin')
  if (isAdminRoute) {
    // 管理后台整体门槛：普通用户（rating < 8）一律无入口
    if (userRating < 8) {
      next('/dashboard')
      return
    }
    const isAdminLevel = userRating >= 11
    const userPerms = (user?.permissions || '').split(',').filter(Boolean)
    const requiredPerm = to.meta?.requiredPermission
    if (requiredPerm && !isAdminLevel) {
      if (!userPerms.includes(requiredPerm)) {
        next('/dashboard')
        return
      }
    } else if (!requiredPerm && !isAdminLevel && userPerms.length === 0) {
      next('/dashboard')
      return
    }
  }
  if (to.meta.minLevel && userRating < to.meta.minLevel) {
    next('/dashboard')
    return
  }
  // 超管专属页面：rating
  if (to.meta.requiredRating && userRating < to.meta.requiredRating) {
    next('/dashboard')
    return
  }
  // 强制 QQ 绑定门禁：仅当后端状态接口明确返回 enforce=true 且未绑定时前置跳转，
  // 避免 QQ_BIND_ENFORCE=false 的自愿阶段误拦；实际数据接口仍由后端门禁兜底。
  const bindExempt = currentPath === '/bind' || currentPath === '/register/success'
  const userPerms = (user?.permissions || '').split(',').filter(Boolean)
  const isBindAdminExempt = userRating >= 8 && userPerms.length > 0
  if (!bindExempt && user && user.qqBound === false && !isBindAdminExempt) {
    if (user.qqBindRequired === true) {
      next({ path: '/register/success', query: { redirect: to.fullPath } })
      return
    }
    if (user.qqBindEnforced === true) {
      next({ path: '/bind', query: { redirect: to.fullPath } })
      return
    }
  }
  next()
})

// 标题兜底：index.html 静态标题为 Loading.（供首页加载动画使用）。
// 导航完成后：首页由 PortalHome 自己处理（Loading 动画 + 正式标题）；
// 登录/注册页保持与首页一致的正式站点名「CW - 青翼模拟飞行连飞平台」；
// 其他页面使用路由 meta.title 生成「xx - CWFLY」，无 meta.title 则回退为 CWFLY。
router.afterEach((to) => {
  if (to.name === 'PortalHome') return
  if (to.name === 'Login' || to.name === 'Register') {
    document.title = 'CW - 青翼模拟飞行连飞平台'
    return
  }
  document.title = to.meta?.title ? `${to.meta.title} - CWFLY` : 'CWFLY'
})

// 发版后旧页面可能仍引用已删除的 chunk，表现为点击 /download 白屏。
// 仅对动态 import 失败做一次带冷却的硬刷新，避免死循环。
router.onError((error, to) => {
  const msg = String(error?.message || error || '')
  if (!/dynamically imported module|Importing a module script failed|Loading chunk/i.test(msg)) return
  try {
    const key = 'cw_chunk_reload_at'
    const last = Number(sessionStorage.getItem(key) || 0)
    if (Date.now() - last < 15000) return
    sessionStorage.setItem(key, String(Date.now()))
    window.location.assign(to?.fullPath || '/download')
  } catch {
    window.location.reload()
  }
})

export default router
