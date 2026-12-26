<template>
  <GrowthCanvas>
    <div class="logbook">
      <header class="lb-head">
        <div>
          <p class="eyebrow">FLIGHT LOGBOOK</p>
          <h1>我的飞行履历</h1>
          <p class="lb-lead">
            每一次起飞与守听，都沉淀为可验证的时长记录。新会话按角色分别统计，旧版累计单独展示，不做推断。
          </p>
        </div>
        <div v-if="who" class="lb-who">
          <span>当前账号</span>
          <strong>{{ who }}</strong>
        </div>
      </header>

      <!-- 新会话统计 -->
      <section class="stat-grid" aria-label="新会话时长">
        <article class="stat-card">
          <span class="stat-label">新会话 · 飞行员</span>
          <div class="stat-value">
            <template v-if="pilotMinutes != null">{{ fmtHours(pilotMinutes) }}<small>小时</small></template>
            <template v-else>—</template>
          </div>
          <p class="stat-sub">{{ pilotMinutes != null ? fmtDuration(pilotMinutes) : loading ? '正在汇总…' : '暂无会话数据' }}</p>
        </article>
        <article class="stat-card">
          <span class="stat-label">新会话 · 管制员</span>
          <div class="stat-value">
            <template v-if="controllerMinutes != null">{{ fmtHours(controllerMinutes) }}<small>小时</small></template>
            <template v-else>—</template>
          </div>
          <p class="stat-sub">{{ controllerMinutes != null ? fmtDuration(controllerMinutes) : loading ? '正在汇总…' : '暂无会话数据' }}</p>
        </article>
        <article class="stat-card">
          <span class="stat-label">有效飞行次数</span>
          <div class="stat-value">
            <template v-if="flightsCount != null">{{ flightsCount }}<small>次</small></template>
            <template v-else>—</template>
          </div>
          <p class="stat-sub">{{ flightsCount != null ? '单次满 5 分钟计入有效' : loading ? '正在汇总…' : '暂无会话数据' }}</p>
        </article>
      </section>

      <!-- 旧版累计 -->
      <section class="legacy" aria-label="旧版累计">
        <div class="legacy-copy">
          <p class="eyebrow">LEGACY TOTALS</p>
          <h2>旧版累计</h2>
          <p>旧版记录只保留累计总时长，没有会话明细。它不会计入新会话时长，也不会被用来推断角色拆分。</p>
        </div>
        <div class="legacy-grid">
          <div class="legacy-item">
            <span>旧版飞行累计</span>
            <strong>{{ legacyPilot != null ? fmtDuration(legacyPilot) : '—' }}</strong>
            <small>{{ legacyPilot != null ? '来自旧版用户资料' : '暂无数据' }}</small>
          </div>
          <div class="legacy-item">
            <span>旧版管制累计</span>
            <strong>{{ legacyAtc != null ? fmtDuration(legacyAtc) : '—' }}</strong>
            <small>{{ legacyAtc != null ? '来自旧版用户资料' : '暂无数据' }}</small>
          </div>
        </div>
      </section>
      <p v-if="!loading && !loadError && legacyPilot === 0 && legacyAtc === 0" class="legacy-empty">
        暂无旧版累计记录；新会话时长会在首次连飞后开始累计。
      </p>

      <div class="lb-grid">
        <!-- 最近会话 -->
        <section class="panel sessions-panel" aria-labelledby="recent-title">
          <header class="panel-head">
            <div>
              <h2 id="recent-title">最近会话</h2>
              <p>按连接时间由近到远展示；异常或已作废的记录会单独标注。</p>
            </div>
            <button type="button" class="text-btn" :disabled="loading" @click="loadMine">
              {{ loading ? '同步中…' : '刷新' }}
            </button>
          </header>

          <div v-if="loadError" class="notice notice--error" role="alert">
            <div>
              <strong>暂时无法同步履历</strong>
              <p>{{ loadError }}</p>
              <button type="button" class="mini-btn" @click="loadMine">重试</button>
            </div>
          </div>

          <div v-if="loading && !sessions.length" class="skeleton-list" aria-hidden="true">
            <div v-for="n in 4" :key="n" class="skeleton-row">
              <span class="sk sk--chip"></span>
              <div class="sk-lines">
                <span class="sk sk--line"></span>
                <span class="sk sk--line sk--short"></span>
              </div>
              <span class="sk sk--dur"></span>
            </div>
          </div>

          <div v-else-if="!sessions.length" class="empty">
            <span class="empty-mark" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
                <path d="M3 13h3.6l2.8-7 2.2 7H16l2 2h3" />
                <path d="M3 20h18" />
              </svg>
            </span>
            <strong>暂无会话数据</strong>
            <p>完成一次至少 5 分钟的连飞后，会话会自动出现在这里。异常会话可能需要管理员复核。</p>
            <router-link to="/events-v2" class="link-arrow">去活动中心看看 <span aria-hidden="true">→</span></router-link>
          </div>

          <template v-else>
            <ul class="session-list">
              <li v-for="(s, i) in displaySessions" :key="s.id ?? s.sessionId ?? i" class="session-row">
                <span class="role-chip" :class="s.role === 'controller' ? 'role-chip--atc' : 'role-chip--pilot'">
                  {{ roleLabel(s.role) }}
                </span>
                <div class="session-main">
                  <div class="session-title">
                    <strong>{{ s.callsign || '—' }}</strong>
                    <span v-if="s.seat" class="session-seat">{{ s.seat }}</span>
                    <span v-if="!isValid(s)" class="tag tag--invalid">已作废</span>
                    <span v-for="flag in flagsFor(s)" :key="flag" class="tag tag--warn">{{ flagLabel(flag) }}</span>
                  </div>
                  <p class="session-time">
                    {{ fmtDateTime(s.connectedAt) }}
                    <template v-if="s.disconnectedAt">
                      <span class="time-arrow" aria-hidden="true">→</span>{{ fmtClock(s.disconnectedAt) }}
                    </template>
                    <template v-else>
                      <span class="time-arrow" aria-hidden="true">→</span>进行中
                    </template>
                  </p>
                  <p v-if="s.invalidReason" class="session-reason">作废原因：{{ s.invalidReason }}</p>
                </div>
                <div class="session-dur">
                  <strong>{{ fmtDuration(sessionMinutes(s)) }}</strong>
                  <span>{{ sourceLabel(s.source) }}</span>
                </div>
              </li>
            </ul>
            <button
              v-if="sessions.length > 8"
              type="button"
              class="more-btn"
              @click="showAll = !showAll"
            >
              {{ showAll ? '收起' : `展开全部 ${sessions.length} 条` }}
            </button>
          </template>
        </section>

        <!-- 时长榜单 -->
        <aside class="panel board-panel" aria-labelledby="board-title">
          <header class="panel-head">
            <div>
              <p class="eyebrow">LEADERBOARD</p>
              <h2 id="board-title">{{ boardTitle }}</h2>
              <p>仅统计有效会话时长，榜单不展示真实姓名、CID 等个人信息。</p>
            </div>
          </header>

          <div class="seg" role="tablist" aria-label="榜单周期">
            <button
              v-for="p in periods"
              :key="p.value"
              type="button"
              role="tab"
              class="seg-btn"
              :class="{ 'is-active': period === p.value }"
              :aria-selected="period === p.value ? 'true' : 'false'"
              @click="period = p.value"
            >
              {{ p.label }}
            </button>
          </div>
          <div class="seg" role="tablist" aria-label="榜单角色">
            <button
              v-for="r in roles"
              :key="r.value"
              type="button"
              role="tab"
              class="seg-btn"
              :class="{ 'is-active': role === r.value }"
              :aria-selected="role === r.value ? 'true' : 'false'"
              @click="role = r.value"
            >
              {{ r.label }}
            </button>
          </div>

          <div v-if="boardError" class="notice notice--error" role="alert">
            <div>
              <strong>榜单暂时不可用</strong>
              <p>{{ boardError }}</p>
              <button type="button" class="mini-btn" @click="loadBoard">重试</button>
            </div>
          </div>

          <div v-if="boardLoading && !board.length" class="board-loading" aria-live="polite">
            <span class="spinner" aria-hidden="true"></span>正在读取榜单…
          </div>

          <div v-else-if="!board.length" class="empty empty--small">
            <strong>暂无榜单数据</strong>
            <p>{{ boardTitle }}还没有记录，完成一次连飞后就会出现在这里。</p>
          </div>

          <ol v-else class="rank-list">
            <li v-for="(row, i) in board" :key="row.rank ?? row.callsign ?? i" class="rank-row">
              <span class="rank-no" :class="{ 'rank-no--top': (row.rank ?? i + 1) <= 3 }">{{ row.rank ?? i + 1 }}</span>
              <div class="rank-main">
                <strong>{{ row.displayName || row.callsign || '匿名飞友' }}</strong>
                <span>{{ row.callsign || '—' }} · {{ row.flights ?? 0 }} 架次</span>
              </div>
              <span class="rank-min">{{ fmtDuration(row.minutes) }}</span>
            </li>
          </ol>

          <p class="board-foot">榜单按有效会话时长排序，每小时自动更新；公开数据不含 CID 与真实姓名。</p>
        </aside>
      </div>
    </div>
  </GrowthCanvas>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import GrowthCanvas from '@/components/growth/GrowthCanvas.vue'
