<template>
  <GrowthCanvas>
    <div class="events">
      <header class="ev-head">
        <div>
          <p class="eyebrow">EVENTS 2.0</p>
          <h1>活动中心 <span class="ev-head__ver">2.0</span></h1>
          <p class="ev-lead">
            报名、席位与飞行计划预填，在一个页面完成。活动结束后，系统会按有效会话时长自动判定到场并发放积分。
          </p>
        </div>
        <div class="ev-head__ops">
          <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="loading" @click="loadEvents()">
            {{ loading ? '刷新中…' : '刷新活动' }}
          </button>
          <router-link to="/logbook" class="g-btn g-btn--ghost g-btn--sm">我的飞行履历</router-link>
        </div>
      </header>

      <!-- 未登录引导 -->
      <div v-if="!loggedIn" class="login-banner">
        <div>
          <strong>登录后即可报名活动</strong>
          <p>登录后可报名飞行员或管制员席位、查看和取消我的报名，并预填 CWLink2 飞行计划。</p>
        </div>
        <div class="login-banner__ops">
          <router-link :to="loginTo" class="g-btn g-btn--primary g-btn--sm">登录</router-link>
          <router-link :to="registerTo" class="g-btn g-btn--ghost g-btn--sm">注册账号</router-link>
        </div>
      </div>

      <div v-if="flash" class="notice" :class="flash.tone === 'ok' ? 'notice--ok' : 'notice--error'" role="status">
        <div>
          <strong>{{ flash.tone === 'ok' ? '操作成功' : '操作未完成' }}</strong>
          <p>{{ flash.text }}</p>
        </div>
        <button type="button" class="notice-close" aria-label="关闭提示" @click="flash = null">×</button>
      </div>

      <!-- 我的报名 -->
      <section v-if="loggedIn" class="my-regs" aria-labelledby="my-regs-title">
        <header class="my-regs__head">
          <h2 id="my-regs-title">我的报名</h2>
          <span class="my-regs__count">{{ myEvents.length }} 场</span>
        </header>

        <div v-if="myEvents.length" class="my-reg-list">
          <div v-for="ev in myEvents" :key="ev.id" class="my-reg">
            <div class="my-reg__main">
              <strong>{{ ev.title || '未命名活动' }}</strong>
              <p class="my-reg__meta">
                {{ typeLabel(ev.myRegistration.type) }}
                <span v-if="ev.myRegistration.callsign"> · 呼号 {{ ev.myRegistration.callsign }}</span>
                <span v-if="ev.myRegistration.position"> · 席位 {{ ev.myRegistration.position }}</span>
                <span v-if="ev.myRegistration.aircraft"> · {{ ev.myRegistration.aircraft }}</span>
              </p>
              <p class="my-reg__sub">
                {{ evWhen(ev) }}
                <span v-if="attendanceText(ev)"> · {{ attendanceText(ev) }}</span>
              </p>
            </div>
            <div class="my-reg__ops">
              <template v-if="cancelConfirmId === ev.id">
                <span class="confirm-label">确认取消？</span>
                <button type="button" class="g-btn g-btn--danger g-btn--sm" :disabled="cancellingId === ev.id" @click="cancelEvent(ev)">
                  {{ cancellingId === ev.id ? '取消中…' : '确认取消' }}
                </button>
                <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="cancellingId === ev.id" @click="cancelConfirmId = null">
                  暂不
                </button>
              </template>
              <button v-else-if="ev.canCancel !== false" type="button" class="text-btn" @click="askCancel(ev)">取消报名</button>
              <span v-else class="ops-note">当前不可取消</span>
            </div>
          </div>
        </div>
        <p v-else class="my-regs__empty">你还没有报名任何活动。在下方选择一场开放报名的活动加入吧。</p>
      </section>

      <!-- 活动列表 -->
      <section aria-labelledby="events-title">
        <div class="list-head">
          <h2 id="events-title">近期活动</h2>
          <span v-if="!loading && !loadError && events.length" class="list-count">共 {{ events.length }} 场</span>
        </div>

        <!-- 加载骨架 -->
        <div v-if="loading && !events.length" class="ev-skeletons" aria-hidden="true">
          <div v-for="n in 3" :key="n" class="ev-skeleton">
            <span class="sk sk--date"></span>
            <div class="sk-lines">
              <span class="sk sk--line sk--w60"></span>
              <span class="sk sk--line sk--w35"></span>
              <span class="sk sk--line sk--w75"></span>
            </div>
          </div>
        </div>

        <!-- 加载失败 -->
        <div v-else-if="loadError && !events.length" class="state-card">
          <span class="state-mark state-mark--danger" aria-hidden="true">!</span>
          <h3>暂时无法获取活动</h3>
          <p role="alert">{{ loadError }}</p>
          <div class="state-ops">
            <button type="button" class="g-btn g-btn--primary g-btn--sm" :disabled="loading" @click="loadEvents()">重新加载</button>
            <router-link to="/events" class="g-btn g-btn--ghost g-btn--sm">前往飞行活动页</router-link>
          </div>
        </div>

        <!-- 空态 -->
        <div v-else-if="!events.length" class="state-card">
          <span class="state-mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
              <rect x="3" y="5" width="18" height="16" rx="3" />
              <path d="M8 3v4M16 3v4M3 10h18" />
            </svg>
          </span>
          <h3>暂无活动安排</h3>
          <p>新的连飞活动正在筹备中。你可以稍后再来看看，或先到飞行活动页浏览往期活动。</p>
          <div class="state-ops">
            <button type="button" class="g-btn g-btn--primary g-btn--sm" :disabled="loading" @click="loadEvents()">刷新看看</button>
            <router-link to="/events" class="g-btn g-btn--ghost g-btn--sm">浏览飞行活动</router-link>
          </div>
        </div>

        <template v-else>
          <div v-if="loadError" class="notice notice--error" role="alert">
            <div><strong>活动列表可能不是最新</strong><p>{{ loadError }}</p></div>
            <button type="button" class="mini-copy" @click="loadEvents()">重试</button>
          </div>

          <div class="ev-list">
            <article v-for="ev in orderedEvents" :key="ev.id" class="ev-card">
              <div class="ev-main">
                <div class="ev-date" aria-hidden="true">
                  <strong class="ev-date__day">{{ whenParts(ev).day }}</strong>
                  <span class="ev-date__month">{{ whenParts(ev).month }}</span>
                  <span class="ev-date__clock">{{ whenParts(ev).clock }}</span>
                </div>

                <div class="ev-content">
                  <div class="ev-title-row">
                    <h3>{{ ev.title || '未命名活动' }}</h3>
                    <span class="life" :class="`life--${lifecycleMeta(ev.lifecycle).tone}`">{{ lifecycleMeta(ev.lifecycle).label }}</span>
                  </div>

                  <p class="ev-route">
                    <span class="ev-route__ap">{{ ev.dep || '—' }}</span>
                    <span class="ev-route__arrow" aria-hidden="true">→</span>
                    <span class="ev-route__ap">{{ ev.arr || '—' }}</span>
                    <span v-if="ev.route" class="ev-route__txt">{{ ev.route }}</span>
                  </p>

                  <div class="ev-meta">
                    <span>{{ evWhen(ev) }}</span>
                    <span>飞行员报名 {{ ev.pilotCount ?? 0 }}</span>
                    <span>管制员报名 {{ ev.controllerCount ?? 0 }}</span>
                    <span v-if="occupancySummary(ev)">席位 {{ occupancySummary(ev) }}</span>
                    <span v-if="pointsReward(ev) != null" class="ev-meta__accent">奖励 {{ pointsReward(ev) }} 积分</span>
                  </div>

                  <p v-if="ev.desc" class="ev-desc">{{ ev.desc }}</p>

                  <!-- 席位占用 -->
                  <div v-if="ev.seats.length" class="seat-area" aria-label="席位占用">
                    <div class="seat-grid">
                      <div v-for="seat in ev.seats" :key="seat.id ?? seat.position" class="seat-chip">
                        <div class="seat-top">
                          <span class="seat-pos">{{ seat.position || '席位' }}</span>
                          <span class="seat-role">{{ roleLabel(seat.role) }}</span>
                          <span class="seat-num">{{ seatTaken(ev, seat) }}/{{ seatCapacity(ev, seat) ?? '—' }}</span>
                        </div>
                        <div v-if="seatCapacity(ev, seat)" class="seat-bar" aria-hidden="true">
                          <span
                            :class="{ 'is-full': seatTaken(ev, seat) >= seatCapacity(ev, seat) }"
                            :style="{ width: seatPct(ev, seat) + '%' }"
                          ></span>
                        </div>
                        <p v-if="seatRequirement(seat)" class="seat-req">{{ seatRequirement(seat) }}</p>
                      </div>
                    </div>
                  </div>

                  <!-- 我的报名状态 -->
                  <p v-if="myReg(ev)" class="ev-mine">
                    <span class="ev-mine__dot" aria-hidden="true"></span>
                    已报名：{{ typeLabel(myReg(ev).type) }} · {{ myReg(ev).callsign || '—' }}
                    <template v-if="myReg(ev).position"> · {{ myReg(ev).position }}</template>
                  </p>

                  <!-- 不可报名原因 -->
                  <p v-if="disabledReason(ev)" class="ev-reason">{{ disabledReason(ev) }}</p>
                </div>
              </div>

              <div class="ev-actions">
                <div class="ev-actions__left">
                  <template v-if="ev.lifecycle === 'registration_open'">
                    <button v-if="loggedIn && !myReg(ev)" type="button" class="g-btn g-btn--primary g-btn--sm" @click="openJoin(ev)">
                      报名参加
                    </button>
                    <router-link v-else-if="!loggedIn" :to="loginTo" class="g-btn g-btn--primary g-btn--sm">登录后报名</router-link>
                    <span v-else class="hint-ok">你已报名本场活动</span>
                  </template>
                  <button
                    v-if="loggedIn"
                    type="button"
                    class="g-btn g-btn--ghost g-btn--sm"
                    :aria-expanded="prefillOpenId === ev.id ? 'true' : 'false'"
                    @click="togglePrefill(ev)"
                  >
                    {{ prefillOpenId === ev.id ? '收起预填' : '预填飞行计划' }}
                  </button>
                  <router-link v-else :to="loginTo" class="g-btn g-btn--ghost g-btn--sm">登录后预填</router-link>
                  <router-link v-if="ev.lifecycle === 'legacy'" to="/events" class="g-btn g-btn--ghost g-btn--sm">前往飞行活动页</router-link>
                </div>
                <span class="ev-actions__note">到场由有效会话时长自动判定，无需签到。</span>
              </div>

              <!-- 报名表单 -->
              <div v-if="joinEventId === ev.id" class="expand">
                <div class="expand-head">
                  <div>
                    <p class="eyebrow">REGISTRATION</p>
                    <h4>报名「{{ ev.title || '本场活动' }}」</h4>
                  </div>
                  <button type="button" class="close-x" aria-label="关闭报名表单" @click="closeJoin">×</button>
                </div>
                <p class="expand-lead">请使用连飞时会使用的呼号。报名信息仅用于本场活动编排与到场判定。</p>

                <div class="type-tabs" role="radiogroup" aria-label="报名身份">
                  <button
                    type="button"
                    role="radio"
                    class="type-card"
                    :class="{ 'is-active': joinForm.type === 'pilot' }"
                    :aria-checked="joinForm.type === 'pilot' ? 'true' : 'false'"
                    @click="setJoinType('pilot')"
                  >
                    <strong>飞行员</strong>
                    <span>以机组身份参加，需填写呼号与机型。</span>
                  </button>
                  <button
                    type="button"
                    role="radio"
                    class="type-card"
                    :class="{ 'is-active': joinForm.type === 'controller' }"
                    :aria-checked="joinForm.type === 'controller' ? 'true' : 'false'"
                    :disabled="!canJoinAsController(ev)"
                    @click="setJoinType('controller')"
                  >
                    <strong>管制员</strong>
                    <span>{{ canJoinAsController(ev) ? '选择本场管制席位，系统校验容量与资格。' : '本场未配置管制席位。' }}</span>
                  </button>
                </div>

                <div class="form-grid">
                  <label class="field">
                    <span class="field-label">呼号 <em>*</em></span>
                    <input v-model.trim="joinForm.callsign" class="g-input" type="text" maxlength="24" autocomplete="off" placeholder="如 CES1234">
                  </label>
                  <label v-if="joinForm.type === 'pilot'" class="field">
                    <span class="field-label">航空器机型 <em>*</em></span>
                    <input v-model.trim="joinForm.aircraft" class="g-input" type="text" maxlength="24" autocomplete="off" placeholder="如 A320 / B738">
                  </label>
                  <label v-else class="field">
                    <span class="field-label">管制席位 <em>*</em></span>
                    <select v-if="controllerSeats(ev).length" v-model="joinForm.position" class="g-input">
                      <option value="" disabled>请选择席位</option>
                      <option
                        v-for="seat in controllerSeats(ev)"
                        :key="seat.id ?? seat.position"
                        :value="seat.position"
                        :disabled="isSeatFull(ev, seat)"
                      >
                        {{ seat.position }}{{ isSeatFull(ev, seat) ? '（已满）' : `（${seatTaken(ev, seat)}/${seatCapacity(ev, seat) ?? '—'}）` }}
                      </option>
                    </select>
                    <input v-else v-model.trim="joinForm.position" class="g-input" type="text" maxlength="32" autocomplete="off" placeholder="如 TWR / ZBAA_TWR">
                  </label>
                </div>

                <p v-if="joinForm.type === 'controller'" class="form-hint">
                  管制报名会在提交时校验席位容量、等级与所需资格；未通过时会在下方给出具体原因。
                </p>

                <div v-if="joinError" class="notice notice--error" role="alert">
                  <div>
                    <strong>报名未成功</strong>
                    <p>{{ joinError }}</p>
                    <router-link v-if="onboardingHint" to="/start" class="inline-link">先完成首连规则入门 →</router-link>
                  </div>
                </div>

                <div class="form-actions">
                  <button type="button" class="g-btn g-btn--primary" :disabled="joinSubmitting" @click="submitJoin(ev)">
                    {{ joinSubmitting ? '正在提交报名…' : '提交报名' }}
                  </button>
                  <button type="button" class="g-btn g-btn--ghost" :disabled="joinSubmitting" @click="closeJoin">取消</button>
                </div>
              </div>

              <!-- 预填飞行计划 -->
              <div v-if="prefillOpenId === ev.id" class="expand">
                <div class="expand-head">
                  <div>
                    <p class="eyebrow">FLIGHT PLAN PREFILL</p>
                    <h4>飞行计划预填</h4>
                  </div>
                  <button type="button" class="close-x" aria-label="关闭预填面板" @click="closePrefill">×</button>
                </div>

                <div v-if="prefillLoadingId === ev.id" class="loading-line" aria-live="polite">
                  <span class="spinner" aria-hidden="true"></span>正在读取你的最新飞行计划…
                </div>

                <div v-else-if="prefillError" class="notice notice--error" role="alert">
                  <div>
                    <strong>预填未成功</strong>
                    <p>{{ prefillError }}</p>
                    <button type="button" class="mini-copy" @click="togglePrefill(ev, true)">重试</button>
                  </div>
                </div>

                <template v-else-if="prefillData">
                  <p class="expand-lead">
                    已生成预填摘要。可以复制摘要或 CWLink2 deep link，在客户端中打开并导入为飞行计划；导入后仍可在客户端内修改。
                  </p>
                  <dl v-if="prefillRows.length" class="prefill-grid">
                    <div v-for="row in prefillRows" :key="row.label" class="prefill-item" :class="{ 'prefill-item--wide': row.wide }">
                      <dt>{{ row.label }}</dt>
                      <dd>{{ row.value }}</dd>
                    </div>
                  </dl>
                  <p v-else class="form-hint">本场活动暂无可预填的飞行计划字段。</p>

                  <div class="deep-link">
                    <span class="deep-link__label">CWLink2 Deep Link</span>
                    <code class="deep-link__code">{{ prefillData.cwlink2_deeplink || '未生成 deep link' }}</code>
                    <div class="inline-actions">
                      <button type="button" class="mini-copy" :disabled="!prefillData.cwlink2_deeplink" @click="copyDeepLink">
                        {{ copiedKind === 'link' ? '已复制 ✓' : '复制 deep link' }}
                      </button>
                      <button type="button" class="mini-copy" @click="copySummary">
                        {{ copiedKind === 'summary' ? '已复制摘要 ✓' : '复制预填摘要' }}
                      </button>
                      <a v-if="deepLinkSafe" :href="prefillData.cwlink2_deeplink" class="mini-copy mini-copy--link">在 CWLink2 中打开</a>
                    </div>
                  </div>
                  <p class="form-hint">
                    {{ prefillData.source === 'mine' ? '来源：你的最新飞行计划' : '来源：本场活动信息' }}
                    <template v-if="prefillData.shareId"> · 分享 ID {{ prefillData.shareId }}</template>
                  </p>
                </template>
              </div>
            </article>
          </div>
        </template>
      </section>
    </div>
  </GrowthCanvas>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import GrowthCanvas from '@/components/growth/GrowthCanvas.vue'
