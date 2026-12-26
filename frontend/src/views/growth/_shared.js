/**
 * 增长模块（首连 / 履历 / 活动 2.0 / ATC 学院 / 信任中心 / 运营后台）共享的
 * 纯函数、枚举文案与接口容错工具。只被 views/growth 与 components/growth 引用。
 * 不依赖全局 store，不修改任何全局状态。
 */

export const FSD_HOST = 'fsd.cwflysim.cn'
export const FSD_PORT = '6809'

export const ACADEMY_POSITIONS = [
  { value: 'GND', label: 'GND · 地面席' },
  { value: 'DEL', label: 'DEL · 放行席' },
  { value: 'TWR', label: 'TWR · 塔台席' },
  { value: 'APP', label: 'APP · 进近席' },
  { value: 'CTR', label: 'CTR · 区域席' }
]

export const POSITION_LABELS = {
  GND: '地面席 GND',
  DEL: '放行席 DEL',
  TWR: '塔台席 TWR',
  APP: '进近席 APP',
  CTR: '区域席 CTR'
}

export const QUALIFICATION_OPTIONS = [
  { value: 'pilot.basic', label: 'pilot.basic · 基础飞行员' },
  { value: 'atc.trainee', label: 'atc.trainee · 管制学员' },
  { value: 'atc.seat.GND', label: 'atc.seat.GND · 地面席' },
  { value: 'atc.seat.DEL', label: 'atc.seat.DEL · 放行席' },
  { value: 'atc.seat.TWR', label: 'atc.seat.TWR · 塔台席' },
  { value: 'atc.seat.APP', label: 'atc.seat.APP · 进近席' },
  { value: 'atc.seat.CTR', label: 'atc.seat.CTR · 区域席' },
  { value: 'atc.instructor', label: 'atc.instructor · 教员' },
  { value: 'atc.mentor', label: 'atc.mentor · 导师' },
  { value: 'atc.examiner', label: 'atc.examiner · 考官' },
  { value: 'event.controller', label: 'event.controller · 活动管制' }
]

const QUALIFICATION_LABELS = {
  'pilot.basic': '基础飞行员',
  'atc.trainee': '管制学员',
  'atc.seat.GND': '地面席',
  'atc.seat.DEL': '放行席',
  'atc.seat.TWR': '塔台席',
  'atc.seat.APP': '进近席',
  'atc.seat.CTR': '区域席',
  'atc.instructor': '教员',
  'atc.mentor': '导师',
  'atc.examiner': '考官',
  'event.controller': '活动管制'
}

export function qualificationLabel(key) {
  if (!key) return '—'
  return QUALIFICATION_LABELS[key] || key
}

export const LIFECYCLE_META = {
  draft: { label: '草稿', tone: 'muted' },
  published: { label: '已发布', tone: 'info' },
  registration_open: { label: '报名中', tone: 'success' },
  registration_closed: { label: '报名截止', tone: 'warn' },
  live: { label: '进行中', tone: 'info' },
  completed: { label: '已结束', tone: 'muted' },
  cancelled: { label: '已取消', tone: 'danger' },
  legacy: { label: '旧版活动', tone: 'muted' }
}

export const LIFECYCLE_FLOW = ['draft', 'published', 'registration_open', 'registration_closed', 'live', 'completed']

export function lifecycleMeta(value) {
  return LIFECYCLE_META[value] || { label: value || '未知状态', tone: 'muted' }
}

export const ACADEMY_STATUS_META = {
  applied: { label: '已提交申请', tone: 'info' },
  interview_scheduled: { label: '面试已安排', tone: 'info' },
  interview_passed: { label: '面试通过', tone: 'success' },
  exam_passed: { label: '理论考试通过', tone: 'success' },
  sim_training: { label: '模拟机训练中', tone: 'info' },
  sim_exam_passed: { label: '模拟机考核通过', tone: 'success' },
  final_review: { label: '放行复核中', tone: 'warn' },
  released: { label: '已放行', tone: 'success' },
  rejected: { label: '未通过', tone: 'danger' },
  withdrawn: { label: '已撤回', tone: 'muted' }
}

export function academyStatusMeta(value) {
  return ACADEMY_STATUS_META[value] || { label: value || '未知状态', tone: 'muted' }
}