import { growthApi } from '@/api'
import {
  dataOf,
  errText,
  flagLabel,
  flagList,
  fmtClock,
  fmtDateTime,
  fmtDuration,
  fmtHours,
  listOf,
  readStoredUser,
  roleLabel
} from './_shared'

const user = ref(readStoredUser())
const who = computed(() => user.value?.callsign || user.value?.username || '')

const loading = ref(true)
const loadError = ref('')
const sessions = ref([])
const totals = ref(null)
const legacy = ref(null)
const showAll = ref(false)

const periods = [
  { value: 'week', label: '本周' },
  { value: 'month', label: '本月' }
]
const roles = [
  { value: 'pilot', label: '飞行员榜' },
  { value: 'controller', label: '管制榜' }
]
const period = ref('week')
const role = ref('pilot')
const board = ref([])
const boardLoading = ref(false)
const boardError = ref('')
let boardSeq = 0

const displaySessions = computed(() => (showAll.value ? sessions.value : sessions.value.slice(0, 8)))

function numOrNull(value) {
  if (value == null || value === '') return null
  const n = Number(value)
  return Number.isFinite(n) ? n : null
}

const pilotMinutes = computed(() => numOrNull(totals.value?.pilotMinutes))
const controllerMinutes = computed(() => numOrNull(totals.value?.controllerMinutes))
const flightsCount = computed(() => numOrNull(totals.value?.flights))
const legacyPilot = computed(() => numOrNull(legacy.value?.pilotMinutes))
const legacyAtc = computed(() => numOrNull(legacy.value?.atcMinutes ?? legacy.value?.controllerMinutes))