import { growthApi } from '@/api'
import {
  copyText,
  dataOf,
  errText,
  eventWhen as evWhen,
  fmtClock,
  isLoggedIn,
  lifecycleMeta,
  listOf,
  parseTime,
  qualificationLabel,
  readStoredUser,
  roleLabel
} from './_shared'

const loggedIn = ref(false)
const user = ref(null)
const events = ref([])
const loading = ref(true)
const loadError = ref('')

const flash = ref(null)
let flashTimer = null

const joinEventId = ref(null)
const joinForm = ref({ type: 'pilot', callsign: '', aircraft: '', position: '' })
const joinError = ref('')
const joinSubmitting = ref(false)

const cancelConfirmId = ref(null)
const cancellingId = ref(null)

const prefillOpenId = ref(null)
const prefillLoadingId = ref(null)
const prefillError = ref('')
const prefillData = ref(null)
const copiedKind = ref('')
let copyTimer = null

const loginTo = computed(() => ({ path: '/login', query: { redirect: '/events-v2' } }))
const registerTo = computed(() => ({ path: '/register', query: { redirect: '/events-v2' } }))

const myEvents = computed(() => events.value.filter((ev) => !!ev.myRegistration))
const orderedEvents = computed(() => {
  const weight = { registration_open: 0, live: 1, published: 2, registration_closed: 3, draft: 4, completed: 5, cancelled: 6, legacy: 7 }
  return events.value.slice().sort((a, b) => {
    const wa = weight[a.lifecycle] ?? 9
    const wb = weight[b.lifecycle] ?? 9
    if (wa !== wb) return wa - wb
    const ta = parseTime(a.windowStartAt || a.date || '')?.getTime() ?? 0
    const tb = parseTime(b.windowStartAt || b.date || '')?.getTime() ?? 0
    return ta - tb
  })
})