/** 学院成长阶段（用于进度条展示） */
export const ACADEMY_STEPS = [
  { key: 'apply', label: '提交申请' },
  { key: 'interview', label: '面试评估' },
  { key: 'theory', label: '理论考试' },
  { key: 'sim', label: '模拟机训练与考核' },
  { key: 'internship', label: '实习带教' },
  { key: 'release', label: '双人放行' }
]

export function academyStepIndex(status) {
  switch (status) {
    case 'applied':
    case 'interview_scheduled': return 1
    case 'interview_passed': return 2
    case 'exam_passed':
    case 'sim_training': return 3
    case 'sim_exam_passed': return 4
    case 'final_review': return 5
    case 'released': return 6
    default: return 0
  }
}

export const APPEAL_STATUS_META = {
  pending: { label: '待处理', tone: 'warn' },
  accepted: { label: '已受理', tone: 'success' },
  rejected: { label: '已驳回', tone: 'muted' }
}

export const ONBOARDING_ATTEMPT_KEY = 'cw_onboarding_attempt_v1'

/* ============================ 响应与字段容错 ============================ */

/** 取出接口 data（拦截器已返回 response.data，形如 {success,data,message}） */
export function dataOf(res) {
  if (res == null) return null
  if (typeof res !== 'object') return res
  if (!Array.isArray(res) && Object.prototype.hasOwnProperty.call(res, 'data')) return res.data
  return res
}

const LIST_KEYS = ['items', 'list', 'rows', 'records', 'events', 'sessions', 'docs', 'applications', 'bookings', 'releases', 'requests', 'appeals', 'questions', 'templates', 'versions', 'attempts', 'qualifications', 'results', 'roster']

/** 从任意常见列表包装中取出数组；取不到返回 [] */
export function listOf(res, ...keys) {
  const d = dataOf(res)
  if (Array.isArray(d)) return d
  if (d && typeof d === 'object') {
    for (const k of [...keys, ...LIST_KEYS]) {
      if (Array.isArray(d[k])) return d[k]
    }
  }
  return []
}

export function asArray(v) {
  if (Array.isArray(v)) return v
  return []
}

export function errText(e, fallback = '请求失败，请稍后重试') {
  const msg = e && typeof e.message === 'string' ? e.message.trim() : ''
  return msg || fallback
}

export function parseJsonMaybe(value, fallback) {
  if (value == null) return fallback
  if (typeof value !== 'string') return value
  try {
    return JSON.parse(value)
  } catch {
    return fallback
  }
}

/** 把单选题 options（数组 / JSON 字符串 / {label,text} 对象数组）统一为字符串数组 */
export function normalizeOptions(raw) {
  const value = parseJsonMaybe(raw, [])
  if (!Array.isArray(value)) return []
  return value.map((opt) => {
    if (opt == null) return ''
    if (typeof opt === 'string' || typeof opt === 'number') return String(opt)
    if (typeof opt === 'object') return String(opt.label ?? opt.text ?? opt.value ?? opt.content ?? '')
    return String(opt)
  })
}

/** 异常标记可能是数组、JSON 字符串或逗号分隔字符串 */
export function flagList(raw) {
  if (raw == null || raw === '') return []
  let value = raw
  if (typeof raw === 'string') {
    const trimmed = raw.trim()
    if (trimmed.startsWith('[')) value = parseJsonMaybe(trimmed, [])
    else value = trimmed.split(/[,;|]/)
  }
  if (!Array.isArray(value)) return []
  return value.map((v) => (typeof v === 'string' ? v.trim() : String(v?.message ?? v?.code ?? v))).filter(Boolean)
}

const FLAG_LABELS = {
  overlap: '时间重叠',
  overlap_session: '会话时间重叠',
  duplicate: '重复会话',
  short: '时长不足 5 分钟',
  missing_role: '缺少角色',
  missing_callsign: '缺少呼号',
  missing_cid: '缺少 CID',
  invalid_role: '角色无效',
  invalid_time: '时间异常',
  no_end: '缺少结束时间',
  short_duration: '时长不足 5 分钟'
}

export function flagLabel(flag) {
  return FLAG_LABELS[flag] || flag
}

/* ============================ 时间与时长 ============================ */