const boardTitle = computed(() => `${period.value === 'week' ? '本周' : '本月'}${role.value === 'pilot' ? '飞行员' : '管制员'}榜`)

function isValid(s) {
  const v = s?.valid
  return !(v === 0 || v === false || v === '0')
}

function flagsFor(s) {
  return flagList(s?.anomalyFlags)
}

function sessionMinutes(s) {
  const m = Number(s?.durationMinutes)
  if (Number.isFinite(m)) return m
  const sec = Number(s?.durationSeconds)
  return Number.isFinite(sec) ? Math.round(sec / 60) : 0
}

function sourceLabel(source) {
  switch (source) {
    case 'gateway':
    case 'cwlink2':
      return 'CWLink2 网关注入'
    case 'flightlog':
      return '飞行记录同步'
    default:
      return source ? `来源：${source}` : '会话记录'
  }
}

async function loadMine() {
  loading.value = true
  loadError.value = ''
  try {
    const r = await growthApi.mySessions()
    const d = dataOf(r)
    if (d && typeof d === 'object') {
      sessions.value = Array.isArray(d.sessions) ? d.sessions : []
      totals.value = d.totals && typeof d.totals === 'object' ? d.totals : null
      legacy.value = d.legacy && typeof d.legacy === 'object' ? d.legacy : null
    } else {
      sessions.value = []
      totals.value = null
      legacy.value = null
    }
    showAll.value = false
  } catch (e) {
    loadError.value = errText(e, '暂时无法获取会话数据，请稍后重试')
    sessions.value = []
    totals.value = null
    legacy.value = null
  } finally {
    loading.value = false
  }
}