const onboardingHint = computed(() => /首连|规则入门|onboarding/i.test(joinError.value || ''))
const deepLinkSafe = computed(() => {
  const link = prefillData.value?.cwlink2_deeplink
  return typeof link === 'string' && /^cwlink2:\/\//i.test(link)
})

function num(value) {
  if (value == null || value === '') return null
  const n = Number(value)
  return Number.isFinite(n) ? n : null
}

function normalizeEvent(raw) {
  const s = raw && typeof raw.settings === 'object' && raw.settings ? raw.settings : {}
  const flowKeys = ['lifecycle', 'templateId', 'registrationOpenAt', 'registrationCloseAt', 'windowStartAt', 'windowEndAt', 'attendanceMinMinutes', 'pointsReward', 'qualificationRequired', 'autoSettle', 'settledAt']
  const out = {
    ...raw,
    seats: Array.isArray(raw?.seats) ? raw.seats : [],
    occupancy: Array.isArray(raw?.occupancy) ? raw.occupancy : []
  }
  for (const key of flowKeys) out[key] = raw?.[key] ?? s[key] ?? null
  out.lifecycle = out.lifecycle || 'legacy'
  out.settings = { ...s, ...Object.fromEntries(flowKeys.map((k) => [k, out[k]])) }
  out.pilotCount = num(raw?.pilotCount) ?? 0
  out.controllerCount = num(raw?.controllerCount) ?? 0
  out.myRegistration = null
  out.myAttendance = null
  out.canCancel = false
  return out
}