/** 后端时间统一 UTC naive；无时区的 ISO 按 UTC 解析，避免被当成本地时间。 */
export function parseTime(value) {
  if (value == null || value === '') return null
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value
  if (typeof value === 'number') {
    const d = new Date(value)
    return Number.isNaN(d.getTime()) ? null : d
  }
  let s = String(value).trim()
  if (!s) return null
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) {
    const [y, m, d] = s.split('-').map(Number)
    return new Date(y, m - 1, d)
  }
  if (/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(s) && !/(Z|[+-]\d{2}:?\d{2})$/i.test(s)) {
    s = `${s.replace(' ', 'T')}Z`
  }
  const d = new Date(s)
  return Number.isNaN(d.getTime()) ? null : d
}

const pad2 = (n) => String(n).padStart(2, '0')

export function fmtDateTime(value, fallback = '—') {
  const d = parseTime(value)
  if (!d) return fallback
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`
}

export function fmtDate(value, fallback = '—') {
  const d = parseTime(value)
  if (!d) return fallback
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
}

export function fmtDateTimeShort(value, fallback = '—') {
  const d = parseTime(value)
  if (!d) return fallback
  return `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`
}

export function fmtClock(value, fallback = '') {
  const d = parseTime(value)
  if (!d) return fallback
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`
}

export function fmtDuration(minutes) {
  const n = Number(minutes)
  if (!Number.isFinite(n) || n <= 0) return '0 分钟'
  const total = Math.round(n)
  const h = Math.floor(total / 60)
  const m = total % 60
  if (h <= 0) return `${m} 分钟`
  return m > 0 ? `${h} 小时 ${m} 分钟` : `${h} 小时`
}

export function fmtHours(minutes) {
  const n = Number(minutes)
  if (!Number.isFinite(n) || n <= 0) return '0'
  const h = n / 60
  return h >= 100 ? String(Math.round(h)) : (Math.round(h * 10) / 10).toString()
}

/** 剩余毫秒 → "MM:SS"；过期返回 "00:00" */
export function fmtCountdown(ms) {
  const total = Math.max(0, Math.ceil(ms / 1000))
  const m = Math.floor(total / 60)
  const s = total % 60
  return `${pad2(m)}:${pad2(s)}`
}

/** 活动时间：优先 windowStartAt，其次既有 date + time */
export function eventWhen(ev) {
  if (!ev) return '—'
  const settings = ev.settings || {}
  const start = settings.windowStartAt || ev.windowStartAt
  if (start) return fmtDateTime(start)
  const date = ev.date || ''
  const time = ev.time || ''
  const joined = [date, time].filter(Boolean).join(' ')
  return joined || '时间待定'
}

export function roleLabel(role) {
  if (role === 'pilot') return '飞行员'
  if (role === 'controller') return '管制员'
  return role || '—'
}

/* ============================ 其他小工具 ============================ */

export async function copyText(text) {
  const value = String(text ?? '')
  if (!value) return false
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(value)
      return true
    }
  } catch {
    /* 继续走兜底 */
  }
  try {
    const ta = document.createElement('textarea')
    ta.value = value
    ta.setAttribute('readonly', '')
    ta.style.position = 'fixed'
    ta.style.top = '-1000px'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    const ok = document.execCommand('copy')
    document.body.removeChild(ta)
    return ok
  } catch {
    return false
  }
}

export function readStoredUser() {
  try {
    return JSON.parse(localStorage.getItem('cw_user') || 'null')
  } catch {
    return null
  }
}

export function isLoggedIn() {
  try {
    return localStorage.getItem('cw_auth') === '1'
  } catch {
    return false
  }
}

/** 输入框校验：正整数 */
export function toInt(value, fallback = 0) {
  const n = Number(value)
  if (!Number.isFinite(n)) return fallback
  return Math.trunc(n)
}

/** datetime-local 值（本地时间，无时区）→ UTC ISO 字符串（后端存 UTC） */
export function localInputToIso(value) {
  if (!value) return ''
  const d = new Date(String(value))
  return Number.isNaN(d.getTime()) ? '' : d.toISOString()
}

/** ISO / Date → datetime-local 的本地值（YYYY-MM-DDTHH:mm） */
export function isoToLocalInput(value) {
  const d = parseTime(value)
  if (!d) return ''
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}`
}

/** 简单的 HTML 安全（用于给 textarea 拼 JSON 默认值，不用于渲染） */
export function prettyJson(value) {
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return ''
  }
}