async function loadBoard() {
  const seq = ++boardSeq
  boardLoading.value = true
  boardError.value = ''
  try {
    const r = await growthApi.sessionsLeaderboard({ period: period.value, role: role.value, limit: 20 })
    if (seq !== boardSeq) return
    board.value = listOf(r).map((row, i) => ({ ...row, rank: row?.rank ?? i + 1 }))
  } catch (e) {
    if (seq !== boardSeq) return
    board.value = []
    boardError.value = errText(e, '暂时无法获取榜单，请稍后重试')
  } finally {
    if (seq === boardSeq) boardLoading.value = false
  }
}

watch([period, role], loadBoard)

onMounted(() => {
  user.value = readStoredUser()
  loadMine()
  loadBoard()
})
</script>

<style scoped>
.logbook { color: var(--ink); }
h1, h2, p { margin: 0; }
.eyebrow { font-size: 11.5px; font-weight: 600; letter-spacing: 0.18em; color: var(--blue); margin: 0; }

.lb-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 28px; flex-wrap: wrap; margin-bottom: 34px; }
.lb-head h1 { font-size: clamp(30px, 3.2vw, 42px); line-height: 1.18; letter-spacing: -0.03em; font-weight: 700; margin: 12px 0 14px; }
.lb-lead { font-size: 15px; line-height: 1.85; color: var(--ink-2); max-width: 620px; }
.lb-who { display: flex; flex-direction: column; gap: 3px; padding-top: 10px; text-align: right; }
.lb-who span { font-size: 12px; color: var(--ink-3); }
.lb-who strong { font-size: 15px; font-weight: 600; color: var(--ink); }

.stat-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; margin-bottom: 22px; }
.stat-card {
  background: rgba(250, 251, 253, 0.86);
  border: 1px solid var(--line);
  border-radius: 22px;
  padding: 24px 26px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-height: 150px;
}
.stat-label { font-size: 12.5px; color: var(--ink-3); letter-spacing: 0.01em; }
.stat-value { font-size: clamp(32px, 3.6vw, 44px); font-weight: 650; letter-spacing: -0.035em; line-height: 1.15; color: var(--ink); font-variant-numeric: tabular-nums; }
.stat-value small { font-size: 13px; font-weight: 500; letter-spacing: 0; color: var(--ink-3); margin-left: 6px; }
.stat-sub { font-size: 12.5px; color: var(--ink-3); line-height: 1.6; margin-top: auto; padding-top: 10px; }

.legacy {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 30px;
  align-items: center;
  padding: 24px 28px;
  border: 1px solid var(--line);
  border-radius: 22px;
  background: rgba(255, 255, 255, 0.72);
  margin-bottom: 10px;
}
.legacy-copy h2 { font-size: 21px; font-weight: 650; letter-spacing: -0.02em; margin: 8px 0 8px; }
.legacy-copy p:not(.eyebrow) { font-size: 13px; line-height: 1.8; color: var(--ink-3); max-width: 440px; }
.legacy-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.legacy-item { padding: 14px 18px; border-radius: 16px; background: rgba(250, 251, 253, 0.9); border: 1px solid var(--line); display: flex; flex-direction: column; gap: 4px; }
.legacy-item span { font-size: 12px; color: var(--ink-3); }
.legacy-item strong { font-size: 19px; font-weight: 600; letter-spacing: -0.02em; color: var(--ink); line-height: 1.35; }
.legacy-item small { font-size: 11.5px; color: var(--ink-3); }
.legacy-empty { font-size: 12.5px; color: var(--ink-3); margin: 10px 2px 0; }