/* ---------- 日期与席位辅助 ---------- */
function whenParts(ev) {
  if (ev.windowStartAt) {
    const d = parseTime(ev.windowStartAt)
    if (d) {
      return {
        day: String(d.getDate()).padStart(2, '0'),
        month: `${d.getMonth() + 1}月`,
        clock: fmtClock(ev.windowStartAt)
      }
    }
  }
  const m = String(ev.date || '').match(/^(\d{4})-(\d{2})-(\d{2})/)
  const time = String(ev.time || '').slice(0, 5)
  if (m) return { day: m[3], month: `${Number(m[2])}月`, clock: time || '--:--' }
  return { day: '--', month: '待定', clock: time || '' }
}

function typeLabel(type) {
  return type === 'controller' ? '管制员' : type === 'pilot' ? '飞行员' : type || '—'
}

function pointsReward(ev) {
  const n = num(ev.pointsReward)
  return n != null && n > 0 ? n : null
}

function occupancyOf(ev, seat) {
  const occ = (ev.occupancy || []).find(
    (o) => (seat.id != null && o && String(o.seatId) === String(seat.id)) || (o && seat.position && o.position === seat.position)
  )
  return occ || null
}

function seatTaken(ev, seat) {
  const occ = occupancyOf(ev, seat)
  const n = num(occ?.taken) ?? num(seat?.taken) ?? num(seat?.used)
  return n != null ? Math.max(0, n) : 0
}

function seatCapacity(ev, seat) {
  const occ = occupancyOf(ev, seat)
  const n = num(occ?.capacity) ?? num(seat?.capacity)
  return n != null && n > 0 ? n : null
}

function seatPct(ev, seat) {
  const cap = seatCapacity(ev, seat)
  if (!cap) return 0
  return Math.min(100, Math.round((seatTaken(ev, seat) / cap) * 100))
}

function isSeatFull(ev, seat) {
  const cap = seatCapacity(ev, seat)
  return cap != null && seatTaken(ev, seat) >= cap
}

function seatRequirement(seat) {
  if (!seat) return ''
  const parts = []
  if (seat.minRating != null) parts.push(`等级 ≥ ${seat.minRating}`)
  if (seat.minFsdLevel != null) parts.push(`FSD ≥ ${seat.minFsdLevel}`)
  if (seat.requiredQualification) parts.push(qualificationLabel(seat.requiredQualification))
  return parts.join(' · ')
}

function occupancySummary(ev) {
  if (!ev.seats.length) return ''
  let taken = 0
  let cap = 0
  for (const seat of ev.seats) {
    taken += seatTaken(ev, seat)
    cap += seatCapacity(ev, seat) || 0
  }
  return cap > 0 ? `${taken}/${cap}` : ''
}

function controllerSeats(ev) {
  return (ev.seats || []).filter((s) => String(s.role || '').toLowerCase() !== 'pilot')
}

function canJoinAsController(ev) {
  return !ev.seats.length || controllerSeats(ev).length > 0
}

function myReg(ev) {
  return ev?.myRegistration || null
}

function attendanceText(ev) {
  const att = ev?.myAttendance
  if (!att) return ''
  if (att.eligible) return `到场有效${att.minutes != null ? ` · ${att.minutes} 分钟` : ''}`
  if (att.minutes != null) return `到场时长 ${att.minutes} 分钟，未达有效标准`
  return '暂无到场记录'
}

function disabledReason(ev) {
  switch (ev.lifecycle) {
    case 'registration_open':
      return ''
    case 'draft':
      return '活动尚未发布，暂时无法报名。'
    case 'published':
      return '活动已发布，报名通道尚未开放。'
    case 'registration_closed':
      return '报名已截止，感谢关注。'
    case 'live':
      return '活动正在进行中，报名通道已关闭。'
    case 'completed':
      return '活动已结束，到场与积分结果由系统结算。'
    case 'cancelled':
      return '活动已取消。'
    case 'legacy':
      return '旧版活动未启用 2.0 在线报名，请前往飞行活动页查看与报名。'
    default:
      return '当前活动状态暂不支持在线报名。'
  }
}

/* ---------- 加载与“我的报名” ---------- */
async function attachMy(list) {
  if (!loggedIn.value || !list.length) return
  const results = await Promise.allSettled(list.map((ev) => growthApi.eventMe(ev.id)))
  results.forEach((res, i) => {
    if (res.status !== 'fulfilled') return
    const info = dataOf(res.value) || {}
    const ev = list[i]
    if (!ev) return
    const reg = info.registration || null
    const cancelled = reg && ['cancelled', 'rejected'].includes(String(reg.status || '').toLowerCase())
    ev.myRegistration = reg && !cancelled ? reg : null
    ev.myAttendance = info.attendance || null
    ev.canCancel = info.canCancel != null ? !!info.canCancel : !!ev.myRegistration
  })
}

async function loadEvents(silent = false) {
  if (!silent) loading.value = true
  loadError.value = ''
  try {
    const r = await growthApi.events()
    const list = listOf(r, 'events').map(normalizeEvent)
    await attachMy(list)
    events.value = list
  } catch (e) {
    loadError.value = errText(e, '暂时无法获取活动，请稍后重试')
    if (!events.value.length) events.value = []
  } finally {
    loading.value = false
  }
}

function setFlash(tone, text) {
  flash.value = { tone, text }
  if (flashTimer) clearTimeout(flashTimer)
  flashTimer = setTimeout(() => { flash.value = null }, 6000)
}

async function cancelEvent(ev) {
  if (cancellingId.value) return
  cancellingId.value = ev.id
  try {
    await growthApi.eventCancel(ev.id)
    ev.myRegistration = null
    ev.canCancel = false
    cancelConfirmId.value = null
    setFlash('ok', `已取消「${ev.title || '活动'}」的报名。名额已释放，可在报名开放期间重新报名。`)
    await loadEvents(true)
  } catch (e) {
    cancelConfirmId.value = null
    setFlash('error', errText(e, '取消报名失败，请稍后重试'))
  } finally {
    cancellingId.value = null
  }
}

function askCancel(ev) {
  cancelConfirmId.value = cancelConfirmId.value === ev.id ? null : ev.id
}

/* ---------- 报名 ---------- */
function openJoin(ev) {
  if (joinEventId.value === ev.id) {
    joinEventId.value = null
    return
  }
  joinEventId.value = ev.id
  prefillOpenId.value = null
  cancelConfirmId.value = null
  joinError.value = ''
  const u = user.value || {}
  joinForm.value = {
    type: 'pilot',
    callsign: u.callsign || u.username || '',
    aircraft: '',
    position: ''
  }
}

function closeJoin() {
  if (joinSubmitting.value) return
  joinEventId.value = null
  joinError.value = ''
}

function setJoinType(type) {
  if (type === 'controller') {
    const ev = events.value.find((e) => e.id === joinEventId.value)
    if (ev && !canJoinAsController(ev)) return
  }
  joinForm.value.type = type
  joinForm.value.position = ''
  joinError.value = ''
}

async function submitJoin(ev) {
  if (joinSubmitting.value) return
  joinError.value = ''
  const f = joinForm.value
  const callsign = String(f.callsign || '').trim()
  const aircraft = String(f.aircraft || '').trim()
  const position = String(f.position || '').trim()
  if (!callsign) {
    joinError.value = '请填写呼号。'
    return
  }
  if (f.type === 'pilot' && !aircraft) {
    joinError.value = '请填写航空器机型，例如 A320 / B738。'
    return
  }
  if (f.type === 'controller' && !position) {
    joinError.value = '请选择或填写管制席位。'
    return
  }
  joinSubmitting.value = true
  try {
    const payload = {
      type: f.type,
      callsign,
      aircraft: f.type === 'pilot' ? aircraft : '',
      position: f.type === 'controller' ? position : ''
    }
    const r = await growthApi.eventJoin(ev.id, payload)
    const data = dataOf(r) || {}
    const reg = data.registration || null
    if (reg) {
      ev.myRegistration = reg
      ev.canCancel = true
    }
    joinEventId.value = null
    setFlash('ok', `报名成功：${typeLabel(f.type)} · ${callsign}${position ? ` · ${position}` : ''}。请留意活动时间，按时连飞。`)
    await loadEvents(true)
  } catch (e) {
    joinError.value = errText(e, '报名失败，请稍后重试')
  } finally {
    joinSubmitting.value = false
  }
}

/* ---------- 预填 ---------- */
let prefillSeq = 0

async function togglePrefill(ev, force = false) {
  if (!loggedIn.value) return
  if (!force && prefillOpenId.value === ev.id) {
    closePrefill()
    return
  }
  const seq = ++prefillSeq
  joinEventId.value = null
  cancelConfirmId.value = null
  prefillOpenId.value = ev.id
  prefillLoadingId.value = ev.id
  prefillError.value = ''
  prefillData.value = null
  copiedKind.value = ''
  try {
    const r = await growthApi.eventPrefill(ev.id)
    if (seq !== prefillSeq) return
    prefillData.value = dataOf(r) || {}
  } catch (e) {
    if (seq !== prefillSeq) return
    prefillError.value = errText(e, '预填失败，请稍后重试')
  } finally {
    if (seq === prefillSeq) prefillLoadingId.value = null
  }
}

function closePrefill() {
  prefillSeq += 1
  prefillOpenId.value = null
  prefillLoadingId.value = null
  prefillError.value = ''
  prefillData.value = null
  copiedKind.value = ''
}

function flightTypeText(value) {
  if (!value) return ''
  const s = String(value).toUpperCase()
  if (s === 'IFR') return '仪表飞行 IFR'
  if (s === 'VFR') return '目视飞行 VFR'
  return String(value)
}

const prefillRows = computed(() => {
  const d = prefillData.value
  if (!d) return []
  const rows = []
  const add = (label, value, wide = false) => {
    if (value == null) return
    const text = String(value).trim()
    if (!text) return
    rows.push({ label, value: text, wide })
  }
  add('起飞机场', d.dep)
  add('到达机场', d.arr)
  add('航空器', d.aircraft)
  add('飞行类型', flightTypeText(d.flightType))
  add('巡航高度', d.cruiseAlt)
  add('巡航速度', d.cruiseSpeed)
  add('备降机场', d.alternate)
  add('飞行时间', d.flightTime)
  add('续航', d.endurance)
  add('航路', d.route, true)
  add('备注', d.remarks, true)
  return rows
})