.lb-grid { display: grid; grid-template-columns: minmax(0, 1.32fr) minmax(0, 0.68fr); gap: 22px; margin-top: 26px; align-items: start; }
.panel {
  background: rgba(255, 255, 255, 0.78);
  border: 1px solid var(--line);
  border-radius: 24px;
  padding: 26px 28px;
  box-shadow: var(--shadow-soft);
  -webkit-backdrop-filter: blur(20px) saturate(140%);
  backdrop-filter: blur(20px) saturate(140%);
}
.panel-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 14px; }
.panel-head h2 { font-size: 20px; font-weight: 650; letter-spacing: -0.02em; margin: 0 0 7px; }
.panel-head p { font-size: 13px; line-height: 1.7; color: var(--ink-3); max-width: 460px; }
.board-panel .eyebrow { display: block; margin-bottom: 8px; }

.text-btn {
  flex: none;
  background: none;
  border: 1px solid var(--line);
  border-radius: 999px;
  padding: 6px 14px;
  font-family: inherit;
  font-size: 12.5px;
  color: var(--ink-2);
  cursor: pointer;
  transition: border-color 0.2s ease, color 0.2s ease;
}
.text-btn:hover:not(:disabled) { border-color: rgba(0, 113, 227, 0.34); color: var(--blue); }
.text-btn:disabled { opacity: 0.55; cursor: default; }
.text-btn:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }

.notice { padding: 13px 16px; border-radius: 14px; font-size: 13px; line-height: 1.7; margin-bottom: 14px; }
.notice strong { display: block; font-weight: 600; }
.notice p { margin-top: 2px; }
.notice--error { background: var(--danger-bg); border: 1px solid rgba(179, 38, 30, 0.16); color: var(--danger); }
.notice--error p { color: var(--ink-2); }
.mini-btn {
  margin-top: 8px;
  border: 1px solid var(--line-strong);
  background: #fff;
  border-radius: 999px;
  padding: 5px 14px;
  font-family: inherit;
  font-size: 12.5px;
  color: var(--ink);
  cursor: pointer;
}
.mini-btn:hover { border-color: rgba(0, 113, 227, 0.34); color: var(--blue); }

.empty { display: flex; flex-direction: column; align-items: center; text-align: center; padding: 40px 16px 34px; }
.empty-mark {
  width: 52px;
  height: 52px;
  border-radius: 17px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: var(--blue-soft);
  color: var(--blue);
  margin-bottom: 16px;
}
.empty strong { font-size: 16px; font-weight: 600; color: var(--ink); }
.empty p { font-size: 13.5px; line-height: 1.8; color: var(--ink-2); max-width: 360px; margin: 7px 0 16px; }
.empty--small { padding: 28px 8px 18px; }
.empty--small strong { font-size: 14.5px; }
.empty--small p { font-size: 12.5px; margin-bottom: 0; }
.link-arrow { font-size: 13.5px; color: var(--blue); font-weight: 500; text-decoration: none; }
.link-arrow:hover { text-decoration: underline; }