function markCopied(kind) {
  copiedKind.value = kind
  if (copyTimer) clearTimeout(copyTimer)
  copyTimer = setTimeout(() => { copiedKind.value = '' }, 2400)
}

async function copyDeepLink() {
  const link = prefillData.value?.cwlink2_deeplink
  if (!link) return
  const ok = await copyText(link)
  if (ok) markCopied('link')
}

async function copySummary() {
  const d = prefillData.value
  if (!d) return
  const lines = prefillRows.value.map((row) => `${row.label}：${row.value}`)
  if (d.cwlink2_deeplink) lines.push(`CWLink2 Deep Link：${d.cwlink2_deeplink}`)
  const ok = await copyText(lines.join('\n'))
  if (ok) markCopied('summary')
}

onMounted(() => {
  loggedIn.value = isLoggedIn()
  user.value = readStoredUser()
  loadEvents()
})

onBeforeUnmount(() => {
  if (flashTimer) clearTimeout(flashTimer)
  if (copyTimer) clearTimeout(copyTimer)
})
</script>

<style scoped>
.events { color: var(--ink); }
h1, h2, h3, h4, p { margin: 0; }
.eyebrow { font-size: 11.5px; font-weight: 600; letter-spacing: 0.18em; color: var(--blue); margin: 0; }