.session-list { list-style: none; margin: 0; padding: 0; }
.session-row {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: 14px;
  align-items: flex-start;
  padding: 16px 2px;
  border-top: 1px solid var(--line);
}
.role-chip {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 52px;
  height: 28px;
  padding: 0 9px;
  border-radius: 9px;
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
}
.role-chip--pilot { color: #145da0; background: rgba(0, 113, 227, 0.08); }
.role-chip--atc { color: #8a5200; background: rgba(255, 159, 10, 0.12); }
.session-title { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; }
.session-title strong { font-size: 15px; font-weight: 600; color: var(--ink); }
.session-seat { font-size: 12px; color: var(--ink-3); background: rgba(20, 28, 40, 0.045); padding: 1px 7px; border-radius: 6px; }
.tag { font-size: 11.5px; padding: 2px 8px; border-radius: 7px; white-space: nowrap; line-height: 1.5; }
.tag--warn { color: var(--warn); background: var(--warn-bg); }
.tag--invalid { color: var(--danger); background: var(--danger-bg); }
.session-time { font-size: 12.5px; color: var(--ink-3); line-height: 1.7; margin-top: 5px; font-variant-numeric: tabular-nums; }
.time-arrow { margin: 0 6px; color: var(--ink-3); }
.session-reason { font-size: 12.5px; color: var(--danger); margin-top: 5px; line-height: 1.65; }
.session-dur { text-align: right; display: flex; flex-direction: column; gap: 4px; align-items: flex-end; }
.session-dur strong { font-size: 14px; font-weight: 600; color: var(--ink); white-space: nowrap; font-variant-numeric: tabular-nums; }
.session-dur span { font-size: 11.5px; color: var(--ink-3); white-space: nowrap; }

.more-btn {
  margin-top: 10px;
  width: 100%;
  padding: 10px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: rgba(250, 251, 253, 0.7);
  color: var(--ink-2);
  font-family: inherit;
  font-size: 13px;
  cursor: pointer;
}
.more-btn:hover { border-color: rgba(0, 113, 227, 0.3); color: var(--blue); }

.skeleton-list { padding-top: 4px; }
.skeleton-row { display: flex; gap: 14px; align-items: flex-start; padding: 18px 2px; border-top: 1px solid var(--line); }
.sk { display: block; border-radius: 8px; background: rgba(20, 28, 40, 0.065); animation: sk 1.4s ease-in-out infinite alternate; }
.sk--chip { width: 52px; height: 28px; flex: none; border-radius: 9px; }
.sk-lines { flex: 1; display: flex; flex-direction: column; gap: 8px; }
.sk--line { height: 12px; width: 42%; }
.sk--short { width: 62%; height: 10px; opacity: 0.7; }
.sk--dur { width: 72px; height: 14px; flex: none; }
@keyframes sk { from { opacity: 0.45; } to { opacity: 0.95; } }

.board-loading { display: flex; align-items: center; gap: 9px; font-size: 13px; color: var(--ink-3); padding: 22px 2px; }
.spinner { width: 16px; height: 16px; border-radius: 50%; border: 2px solid rgba(0, 113, 227, 0.16); border-top-color: var(--blue); animation: spin 0.8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

.seg { display: inline-flex; padding: 3px; border-radius: 999px; background: rgba(20, 28, 40, 0.045); gap: 2px; margin: 0 6px 8px 0; }
.seg-btn {
  border: none;
  background: transparent;
  border-radius: 999px;
  padding: 6px 14px;
  font-family: inherit;
  font-size: 12.5px;
  color: var(--ink-2);
  cursor: pointer;
  transition: background-color 0.2s ease, color 0.2s ease, box-shadow 0.2s ease;
}
.seg-btn.is-active { background: #fff; color: var(--ink); font-weight: 600; box-shadow: 0 2px 6px rgba(20, 36, 60, 0.08); }
.seg-btn:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }

.rank-list { list-style: none; margin: 10px 0 0; padding: 0; }
.rank-row { display: flex; align-items: center; gap: 12px; padding: 11px 0; border-top: 1px solid var(--line); }
.rank-no {
  flex: none;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-3);
  background: rgba(20, 28, 40, 0.04);
  font-variant-numeric: tabular-nums;
}
.rank-no--top { color: var(--blue); background: var(--blue-soft); }
.rank-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.rank-main strong { font-size: 13.5px; font-weight: 600; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rank-main span { font-size: 11.5px; color: var(--ink-3); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rank-min { flex: none; font-size: 12.5px; font-weight: 600; color: var(--ink); text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
.board-foot { font-size: 11.5px; line-height: 1.7; color: var(--ink-3); margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--line); }

@media (max-width: 1020px) {
  .lb-grid { grid-template-columns: 1fr; }
  .board-panel { order: -1; }
}
@media (max-width: 760px) {
  .stat-grid { grid-template-columns: 1fr; gap: 10px; }
  .stat-card { min-height: 0; padding: 18px 20px; }
  .stat-value { font-size: 32px; }
  .legacy { grid-template-columns: 1fr; gap: 16px; padding: 20px; }
  .legacy-grid { grid-template-columns: 1fr 1fr; }
  .panel { padding: 20px 18px; border-radius: 20px; }
  .session-row { grid-template-columns: auto minmax(0, 1fr); }
  .session-dur { grid-column: 2; flex-direction: row; align-items: baseline; justify-content: space-between; text-align: left; gap: 10px; margin-top: -2px; }
  .lb-who { text-align: left; padding-top: 0; }
}
@media (max-width: 440px) {
  .legacy-grid { grid-template-columns: 1fr; }
}
@media (prefers-reduced-motion: reduce) {
  .sk, .spinner { animation: none; }
}
</style>