/* ---------- buttons ---------- */
.g-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 42px;
  padding: 9px 22px;
  border-radius: 999px;
  border: 1px solid transparent;
  font-family: inherit;
  font-size: 14px;
  font-weight: 500;
  line-height: 1.4;
  letter-spacing: -0.005em;
  cursor: pointer;
  text-decoration: none;
  white-space: nowrap;
  transition: background-color 0.22s ease, border-color 0.22s ease, color 0.22s ease, box-shadow 0.22s ease;
}
.g-btn:hover { text-decoration: none; }
.g-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.g-btn:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }
.g-btn--primary {
  background: var(--blue);
  color: #fff;
  box-shadow: 0 8px 22px rgba(0, 113, 227, 0.22), inset 0 1px 0 rgba(255, 255, 255, 0.22);
}
.g-btn--primary:hover:not(:disabled) { background: var(--blue-dark); }
.g-btn--ghost { background: rgba(255, 255, 255, 0.72); border-color: var(--line-strong); color: var(--ink); }
.g-btn--ghost:hover:not(:disabled) { border-color: rgba(0, 113, 227, 0.34); color: var(--blue); background: #fff; }
.g-btn--danger { background: var(--danger); color: #fff; }
.g-btn--danger:hover:not(:disabled) { background: #9d211b; }
.g-btn--sm { min-height: 38px; padding: 7px 16px; font-size: 13px; }

/* ---------- header ---------- */
.ev-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 24px; flex-wrap: wrap; margin-bottom: 28px; }
.ev-head h1 { font-size: clamp(30px, 3.2vw, 42px); line-height: 1.18; letter-spacing: -0.03em; font-weight: 700; margin: 12px 0 13px; }
.ev-head__ver { font-weight: 500; color: var(--ink-3); font-size: 0.6em; letter-spacing: -0.01em; margin-left: 3px; }
.ev-lead { font-size: 15px; line-height: 1.85; color: var(--ink-2); max-width: 640px; }
.ev-head__ops { display: flex; gap: 8px; flex-wrap: wrap; padding-top: 8px; }

.login-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  flex-wrap: wrap;
  padding: 18px 22px;
  border-radius: 18px;
  border: 1px solid rgba(0, 113, 227, 0.12);
  background: rgba(0, 113, 227, 0.035);
  margin-bottom: 20px;
}
.login-banner strong { display: block; font-size: 14.5px; font-weight: 600; color: var(--ink); }
.login-banner p { font-size: 12.5px; line-height: 1.7; color: var(--ink-2); margin-top: 3px; max-width: 560px; }
.login-banner__ops { display: flex; gap: 8px; flex-wrap: wrap; }

.notice {
  position: relative;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 13px 16px;
  border-radius: 14px;
  font-size: 13px;
  line-height: 1.7;
  margin-bottom: 14px;
}
.notice strong { display: block; font-weight: 600; }
.notice p { margin-top: 2px; }
.notice--ok { background: var(--ok-bg); border: 1px solid rgba(28, 122, 69, 0.16); color: var(--ok); }
.notice--ok p { color: var(--ink-2); }
.notice--error { background: var(--danger-bg); border: 1px solid rgba(179, 38, 30, 0.16); color: var(--danger); }
.notice--error p { color: var(--ink-2); }
.notice-close {
  flex: none;
  border: none;
  background: none;
  color: inherit;
  font-size: 18px;
  line-height: 1.2;
  cursor: pointer;
  padding: 0 4px;
}

/* ---------- my registrations ---------- */
.my-regs {
  background: rgba(255, 255, 255, 0.78);
  border: 1px solid var(--line);
  border-radius: 22px;
  padding: 20px 24px;
  box-shadow: var(--shadow-soft);
  margin-bottom: 26px;
}
.my-regs__head { display: flex; align-items: baseline; gap: 10px; margin-bottom: 6px; }
.my-regs__head h2 { font-size: 19px; font-weight: 650; letter-spacing: -0.02em; }
.my-regs__count { font-size: 12px; color: var(--ink-3); }
.my-regs__empty { font-size: 13px; line-height: 1.75; color: var(--ink-3); padding: 6px 0 2px; }
.my-reg-list { display: flex; flex-direction: column; }
.my-reg {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  padding: 13px 0;
  border-top: 1px solid var(--line);
}
.my-reg:first-child { border-top: none; }
.my-reg:nth-child(2) { border-top: 1px solid var(--line); }
.my-reg__main { min-width: 0; }
.my-reg__main strong { font-size: 14.5px; font-weight: 600; color: var(--ink); }
.my-reg__meta { font-size: 12.5px; color: var(--ink-2); line-height: 1.65; margin-top: 3px; }
.my-reg__sub { font-size: 12px; color: var(--ink-3); line-height: 1.65; margin-top: 2px; }
.my-reg__ops { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.confirm-label { font-size: 12.5px; color: var(--ink-3); }
.ops-note { font-size: 12px; color: var(--ink-3); }
.text-btn {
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
.text-btn:hover { border-color: rgba(0, 113, 227, 0.34); color: var(--blue); }
.text-btn:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }

.list-head { display: flex; align-items: baseline; gap: 10px; margin: 0 2px 14px; }
.list-head h2 { font-size: 21px; font-weight: 650; letter-spacing: -0.02em; }
.list-count { font-size: 12.5px; color: var(--ink-3); }

/* ---------- event cards ---------- */
.ev-list { display: flex; flex-direction: column; gap: 16px; }
.ev-card {
  background: rgba(255, 255, 255, 0.82);
  border: 1px solid var(--line);
  border-radius: 24px;
  padding: 24px 26px 18px;
  box-shadow: var(--shadow-soft);
  -webkit-backdrop-filter: blur(20px) saturate(140%);
  backdrop-filter: blur(20px) saturate(140%);
  transition: box-shadow 0.25s ease, border-color 0.25s ease;
}
.ev-card:hover { box-shadow: var(--shadow); border-color: rgba(20, 28, 40, 0.11); }
.ev-main { display: grid; grid-template-columns: 74px minmax(0, 1fr); gap: 20px; align-items: flex-start; }
.ev-date {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 1px;
  min-height: 94px;
  padding: 12px 4px 10px;
  border: 1px solid var(--line);
  border-radius: 18px;
  background: rgba(250, 251, 253, 0.92);
}
.ev-date__day { font-size: 28px; font-weight: 650; letter-spacing: -0.03em; line-height: 1.1; color: var(--ink); font-variant-numeric: tabular-nums; }
.ev-date__month { font-size: 11.5px; color: var(--ink-3); }
.ev-date__clock { font-size: 12px; color: var(--blue); margin-top: 3px; font-variant-numeric: tabular-nums; }
.ev-content { min-width: 0; }
.ev-title-row { display: flex; align-items: flex-start; flex-wrap: wrap; gap: 8px 12px; }
.ev-title-row h3 { font-size: 21px; font-weight: 650; letter-spacing: -0.02em; line-height: 1.35; }
.life { flex: none; font-size: 12px; font-weight: 500; padding: 3px 10px; border-radius: 8px; white-space: nowrap; margin-top: 3px; }
.life--success { color: var(--ok); background: var(--ok-bg); }
.life--info { color: #145da0; background: rgba(0, 113, 227, 0.08); }
.life--warn { color: var(--warn); background: var(--warn-bg); }
.life--danger { color: var(--danger); background: var(--danger-bg); }
.life--muted { color: var(--ink-3); background: rgba(20, 28, 40, 0.05); }

.ev-route { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 10px; margin-top: 12px; }
.ev-route__ap { font-weight: 600; letter-spacing: 0.02em; font-size: 15.5px; color: var(--ink); }
.ev-route__arrow { color: var(--ink-3); }
.ev-route__txt { font-size: 12.5px; color: var(--ink-3); background: rgba(20, 28, 40, 0.035); padding: 2px 8px; border-radius: 7px; }
.ev-meta { display: flex; flex-wrap: wrap; gap: 6px 16px; margin-top: 10px; font-size: 12.5px; color: var(--ink-3); line-height: 1.6; }
.ev-meta__accent { color: var(--blue); font-weight: 500; }
.ev-desc { font-size: 13.5px; line-height: 1.8; color: var(--ink-2); margin-top: 10px; }

.seat-area { margin-top: 14px; }
.seat-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(136px, 1fr)); gap: 8px; }
.seat-chip { border: 1px solid var(--line); background: rgba(250, 251, 253, 0.72); border-radius: 12px; padding: 8px 10px; }
.seat-top { display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap; }
.seat-pos { font-size: 12.5px; font-weight: 600; color: var(--ink); }
.seat-role { font-size: 11px; color: var(--ink-3); }
.seat-num { margin-left: auto; font-size: 11.5px; color: var(--ink-2); font-variant-numeric: tabular-nums; }
.seat-bar { height: 3px; border-radius: 999px; background: rgba(20, 28, 40, 0.07); margin-top: 7px; overflow: hidden; }
.seat-bar span { display: block; height: 100%; background: var(--blue); border-radius: inherit; opacity: 0.6; }
.seat-bar span.is-full { background: var(--danger); }
.seat-req { font-size: 10.5px; color: var(--ink-3); margin-top: 5px; line-height: 1.45; }

.ev-reason {
  font-size: 12.5px;
  color: var(--ink-2);
  margin-top: 12px;
  padding: 8px 12px;
  background: rgba(20, 28, 40, 0.03);
  border-radius: 10px;
  line-height: 1.6;
}
.ev-mine { font-size: 12.5px; color: var(--ok); margin-top: 12px; display: flex; align-items: center; gap: 7px; line-height: 1.6; }
.ev-mine__dot { width: 5px; height: 5px; border-radius: 50%; background: var(--ok); flex: none; }

.ev-actions {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 16px;
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}
.ev-actions__left { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.ev-actions__note { font-size: 11.5px; color: var(--ink-3); }
.hint-ok { font-size: 12.5px; color: var(--ok); }

/* ---------- expand panels ---------- */
.expand { margin-top: 16px; border: 1px solid var(--line); border-radius: 18px; background: rgba(250, 251, 253, 0.72); padding: 20px 22px; }
.expand-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 10px; }
.expand-head h4 { margin: 7px 0 0; font-size: 19px; font-weight: 650; letter-spacing: -0.02em; }
.close-x {
  flex: none;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  border: 1px solid var(--line);
  background: #fff;
  color: var(--ink-2);
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
}
.close-x:hover { border-color: rgba(0, 113, 227, 0.3); color: var(--blue); }
.expand-lead { font-size: 13px; line-height: 1.8; color: var(--ink-2); margin-bottom: 14px; }

.type-tabs { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 16px; }
.type-card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  text-align: left;
  padding: 13px 15px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: #fff;
  font-family: inherit;
  cursor: pointer;
  transition: border-color 0.2s ease, background-color 0.2s ease, box-shadow 0.2s ease;
}
.type-card strong { font-size: 14px; font-weight: 600; color: var(--ink); }
.type-card span { font-size: 12px; line-height: 1.6; color: var(--ink-3); }
.type-card.is-active { border-color: rgba(0, 113, 227, 0.5); background: rgba(0, 113, 227, 0.045); box-shadow: inset 0 0 0 1px rgba(0, 113, 227, 0.2); }
.type-card:disabled { opacity: 0.55; cursor: not-allowed; }
.type-card:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }

.form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 14px; }
.field { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.field-label { font-size: 12.5px; color: var(--ink-2); font-weight: 500; }
.field-label em { color: var(--danger); font-style: normal; margin-left: 2px; }
.g-input {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid var(--line-strong);
  border-radius: 12px;
  background-color: #fff;
  padding: 11px 13px;
  font-family: inherit;
  font-size: 14px;
  color: var(--ink);
  outline: none;
  transition: border-color 0.18s ease, box-shadow 0.18s ease;
}
.g-input::placeholder { color: var(--ink-3); opacity: 0.75; }
.g-input:focus { border-color: var(--blue); box-shadow: 0 0 0 3px rgba(0, 113, 227, 0.14); }
select.g-input {
  appearance: none;
  -webkit-appearance: none;
  padding-right: 32px;
  background-image: linear-gradient(45deg, transparent 50%, #5f6368 50%), linear-gradient(135deg, #5f6368 50%, transparent 50%);
  background-position: calc(100% - 16px) 50%, calc(100% - 11px) 50%;
  background-size: 5px 5px, 5px 5px;
  background-repeat: no-repeat;
}
.form-hint { font-size: 12px; line-height: 1.7; color: var(--ink-3); margin-top: 10px; }
.form-actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 16px; }
.inline-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 10px; }
.inline-link { font-size: 12.5px; color: var(--blue); display: inline-block; margin-top: 6px; }
.mini-copy {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 34px;
  padding: 0 15px;
  border-radius: 999px;
  border: 1px solid var(--line-strong);
  background: #fff;
  color: var(--ink);
  font-family: inherit;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  text-decoration: none;
  transition: border-color 0.2s ease, color 0.2s ease;
}
.mini-copy:hover:not(:disabled) { border-color: rgba(0, 113, 227, 0.36); color: var(--blue); text-decoration: none; }
.mini-copy:disabled { opacity: 0.5; cursor: not-allowed; }
.mini-copy:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }
.mini-copy--link { color: var(--blue); border-color: rgba(0, 113, 227, 0.24); }

.loading-line { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--ink-3); padding: 12px 0; }
.spinner { width: 16px; height: 16px; border-radius: 50%; border: 2px solid rgba(0, 113, 227, 0.16); border-top-color: var(--blue); animation: spin 0.8s linear infinite; flex: none; }
@keyframes spin { to { transform: rotate(360deg); } }

.prefill-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 1px;
  margin: 12px 0 14px;
  border: 1px solid var(--line);
  border-radius: 14px;
  overflow: hidden;
  background: var(--line);
}
.prefill-item { background: rgba(255, 255, 255, 0.88); padding: 11px 14px; min-width: 0; }
.prefill-item--wide { grid-column: 1 / -1; }
.prefill-item dt { font-size: 11px; color: var(--ink-3); margin-bottom: 3px; }
.prefill-item dd { margin: 0; font-size: 13px; font-weight: 500; color: var(--ink); line-height: 1.6; overflow-wrap: anywhere; }

.deep-link { border: 1px solid var(--line); background: #fff; border-radius: 14px; padding: 14px 16px; }
.deep-link__label { display: block; font-size: 11px; letter-spacing: 0.04em; color: var(--ink-3); margin-bottom: 6px; }
.deep-link__code {
  display: block;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.7;
  color: var(--ink);
  word-break: break-all;
}

/* ---------- states ---------- */
.state-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  padding: 54px 20px 46px;
  border: 1px dashed var(--line-strong);
  border-radius: 24px;
  background: rgba(250, 251, 253, 0.55);
}
.state-mark {
  width: 52px;
  height: 52px;
  border-radius: 17px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: var(--blue-soft);
  color: var(--blue);
  font-size: 20px;
  font-weight: 600;
  margin-bottom: 16px;
}
.state-mark--danger { background: var(--danger-bg); color: var(--danger); }
.state-card h3 { font-size: 20px; font-weight: 650; letter-spacing: -0.02em; }
.state-card p { max-width: 450px; font-size: 13.5px; line-height: 1.8; color: var(--ink-2); margin: 8px 0 18px; }
.state-ops { display: flex; flex-wrap: wrap; justify-content: center; gap: 10px; }

.ev-skeletons { display: flex; flex-direction: column; gap: 16px; }
.ev-skeleton { display: flex; gap: 20px; padding: 24px 26px; border: 1px solid var(--line); border-radius: 24px; background: rgba(250, 251, 253, 0.6); }
.sk { display: block; border-radius: 10px; background: rgba(20, 28, 40, 0.065); animation: sk 1.4s ease-in-out infinite alternate; }
.sk--date { width: 74px; height: 94px; flex: none; border-radius: 18px; }
.sk-lines { flex: 1; display: flex; flex-direction: column; gap: 10px; padding-top: 6px; }
.sk--line { height: 13px; }
.sk--w60 { width: 60%; }
.sk--w35 { width: 35%; }
.sk--w75 { width: 75%; }
@keyframes sk { from { opacity: 0.45; } to { opacity: 0.95; } }

@media (max-width: 820px) {
  .ev-main { grid-template-columns: 58px minmax(0, 1fr); gap: 13px; }
  .ev-date { min-height: 78px; border-radius: 14px; padding: 8px 2px; }
  .ev-date__day { font-size: 23px; }
  .ev-date__clock { font-size: 11px; }
  .ev-card { padding: 18px 16px 14px; border-radius: 20px; }
  .ev-actions__note { width: 100%; }
  .prefill-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 640px) {
  .ev-title-row h3 { font-size: 18.5px; }
  .ev-head__ops { padding-top: 0; }
  .my-regs { padding: 16px 16px; }
  .expand { padding: 16px 14px; }
  .type-tabs { grid-template-columns: 1fr; }
  .form-grid { grid-template-columns: 1fr; }
  .prefill-grid { grid-template-columns: 1fr; }
  .seat-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .ev-head__ops { width: 100%; }
}
@media (prefers-reduced-motion: reduce) {
  .sk, .spinner { animation: none; }
  .ev-card, .g-btn { transition: none; }
}
</style>
