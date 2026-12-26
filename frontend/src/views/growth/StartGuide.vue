<template>
  <GrowthShell>
    <div class="start-page">
      <!-- ============ Hero ============ -->
      <section class="hero">
        <div class="hero-copy">
          <p class="eyebrow">FIRST CONNECT · 首连指南</p>
          <h1>第一次连飞，<br />从这里平稳起飞。</h1>
          <p class="lead">
            从下载客户端到接入 FSD 网络，一条清晰的路径、五个简单的步骤。
            再用十分钟完成规则入门，把安全与默契带上每一次航班。
          </p>
          <div class="hero-actions">
            <a href="#onboarding" class="g-btn g-btn--primary g-btn--lg">开始规则入门 <span aria-hidden="true">↓</span></a>
            <router-link to="/download" class="g-btn g-btn--ghost g-btn--lg">下载 CW-link</router-link>
          </div>
          <ul class="hero-facts">
            <li>8 道单选题</li>
            <li>80 分通过</li>
            <li>10 分钟限时</li>
            <li>老用户自动豁免</li>
          </ul>
        </div>

        <aside class="hero-card" aria-label="首连准备清单">
          <div class="hero-card__head">
            <span class="eyebrow">BEFORE YOU START</span>
            <span class="hero-card__time">约 10 分钟</span>
          </div>
          <h2>首连前，准备好这三样。</h2>
          <ul class="hero-checklist">
            <li>
              <span class="check-no">1</span>
              <div>
                <strong>一个 CWFLY 账号</strong>
                <p>用 CID 与平台密码登录客户端。</p>
              </div>
            </li>
            <li>
              <span class="check-no">2</span>
              <div>
                <strong>一个连飞客户端</strong>
                <p>推荐 CW-link，支持 MSFS 与 X-Plane。</p>
              </div>
            </li>
            <li>
              <span class="check-no">3</span>
              <div>
                <strong>一个服务器地址</strong>
                <p><code>{{ FSD_HOST }}</code>，端口 <code>{{ FSD_PORT }}</code>。</p>
              </div>
            </li>
          </ul>
          <p class="hero-card__foot">
            新账号首次领取 FSD Token 前，需要完成下方规则入门；已有飞行记录的老用户自动豁免。
          </p>
        </aside>
      </section>

      <!-- ============ 五步首连 ============ -->
      <section class="journey" aria-labelledby="journey-title">
        <div class="journey-intro">
          <p class="eyebrow">YOUR FIRST FLIGHT</p>
          <h2 id="journey-title">五步，完成第一次连飞。</h2>
          <p class="journey-lead">
            不用记住复杂的设置。跟着顺序一步步来，遇到问题可以先回到这里核对。
          </p>
          <div class="journey-note">
            <span class="journey-note__dot" aria-hidden="true"></span>
            已经安装客户端？直接从第 2 步开始。
          </div>
        </div>

        <ol class="journey-list">
          <li v-for="(step, i) in steps" :key="step.title" class="journey-item">
            <span class="journey-no" aria-hidden="true">{{ String(i + 1).padStart(2, '0') }}</span>
            <div class="journey-body">
              <h3>{{ step.title }}</h3>
              <p>{{ step.desc }}</p>
              <div v-if="step.kind === 'download'" class="inline-actions">
                <router-link to="/download" class="link-arrow">前往下载 CW-link <span aria-hidden="true">→</span></router-link>
              </div>
              <div v-else-if="step.kind === 'server'" class="server-row">
                <code class="server-code">{{ FSD_HOST }}</code>
                <span class="server-port">端口 {{ FSD_PORT }}</span>
                <span class="server-note">FSD 连飞网络</span>
              </div>
              <div v-else-if="step.kind === 'copy'" class="inline-actions">
                <button type="button" class="mini-copy" @click="copyServer">
                  {{ copiedServer ? '已复制 ✓' : '复制服务器地址' }}
                </button>
                <span class="copy-hint">{{ copiedServer ? '粘贴到客户端的服务器地址栏即可' : `将 ${FSD_HOST} 复制到剪贴板` }}</span>
              </div>
            </div>
          </li>
        </ol>
      </section>

      <!-- ============ 规则入门 / 小测 ============ -->
      <section id="onboarding" class="exam-section" aria-labelledby="onboarding-title">
        <header class="section-head section-head--center">
          <p class="eyebrow">RULE CHECK</p>
          <h2 id="onboarding-title">规则入门</h2>
          <p>
            新账号首次领取 FSD Token 前，需要完成一次规则小测；老账号自动豁免。
            题目不多，都是连飞中真正会用到的规则。
          </p>
        </header>

        <div ref="examCardEl" class="exam-card">
          <!-- 未登录 -->
          <div v-if="!loggedIn" class="gate">
            <span class="gate-mark" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round">
                <rect x="4" y="10" width="16" height="10" rx="3" />
                <path d="M8 10V7a4 4 0 0 1 8 0v3" />
              </svg>
            </span>
            <h3>登录后开始规则入门</h3>
            <p>
              使用 CWFLY 账号登录，系统会自动判断你是否需要参加小测。老用户将直接获得豁免，不会被打断。
            </p>
            <div class="gate-actions">
              <router-link :to="loginTo" class="g-btn g-btn--primary">登录并继续</router-link>
              <router-link :to="registerTo" class="g-btn g-btn--ghost">还没有账号？注册</router-link>
            </div>
            <p class="gate-note">未登录也可以先阅读上方五步指南；小测仅对需要完成首连的新账号开放。</p>
          </div>

          <!-- 状态加载中 -->
          <div v-else-if="statusLoading && !status" class="gate gate--loading" aria-live="polite">
            <span class="spinner" aria-hidden="true"></span>
            <h3>正在读取你的首连状态…</h3>
            <p>稍等片刻，我们正在确认你是否需要参加规则小测。</p>
          </div>

          <!-- 状态读取失败 -->
          <div v-else-if="statusError && !status" class="gate">
            <span class="gate-mark gate-mark--danger" aria-hidden="true">!</span>
            <h3>暂时无法读取首连状态</h3>
            <p role="alert">{{ statusError }}</p>
            <div class="gate-actions">
              <button type="button" class="g-btn g-btn--primary" :disabled="statusLoading" @click="loadStatus">
                {{ statusLoading ? '重试中…' : '重新加载' }}
              </button>
              <router-link to="/dashboard" class="g-btn g-btn--ghost">返回控制台</router-link>
            </div>
          </div>

          <!-- 答题进行中 -->
          <template v-else-if="attempt && !result && !timeExpired">
            <div class="exam-top">
              <div>
                <p class="eyebrow">规则入门 · 题库版本 {{ attempt.version || statusVersion || '—' }}</p>
                <h3 class="exam-heading">第 {{ currentIndex + 1 }} 题 <span>/ 共 {{ questions.length }} 题</span></h3>
              </div>
              <div class="timer" :class="{ 'timer--danger': remainingMs < 60000 }" aria-label="剩余答题时间">
                <span class="timer__label">剩余时间</span>
                <strong class="timer__value">{{ fmtCountdown(remainingMs) }}</strong>
              </div>
            </div>
            <div class="exam-progress" aria-hidden="true">
              <span :style="{ width: timePct + '%' }" :class="{ 'is-danger': remainingMs < 60000 }"></span>
            </div>

            <div v-if="questions[currentIndex]" class="question-block">
              <p class="question-prompt">{{ questions[currentIndex].prompt }}</p>
              <div class="options" role="radiogroup" :aria-label="`第 ${currentIndex + 1} 题选项`">
                <button
                  v-for="(opt, oi) in questions[currentIndex].options"
                  :key="oi"
                  type="button"
                  role="radio"
                  class="option"
                  :class="{ 'is-selected': answers[currentIndex] === oi }"
                  :aria-checked="answers[currentIndex] === oi ? 'true' : 'false'"
                  @click="selectOption(oi)"
                >
                  <span class="option-letter" aria-hidden="true">{{ letterOf(oi) }}</span>
                  <span class="option-text">{{ opt }}</span>
                </button>
              </div>
              <p v-if="answers[currentIndex] === -1" class="pick-hint">请选择一个答案，选择后可以随时回看修改。</p>
            </div>

            <div class="exam-nav">
              <div class="q-dots" aria-label="题目导航">
                <button
                  v-for="(q, qi) in questions"
                  :key="q.id ?? qi"
                  type="button"
                  class="q-dot"
                  :class="{ 'is-current': qi === currentIndex, 'is-answered': answers[qi] > -1 }"
                  :aria-label="`第 ${qi + 1} 题${answers[qi] > -1 ? '，已作答' : '，未作答'}`"
                  :aria-current="qi === currentIndex ? 'true' : undefined"
                  @click="goTo(qi)"
                >
                  {{ qi + 1 }}
                </button>
              </div>
              <div class="exam-actions">
                <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="currentIndex === 0" @click="goTo(currentIndex - 1)">
                  上一题
                </button>
                <button
                  v-if="currentIndex < questions.length - 1"
                  type="button"
                  class="g-btn g-btn--primary g-btn--sm"
                  @click="goTo(currentIndex + 1)"
                >
                  下一题
                </button>
                <button
                  v-else
                  type="button"
                  class="g-btn g-btn--primary g-btn--sm"
                  :disabled="submitting || !allAnswered"
                  @click="submitAttempt"
                >
                  {{ submitting ? '正在交卷…' : '提交答卷' }}
                </button>
              </div>
            </div>

            <div class="exam-foot">
              <p v-if="!allAnswered" class="exam-foot__hint">
                还有 <strong>{{ questions.length - answeredCount }}</strong> 题未作答，全部作答后即可提交。
              </p>
              <p v-else class="exam-foot__hint exam-foot__hint--ok">已全部作答，可以提交答卷。</p>
              <p class="exam-foot__meta">共 {{ questions.length }} 题 · {{ attempt.passScore ?? 80 }} 分通过 · 一次性提交</p>
            </div>

            <div v-if="submitError" class="notice notice--error" role="alert">
              <div>
                <strong>提交未成功</strong>
                <p>{{ submitError }}</p>
                <div class="inline-actions">
                  <button type="button" class="mini-copy" @click="backToStatus">返回状态并查看剩余次数</button>
                </div>
              </div>
            </div>
          </template>

          <!-- 超时 -->
          <div v-else-if="attempt && !result && timeExpired" class="gate">
            <span class="gate-mark gate-mark--warn" aria-hidden="true">!</span>
            <h3>考试时间已到</h3>
            <p>
              本次答卷已超时，无法再提交。请重新开始一轮答题（会占用一次本小时内的尝试机会）。
            </p>
            <div v-if="startError" class="notice notice--error" role="alert">{{ startError }}</div>
            <div class="gate-actions">
              <button type="button" class="g-btn g-btn--primary" :disabled="starting || !canAttempt" @click="startAttempt">
                {{ starting ? '正在准备…' : '重新开始答题' }}
              </button>
              <button type="button" class="g-btn g-btn--ghost" @click="backToStatus">返回状态</button>
            </div>
          </div>

          <!-- 提交结果 -->
          <template v-else-if="result">
            <div class="result-head">
              <div class="score-box" :class="{ 'score-box--passed': result.passed }">
                <strong>{{ result.score }}</strong>
                <span>分</span>
              </div>
              <div class="result-copy">
                <p class="eyebrow">RESULT</p>
                <h3>{{ result.passed ? '恭喜，通过规则入门' : '还差一点，再来一次' }}</h3>
                <p>
                  答对 {{ result.correctCount ?? 0 }} / {{ result.total ?? resultRows.length }} 题，
                  得分 {{ result.score }} 分（{{ result.passScore ?? 80 }} 分通过）。
                  <template v-if="result.passed">现在可以前往领取 FSD Token，开始你的第一次连飞。</template>
                  <template v-else>可以对照下方解析，把没掌握的知识点再看一遍。</template>
                </p>
              </div>
            </div>

            <div v-if="resultRows.length" class="review-list">
              <div v-for="(row, i) in resultRows" :key="row.id ?? i" class="review-item" :class="{ 'is-correct': row.correct }">
                <div class="review-top">
                  <span class="review-mark" aria-hidden="true">{{ row.correct ? '✓' : '×' }}</span>
                  <span class="review-q">{{ i + 1 }}. {{ row.prompt || `第 ${i + 1} 题` }}</span>
                </div>
                <p class="review-line">
                  你的答案：<strong>{{ row.chosenText }}</strong>
                  <template v-if="!row.correct"> · 正确答案：<strong>{{ row.correctText }}</strong></template>
                </p>
                <p v-if="row.explanation" class="review-exp"><span>解析</span>{{ row.explanation }}</p>
              </div>
            </div>

            <div class="result-actions">
              <template v-if="result.passed">
                <router-link to="/download" class="g-btn g-btn--primary">下载 / 打开客户端</router-link>
                <router-link to="/map" class="g-btn g-btn--ghost">进入在线地图</router-link>
                <router-link to="/logbook" class="g-btn g-btn--ghost">查看我的履历</router-link>
              </template>
              <template v-else>
                <button type="button" class="g-btn g-btn--primary" :disabled="starting || !canAttempt" @click="startAttempt">
                  {{ starting ? '正在准备…' : '再试一次' }}
                </button>
                <button type="button" class="g-btn g-btn--ghost" @click="backToStatus">返回状态</button>
              </template>
            </div>
            <p v-if="!result.passed && !canAttempt" class="result-limit">
              本小时内的尝试次数已用完，请稍后回到此页再试（每小时最多 {{ attemptsLimit }} 次）。
            </p>
            <div v-if="startError" class="notice notice--error" role="alert">{{ startError }}</div>
          </template>

          <!-- 已通过 / 老用户豁免 / 无需参加 -->
          <template v-else-if="status">
            <div v-if="passedView" class="gate">
              <span class="gate-mark gate-mark--ok" aria-hidden="true">
                <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <path d="m5 12.5 4.2 4.2L19 7" />
                </svg>
              </span>
              <p class="eyebrow">ONBOARDING PASSED</p>
              <h3>规则入门已通过</h3>
              <p>
                你已完成规则小测，首连前的最后一步已经就绪。
                现在可以打开客户端，使用 CID 与平台密码连接 <code>{{ FSD_HOST }}</code>。
              </p>
              <div class="status-strip">
                <div><span>通过时间</span><strong>{{ fmtDateTime(status.passedAt || status.latest?.submittedAt) }}</strong></div>
                <div><span>最近得分</span><strong>{{ status.latest?.score ?? '—' }} 分</strong></div>
                <div><span>题库版本</span><strong>{{ status.passedVersion || status.activeVersion || '—' }}</strong></div>
              </div>
              <div class="gate-actions">
                <router-link to="/download" class="g-btn g-btn--primary">下载 / 打开客户端</router-link>
                <router-link to="/map" class="g-btn g-btn--ghost">进入在线地图</router-link>
                <router-link to="/logbook" class="g-btn g-btn--ghost">查看我的履历</router-link>
              </div>
            </div>

            <div v-else-if="exemptView" class="gate">
              <span class="gate-mark gate-mark--ok" aria-hidden="true">
                <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M12 3 5 6v5c0 4.4 2.9 8.2 7 9 4.1-.8 7-4.6 7-9V6l-7-3Z" />
                  <path d="m9 12 2.2 2.2L15 10" />
                </svg>
              </span>
              <p class="eyebrow">LEGACY EXEMPTION</p>
              <h3>老用户豁免，无需重考</h3>
              <p>
                你的账号已有飞行或管制记录，系统已自动为你豁免规则入门，不会影响领取 FSD Token 与报名活动。
              </p>
              <p v-if="status.exemptReason" class="exempt-reason">豁免说明：{{ status.exemptReason }}</p>
              <div class="gate-actions">
                <router-link to="/dashboard" class="g-btn g-btn--primary">进入控制台</router-link>
                <router-link to="/download" class="g-btn g-btn--ghost">下载客户端</router-link>
              </div>
            </div>

            <div v-else-if="!requiredView" class="gate">
              <span class="gate-mark gate-mark--ok" aria-hidden="true">
                <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <path d="m5 12.5 4.2 4.2L19 7" />
                </svg>
              </span>
              <p class="eyebrow">ALL SET</p>
              <h3>你已完成首连准备</h3>
              <p>当前账号无需参加规则小测，可以直接领取 FSD Token 并连接网络。</p>
              <div class="gate-actions">
                <router-link to="/download" class="g-btn g-btn--primary">下载 / 打开客户端</router-link>
                <router-link to="/map" class="g-btn g-btn--ghost">进入在线地图</router-link>
              </div>
            </div>

            <div v-else class="required-panel">
              <div class="required-head">
                <div>
                  <p class="eyebrow">NEW PILOT CHECK</p>
                  <h3>完成规则小测，解锁首连</h3>
                  <p>
                    这是新账号领取 FSD Token 前的最后一步。题目围绕连飞规则与席位礼仪，
                    答完立刻出分并附带解析。
                  </p>
                </div>
                <span class="state-tag state-tag--warn">待完成</span>
              </div>

              <div class="metrics">
                <div class="metric">
                  <span class="metric-label">通过分数</span>
                  <strong class="metric-value">{{ status.passScore ?? 80 }}<small>分</small></strong>
                </div>
                <div class="metric">
                  <span class="metric-label">答题限时</span>
                  <strong class="metric-value">{{ Math.round((status.timeLimitSec ?? 600) / 60) }}<small>分钟</small></strong>
                </div>
                <div class="metric">
                  <span class="metric-label">本小时剩余次数</span>
                  <strong class="metric-value">{{ remainingAttemptsText }}</strong>
                </div>
              </div>

              <div v-if="status.latest" class="latest-row">
                <span class="latest-dot" aria-hidden="true"></span>
                <span>
                  最近一次：
                  <template v-if="status.latest.submittedAt">
                    {{ fmtDateTime(status.latest.submittedAt) }} 提交，得分 {{ status.latest.score }} 分，{{ status.latest.passed ? '已通过' : '未通过' }}。
                  </template>
                  <template v-else>
                    {{ fmtDateTime(status.latest.startedAt) }} 开始，尚未提交。
                  </template>
                </span>
              </div>

              <div v-if="!hasVersion" class="notice notice--warn">
                题库尚未发布，暂时无法开始答题。请稍后再试，或联系管理员确认题库版本。
              </div>
              <div v-else-if="attemptsExhausted" class="notice notice--warn">
                本小时内的 {{ attemptsLimit }} 次尝试机会已用完。请稍后再来，或先阅读上方五步指南与规则说明。
              </div>
              <div v-else class="notice notice--info">
                小测共 8 道单选题，限时 10 分钟，一次性提交；每小时最多 {{ attemptsLimit }} 次机会，未通过可以重考。
              </div>

              <div v-if="startError" class="notice notice--error" role="alert">
                <div>
                  <strong>暂时无法开始答题</strong>
                  <p>{{ startError }}</p>
                </div>
              </div>

              <div class="required-actions">
                <button
                  type="button"
                  class="g-btn g-btn--primary g-btn--lg"
                  :disabled="starting || !canAttempt"
                  @click="startAttempt"
                >
                  {{ starting ? '正在准备题目…' : '开始答题' }}
                </button>
                <span class="required-hint">开始后计时立即生效；中途刷新会保留本次答题进度。</span>
              </div>
            </div>
          </template>

          <div v-else class="gate">
            <h3>暂无首连状态</h3>
            <p>暂时没有读取到首连信息，请稍后重试。</p>
            <div class="gate-actions">
              <button type="button" class="g-btn g-btn--primary" @click="loadStatus">重新加载</button>
            </div>
          </div>
        </div>

        <p class="exam-footnote">
          已经通过但需要更新规则知识？管理员更新题库后，仅对尚未通过新版本的账号要求重新完成。
        </p>
      </section>
    </div>
  </GrowthShell>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import GrowthShell from '@/components/growth/GrowthShell.vue'
import { growthApi } from '@/api'
import {
  FSD_HOST,
  FSD_PORT,
  ONBOARDING_ATTEMPT_KEY,
  copyText,
  dataOf,
  errText,
  fmtCountdown,
  fmtDateTime,
  isLoggedIn,
  normalizeOptions,
  parseTime
} from './_shared'

const route = useRoute()
const examCardEl = ref(null)

const loggedIn = ref(false)
const status = ref(null)
const statusLoading = ref(false)
const statusError = ref('')

const starting = ref(false)
const startError = ref('')
const attempt = ref(null)
const answers = ref([])
const currentIndex = ref(0)
const submitting = ref(false)
const submitError = ref('')
const result = ref(null)
const submittedQuestions = ref([])
const now = ref(Date.now())
let ticker = null

const copiedServer = ref(false)
let copiedTimer = null

const steps = [
  {
    title: '下载客户端',
    desc: '安装 CW-link（Windows 10 / 11 64 位）。它负责把模拟器接入 FSD 网络，并同步你的航班动态。',
    kind: 'download'
  },
  {
    title: '填写服务器地址',
    desc: '在客户端设置中新建 FSD 连接，填入下方服务器地址，端口使用 6809。',
    kind: 'server'
  },
  {
    title: '复制服务器地址',
    desc: '复制地址后粘贴到服务器地址栏，避免手输时出现拼写差错。',
    kind: 'copy'
  },
  {
    title: '连接网络',
    desc: '登录账号填写你的 CID 与平台密码，选择飞行员或管制员身份，点击连接即可加入连飞网络。'
  },
  {
    title: '完成规则入门',
    desc: '新账号首次领取 FSD Token 前，需要完成一次规则小测；老账号自动豁免。下方即可开始。'
  }
]

const loginTo = computed(() => ({ path: '/login', query: { redirect: '/start#onboarding' } }))
const registerTo = computed(() => ({ path: '/register', query: { redirect: '/start#onboarding' } }))

const questions = computed(() => (Array.isArray(attempt.value?.questions) ? attempt.value.questions : []))
const answeredCount = computed(() => answers.value.filter((a) => Number.isInteger(a) && a >= 0).length)
const allAnswered = computed(() => questions.value.length > 0 && answeredCount.value === questions.value.length)

const expiresAtMs = computed(() => {
  if (!attempt.value) return 0
  const parsed = parseTime(attempt.value.expiresAt)
  if (parsed) return parsed.getTime()
  const started = parseTime(attempt.value.startedAt)
  const limit = Number(attempt.value.timeLimitSec) || 600
  return started ? started.getTime() + limit * 1000 : 0
})
const remainingMs = computed(() => Math.max(0, expiresAtMs.value - now.value))
const timeExpired = computed(() => !!attempt.value && !result.value && expiresAtMs.value > 0 && remainingMs.value <= 0)
const timePct = computed(() => {
  if (!attempt.value) return 0
  const total = (Number(attempt.value.timeLimitSec) || 600) * 1000
  return Math.max(0, Math.min(100, (remainingMs.value / total) * 100))
})

const passedView = computed(() => !!status.value?.passed)
const exemptView = computed(() => !!status.value?.exempt)
const requiredView = computed(() => {
  const s = status.value
  if (!s) return false
  if (s.passed || s.exempt) return false
  return s.required !== false
})
const hasVersion = computed(() => {
  const s = status.value
  if (!s) return false
  return (s.activeVersion != null && s.activeVersion !== '') || s.activeVersionId != null
})
const attemptsLimit = computed(() => {
  const s = status.value
  const n = Number(s?.attemptsLimitPerHour)
  return Number.isFinite(n) && n > 0 ? n : 3
})
const remainingAttempts = computed(() => {
  const s = status.value
  if (!s) return null
  const rem = Number(s.remainingAttempts)
  if (Number.isFinite(rem)) return Math.max(0, rem)
  const last = Number(s.attemptsLastHour)
  if (Number.isFinite(last)) return Math.max(0, attemptsLimit.value - last)
  return null
})
const remainingAttemptsText = computed(() => {
  const rem = remainingAttempts.value
  if (rem == null) return '—'
  return `${rem} 次`
})
const attemptsExhausted = computed(() => remainingAttempts.value != null && remainingAttempts.value <= 0)
const canAttempt = computed(() => hasVersion.value && !attemptsExhausted.value)
const statusVersion = computed(() => {
  const v = status.value?.activeVersion
  if (v == null) return ''
  return typeof v === 'object' ? String(v.version ?? v.id ?? '') : String(v)
})

const resultRows = computed(() => {
  const r = result.value
  if (!r) return []
  const rows = Array.isArray(r.results) ? r.results : []
  const lookup = new Map(submittedQuestions.value.map((q) => [String(q.id), q]))
  return rows.map((row) => {
    const q = lookup.get(String(row.id))
    const opts = q?.options || []
    const chosen = Number(row.chosen)
    const correct = Number(row.correctIndex)
    return {
      id: row.id,
      prompt: row.prompt || q?.prompt || '',
      explanation: row.explanation || '',
      correct: !!row.correct,
      chosenText: Number.isInteger(chosen) && chosen >= 0 && opts[chosen] != null ? opts[chosen] : '未作答',
      correctText: Number.isInteger(correct) && correct >= 0 && opts[correct] != null ? opts[correct] : '—'
    }
  })
})

function letterOf(index) {
  return String.fromCharCode(65 + index)
}

function scrollToExam() {
  nextTick(() => {
    const el = examCardEl.value || document.getElementById('onboarding')
    if (el && typeof el.scrollIntoView === 'function') {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  })
}

async function copyServer() {
  const ok = await copyText(FSD_HOST)
  if (!ok) {
    copiedServer.value = false
    return
  }
  copiedServer.value = true
  if (copiedTimer) clearTimeout(copiedTimer)
  copiedTimer = setTimeout(() => { copiedServer.value = false }, 2200)
}

async function loadStatus() {
  if (statusLoading.value) return
  statusLoading.value = true
  statusError.value = ''
  try {
    const r = await growthApi.onboardingStatus()
    status.value = dataOf(r) || null
  } catch (e) {
    statusError.value = errText(e, '暂时无法读取首连状态，请稍后重试')
  } finally {
    statusLoading.value = false
  }
}

/* ---------- 进行中的答题（刷新后保留） ---------- */
function persistAttempt() {
  if (!attempt.value) return
  try {
    sessionStorage.setItem(ONBOARDING_ATTEMPT_KEY, JSON.stringify({
      attempt: attempt.value,
      answers: answers.value,
      index: currentIndex.value,
      savedAt: Date.now()
    }))
  } catch {
    /* 存储不可用时忽略，不影响答题 */
  }
}

function clearStoredAttempt() {
  try { sessionStorage.removeItem(ONBOARDING_ATTEMPT_KEY) } catch { /* 忽略 */ }
}

function clearTicker() {
  if (ticker) {
    clearInterval(ticker)
    ticker = null
  }
}

function ensureTicker() {
  if (ticker) return
  ticker = setInterval(() => {
    if (!attempt.value) return
    now.value = Date.now()
    if (expiresAtMs.value > 0 && now.value >= expiresAtMs.value) {
      clearStoredAttempt()
      clearTicker()
    }
  }, 500)
}

function restoreAttempt() {
  try {
    const raw = sessionStorage.getItem(ONBOARDING_ATTEMPT_KEY)
    if (!raw) return false
    const saved = JSON.parse(raw)
    const a = saved?.attempt
    if (!a || !a.attemptId) {
      clearStoredAttempt()
      return false
    }
    if (!Array.isArray(a.questions) || !a.questions.length) {
      clearStoredAttempt()
      return false
    }
    const exp = parseTime(a.expiresAt)
    if (exp && exp.getTime() <= Date.now()) {
      clearStoredAttempt()
      return false
    }
    a.questions = a.questions
      .slice()
      .sort((x, y) => (Number(x.orderNo) || 0) - (Number(y.orderNo) || 0))
      .map((q) => ({ ...q, options: normalizeOptions(q.options) }))
    const restoredAnswers = new Array(a.questions.length).fill(-1)
    if (Array.isArray(saved.answers)) {
      saved.answers.forEach((v, i) => {
        if (i < restoredAnswers.length && Number.isInteger(v) && v >= 0) restoredAnswers[i] = v
      })
    }
    attempt.value = a
    answers.value = restoredAnswers
    currentIndex.value = Math.min(Math.max(0, Number(saved.index) || 0), a.questions.length - 1)
    now.value = Date.now()
    ensureTicker()
    return true
  } catch {
    clearStoredAttempt()
    return false
  }
}

async function startAttempt() {
  if (starting.value) return
  startError.value = ''
  submitError.value = ''
  result.value = null
  starting.value = true
  try {
    const r = await growthApi.onboardingStart()
    const data = dataOf(r)
    if (!data || !data.attemptId) throw new Error('未能获取到题目，请稍后重试')
    const qs = (Array.isArray(data.questions) ? data.questions : [])
      .slice()
      .sort((x, y) => (Number(x.orderNo) || 0) - (Number(y.orderNo) || 0))
      .map((q) => ({ ...q, options: normalizeOptions(q.options) }))
    if (!qs.length) throw new Error('题库暂时没有可用题目，请稍后重试')
    attempt.value = {
      attemptId: data.attemptId,
      versionId: data.versionId,
      version: data.version,
      questions: qs,
      passScore: data.passScore ?? status.value?.passScore ?? 80,
      timeLimitSec: data.timeLimitSec ?? status.value?.timeLimitSec ?? 600,
      expiresAt: data.expiresAt,
      startedAt: data.startedAt
    }
    answers.value = new Array(qs.length).fill(-1)
    currentIndex.value = 0
    submittedQuestions.value = []
    now.value = Date.now()
    ensureTicker()
    persistAttempt()
    scrollToExam()
  } catch (e) {
    startError.value = errText(e, '开始答题失败，请稍后重试')
    // 限次/状态变化时同步最新状态，避免展示过期的剩余次数
    loadStatus()
  } finally {
    starting.value = false
  }
}

function selectOption(oi) {
  if (!attempt.value || timeExpired.value || submitting.value) return
  const idx = currentIndex.value
  if (idx < 0 || idx >= answers.value.length) return
  const next = answers.value.slice()
  next[idx] = oi
  answers.value = next
  submitError.value = ''
  persistAttempt()
}

function goTo(index) {
  if (!attempt.value) return
  const max = questions.value.length - 1
  if (max < 0) return
  currentIndex.value = Math.min(Math.max(0, index), max)
  persistAttempt()
  scrollToExam()
}

function backToStatus() {
  attempt.value = null
  answers.value = []
  currentIndex.value = 0
  result.value = null
  submittedQuestions.value = []
  submitError.value = ''
  startError.value = ''
  clearStoredAttempt()
  clearTicker()
  loadStatus()
}

async function submitAttempt() {
  if (!attempt.value || submitting.value || timeExpired.value) return
  if (!allAnswered.value) {
    submitError.value = '还有题目未作答，请全部作答后再提交。'
    return
  }
  submitting.value = true
  submitError.value = ''
  try {
    const r = await growthApi.onboardingSubmit(attempt.value.attemptId, answers.value.slice())
    const data = dataOf(r)
    submittedQuestions.value = questions.value.map((q) => ({ ...q, options: q.options.slice() }))
    result.value = data || { passed: false, score: 0, results: [] }
    clearStoredAttempt()
    clearTicker()
    attempt.value = null
    answers.value = []
    await loadStatus()
    scrollToExam()
  } catch (e) {
    submitError.value = errText(e, '提交失败，请稍后重试')
    // 通过后的状态同步；若超时/已提交等，返回状态后能显示最新结果
    loadStatus()
  } finally {
    submitting.value = false
  }
}

watch(timeExpired, (expired) => {
  if (expired) {
    clearStoredAttempt()
    clearTicker()
  }
})

onMounted(async () => {
  loggedIn.value = isLoggedIn()
  now.value = Date.now()
  ensureTicker()
  if (!loggedIn.value) return
  restoreAttempt()
  await loadStatus()
  if (route.hash === '#onboarding') {
    setTimeout(scrollToExam, 280)
  }
})

onBeforeUnmount(() => {
  clearTicker()
  if (copiedTimer) clearTimeout(copiedTimer)
})
</script>

<style scoped>
.start-page {
  --ink: #1d1d1f;
  --ink-2: #424245;
  --ink-3: #5f6368;
  --line: rgba(20, 28, 40, 0.08);
  --line-strong: rgba(20, 28, 40, 0.14);
  --blue: #0071e3;
  --blue-dark: #0062c4;
  --blue-soft: rgba(0, 113, 227, 0.07);
  --ok: #1c7a45;
  --ok-bg: rgba(28, 122, 69, 0.08);
  --warn: #925800;
  --warn-bg: rgba(255, 159, 10, 0.1);
  --danger: #b3261e;
  --danger-bg: rgba(255, 69, 58, 0.07);
  --shadow: 0 16px 48px rgba(20, 36, 60, 0.06), 0 2px 8px rgba(20, 36, 60, 0.035);
  color: var(--ink);
  padding-top: 44px;
}

.eyebrow {
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.18em;
  color: var(--blue);
  margin: 0;
}

h1, h2, h3 { margin: 0; }
p { margin: 0; }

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
  transition: background-color 0.22s ease, border-color 0.22s ease, color 0.22s ease, box-shadow 0.22s ease, transform 0.22s ease;
  white-space: nowrap;
}
.g-btn:hover { text-decoration: none; }
.g-btn:disabled { opacity: 0.48; cursor: not-allowed; }
.g-btn:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }
.g-btn--primary {
  background: var(--blue);
  color: #fff;
  box-shadow: 0 8px 22px rgba(0, 113, 227, 0.22), inset 0 1px 0 rgba(255, 255, 255, 0.22);
}
.g-btn--primary:hover:not(:disabled) { background: var(--blue-dark); }
.g-btn--ghost {
  background: rgba(255, 255, 255, 0.72);
  border-color: var(--line-strong);
  color: var(--ink);
  -webkit-backdrop-filter: blur(14px);
  backdrop-filter: blur(14px);
}
.g-btn--ghost:hover:not(:disabled) { border-color: rgba(0, 113, 227, 0.34); color: var(--blue); background: #fff; }
.g-btn--lg { min-height: 48px; padding: 12px 28px; font-size: 15px; }
.g-btn--sm { min-height: 38px; padding: 7px 16px; font-size: 13px; }

.link-arrow { color: var(--blue); font-size: 14px; font-weight: 500; text-decoration: none; }
.link-arrow:hover { text-decoration: underline; }

/* ---------- hero ---------- */
.hero {
  display: grid;
  grid-template-columns: minmax(0, 1.25fr) minmax(0, 0.75fr);
  gap: 56px;
  align-items: center;
  padding: 28px 0 84px;
}
.hero-copy h1 {
  font-size: clamp(40px, 5.2vw, 66px);
  line-height: 1.08;
  letter-spacing: -0.036em;
  font-weight: 700;
  margin: 18px 0 24px;
}
.lead { font-size: 17px; line-height: 1.85; color: var(--ink-2); max-width: 540px; }
.hero-actions { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 34px; }
.hero-facts {
  list-style: none;
  display: flex;
  flex-wrap: wrap;
  gap: 8px 24px;
  margin: 34px 0 0;
  padding: 0;
  font-size: 13px;
  color: var(--ink-3);
}
.hero-facts li { display: inline-flex; align-items: center; gap: 8px; }
.hero-facts li::before {
  content: '';
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: var(--blue);
  opacity: 0.55;
}

.hero-card {
  position: relative;
  border-radius: 28px;
  padding: 30px;
  background: rgba(255, 255, 255, 0.76);
  border: 1px solid rgba(255, 255, 255, 0.9);
  box-shadow: var(--shadow), inset 0 1px 0 rgba(255, 255, 255, 0.9);
  -webkit-backdrop-filter: blur(26px) saturate(150%);
  backdrop-filter: blur(26px) saturate(150%);
  outline: 1px solid var(--line);
  outline-offset: -1px;
}
.hero-card__head { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.hero-card__time { font-size: 12px; color: var(--ink-3); }
.hero-card h2 { font-size: 22px; letter-spacing: -0.02em; font-weight: 600; margin: 14px 0 20px; }
.hero-checklist { list-style: none; margin: 0; padding: 0; }
.hero-checklist li {
  display: flex;
  gap: 14px;
  align-items: flex-start;
  padding: 15px 0;
  border-top: 1px solid var(--line);
}
.check-no {
  flex: none;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  color: var(--blue);
  background: var(--blue-soft);
  font-weight: 600;
}
.hero-checklist strong { display: block; font-size: 15px; font-weight: 600; margin-bottom: 3px; }
.hero-checklist p { font-size: 13px; line-height: 1.65; color: var(--ink-3); }
.hero-checklist code, .gate code, .exempt-reason code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.93em;
  background: rgba(20, 28, 40, 0.045);
  padding: 2px 6px;
  border-radius: 6px;
  color: var(--ink);
}
.hero-card__foot {
  margin-top: 14px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--ink-3);
}

/* ---------- journey ---------- */
.journey {
  display: grid;
  grid-template-columns: minmax(0, 0.78fr) minmax(0, 1.22fr);
  gap: 64px;
  padding: 76px 0 84px;
  border-top: 1px solid var(--line);
}
.journey-intro { position: sticky; top: 106px; align-self: start; }
.journey h2, .section-head h2 {
  font-size: clamp(28px, 3.3vw, 40px);
  letter-spacing: -0.028em;
  line-height: 1.2;
  font-weight: 700;
  margin: 14px 0 16px;
}
.journey-lead { color: var(--ink-2); font-size: 15.5px; line-height: 1.85; max-width: 360px; }
.journey-note {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  margin-top: 26px;
  font-size: 13px;
  color: var(--ink-3);
}
.journey-note__dot { width: 6px; height: 6px; border-radius: 50%; background: var(--blue); opacity: 0.6; }

.journey-list { list-style: none; margin: 0; padding: 0; }
.journey-item {
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr);
  gap: 18px;
  padding: 26px 0;
  border-top: 1px solid var(--line);
}
.journey-item:last-child { border-bottom: 1px solid var(--line); }
.journey-no {
  font-size: 12px;
  letter-spacing: 0.08em;
  font-variant-numeric: tabular-nums;
  color: var(--ink-3);
  padding-top: 6px;
}
.journey-body h3 { font-size: 19px; font-weight: 600; letter-spacing: -0.012em; margin-bottom: 7px; }
.journey-body p { font-size: 14.5px; line-height: 1.8; color: var(--ink-2); max-width: 560px; }
.inline-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; margin-top: 12px; }
.server-row { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 12px; }
.server-code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 14px;
  color: var(--ink);
  background: rgba(20, 28, 40, 0.045);
  border: 1px solid var(--line);
  padding: 6px 12px;
  border-radius: 10px;
}
.server-port { font-size: 13px; color: var(--ink-2); }
.server-note { font-size: 12px; color: var(--ink-3); }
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
  transition: border-color 0.2s ease, color 0.2s ease, background-color 0.2s ease;
}
.mini-copy:hover { border-color: rgba(0, 113, 227, 0.36); color: var(--blue); }
.mini-copy:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }
.copy-hint { font-size: 12.5px; color: var(--ink-3); }

/* ---------- exam section ---------- */
.exam-section { padding: 78px 0 10px; border-top: 1px solid var(--line); scroll-margin-top: 92px; }
.section-head { max-width: 620px; }
.section-head--center { text-align: center; margin: 0 auto 38px; }
.section-head p:not(.eyebrow) { color: var(--ink-2); font-size: 15.5px; line-height: 1.85; }

.exam-card {
  max-width: 880px;
  margin: 0 auto;
  padding: 38px;
  border-radius: 28px;
  background: rgba(255, 255, 255, 0.82);
  border: 1px solid rgba(255, 255, 255, 0.9);
  outline: 1px solid var(--line);
  outline-offset: -1px;
  box-shadow: var(--shadow), inset 0 1px 0 rgba(255, 255, 255, 0.9);
  -webkit-backdrop-filter: blur(24px) saturate(150%);
  backdrop-filter: blur(24px) saturate(150%);
  scroll-margin-top: 100px;
}

.gate { text-align: center; padding: 20px 12px 14px; display: flex; flex-direction: column; align-items: center; }
.gate-mark {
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
  margin-bottom: 20px;
}
.gate-mark--ok { background: var(--ok-bg); color: var(--ok); }
.gate-mark--danger { background: var(--danger-bg); color: var(--danger); }
.gate-mark--warn { background: var(--warn-bg); color: var(--warn); }
.gate .eyebrow { margin-bottom: 10px; }
.gate h3 { font-size: 24px; letter-spacing: -0.02em; font-weight: 650; margin-bottom: 12px; }
.gate > p { max-width: 540px; font-size: 14.5px; line-height: 1.85; color: var(--ink-2); }
.gate-actions { display: flex; flex-wrap: wrap; justify-content: center; gap: 10px; margin-top: 26px; }
.gate-note { margin-top: 18px; font-size: 12.5px; color: var(--ink-3); }
.spinner {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  border: 2px solid rgba(0, 113, 227, 0.16);
  border-top-color: var(--blue);
  animation: spin 0.8s linear infinite;
  margin-bottom: 18px;
}
@keyframes spin { to { transform: rotate(360deg); } }

.status-strip {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 1px;
  background: var(--line);
  border: 1px solid var(--line);
  border-radius: 18px;
  overflow: hidden;
  margin-top: 26px;
  width: 100%;
  max-width: 620px;
}
.status-strip > div { background: rgba(250, 251, 253, 0.86); padding: 14px 12px; display: flex; flex-direction: column; gap: 4px; }
.status-strip span { font-size: 12px; color: var(--ink-3); }
.status-strip strong { font-size: 14px; font-weight: 600; color: var(--ink); }
.exempt-reason {
  margin-top: 14px;
  font-size: 13px;
  color: var(--ink-2);
  background: rgba(20, 28, 40, 0.03);
  border: 1px solid var(--line);
  padding: 10px 16px;
  border-radius: 12px;
}

.required-panel { text-align: left; }
.required-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; }
.required-head h3 { font-size: 25px; letter-spacing: -0.022em; font-weight: 650; margin: 10px 0 10px; }
.required-head p:not(.eyebrow) { font-size: 14.5px; line-height: 1.8; color: var(--ink-2); max-width: 560px; }
.state-tag {
  flex: none;
  font-size: 12px;
  padding: 5px 12px;
  border-radius: 999px;
  margin-top: 4px;
  white-space: nowrap;
}
.state-tag--warn { color: var(--warn); background: var(--warn-bg); }

.metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 1px;
  background: var(--line);
  border: 1px solid var(--line);
  border-radius: 20px;
  overflow: hidden;
  margin: 26px 0 18px;
}
.metric { background: rgba(250, 251, 253, 0.88); padding: 18px 22px; display: flex; flex-direction: column; gap: 6px; }
.metric-label { font-size: 12px; color: var(--ink-3); }
.metric-value { font-size: 27px; font-weight: 650; letter-spacing: -0.02em; color: var(--ink); line-height: 1.2; }
.metric-value small { font-size: 12px; font-weight: 500; color: var(--ink-3); margin-left: 4px; letter-spacing: 0; }

.latest-row {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--ink-2);
  padding: 4px 2px 0;
  margin-bottom: 16px;
}
.latest-dot { width: 5px; height: 5px; border-radius: 50%; background: var(--ink-3); margin-top: 8px; flex: none; }

.notice {
  display: block;
  padding: 13px 17px;
  border-radius: 14px;
  font-size: 13.5px;
  line-height: 1.7;
  margin-top: 12px;
  text-align: left;
}
.notice strong { display: block; font-weight: 600; margin-bottom: 2px; }
.notice--info { background: rgba(0, 113, 227, 0.045); color: var(--ink-2); border: 1px solid rgba(0, 113, 227, 0.1); }
.notice--warn { background: var(--warn-bg); color: var(--warn); border: 1px solid rgba(146, 88, 0, 0.14); }
.notice--error { background: var(--danger-bg); color: var(--danger); border: 1px solid rgba(179, 38, 30, 0.16); }
.notice--error p { color: var(--ink-2); margin-top: 2px; }
.notice .mini-copy { margin-top: 10px; }

.required-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 16px; margin-top: 24px; }
.required-hint { font-size: 12.5px; color: var(--ink-3); line-height: 1.6; }

/* ---------- live exam ---------- */
.exam-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 18px; }
.exam-heading { font-size: 24px; letter-spacing: -0.02em; font-weight: 650; margin-top: 9px; }
.exam-heading span { font-size: 14px; font-weight: 400; color: var(--ink-3); letter-spacing: 0; }
.timer {
  flex: none;
  display: inline-flex;
  align-items: baseline;
  gap: 8px;
  padding: 9px 16px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: rgba(250, 251, 253, 0.86);
  white-space: nowrap;
}
.timer__label { font-size: 11.5px; color: var(--ink-3); }
.timer__value { font-size: 19px; font-weight: 650; font-variant-numeric: tabular-nums; letter-spacing: 0.01em; color: var(--ink); }
.timer--danger { border-color: rgba(179, 38, 30, 0.25); background: var(--danger-bg); }
.timer--danger .timer__value, .timer--danger .timer__label { color: var(--danger); }

.exam-progress { height: 4px; border-radius: 999px; background: rgba(20, 28, 40, 0.07); margin: 20px 0 30px; overflow: hidden; }
.exam-progress span { display: block; height: 100%; border-radius: inherit; background: var(--blue); transition: width 0.5s linear; }
.exam-progress span.is-danger { background: var(--danger); }

.question-prompt { font-size: 21px; line-height: 1.6; font-weight: 600; letter-spacing: -0.012em; margin-bottom: 22px; }
.options { display: flex; flex-direction: column; gap: 10px; }
.option {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  width: 100%;
  text-align: left;
  padding: 15px 17px;
  border-radius: 16px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.72);
  color: var(--ink);
  font-family: inherit;
  font-size: 15.5px;
  line-height: 1.6;
  cursor: pointer;
  transition: border-color 0.18s ease, background-color 0.18s ease, box-shadow 0.18s ease;
}
.option:hover { border-color: rgba(0, 113, 227, 0.32); background: #fff; }
.option:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }
.option.is-selected {
  border-color: rgba(0, 113, 227, 0.55);
  background: rgba(0, 113, 227, 0.055);
  box-shadow: inset 0 0 0 1px rgba(0, 113, 227, 0.24);
}
.option-letter {
  flex: none;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  border: 1px solid var(--line-strong);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-3);
  transition: background-color 0.18s ease, color 0.18s ease, border-color 0.18s ease;
}
.option.is-selected .option-letter { background: var(--blue); border-color: var(--blue); color: #fff; }
.option-text { flex: 1; min-width: 0; padding-top: 2px; }
.pick-hint { font-size: 12.5px; color: var(--ink-3); margin-top: 12px; }

.exam-nav { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 14px; margin-top: 28px; }
.q-dots { display: flex; flex-wrap: wrap; gap: 6px; }
.q-dot {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  border: 1px solid var(--line);
  background: #fff;
  color: var(--ink-3);
  font-family: inherit;
  font-size: 12px;
  cursor: pointer;
  transition: border-color 0.18s ease, color 0.18s ease, background-color 0.18s ease;
}
.q-dot:hover { border-color: rgba(0, 113, 227, 0.35); }
.q-dot.is-answered { background: var(--blue-soft); color: var(--blue); border-color: transparent; }
.q-dot.is-current { border-color: var(--blue); color: var(--blue); font-weight: 600; }
.q-dot.is-current.is-answered { background: var(--blue); color: #fff; }
.q-dot:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }
.exam-actions { display: flex; gap: 8px; flex-wrap: wrap; }

.exam-foot { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px 18px; margin-top: 20px; padding-top: 16px; border-top: 1px solid var(--line); }
.exam-foot__hint { font-size: 13px; color: var(--ink-3); }
.exam-foot__hint strong { color: var(--ink); font-weight: 600; }
.exam-foot__hint--ok { color: var(--ok); }
.exam-foot__meta { font-size: 12.5px; color: var(--ink-3); }

/* ---------- result ---------- */
.result-head { display: flex; align-items: center; gap: 26px; }
.score-box {
  flex: none;
  width: 116px;
  height: 116px;
  border-radius: 28px;
  background: var(--warn-bg);
  color: var(--warn);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  line-height: 1.1;
}
.score-box strong { font-size: 42px; font-weight: 700; letter-spacing: -0.03em; }
.score-box span { font-size: 12px; margin-top: 4px; }
.score-box--passed { background: var(--ok-bg); color: var(--ok); }
.result-copy h3 { font-size: 25px; letter-spacing: -0.022em; font-weight: 650; margin: 9px 0 10px; }
.result-copy p:not(.eyebrow) { font-size: 14.5px; line-height: 1.8; color: var(--ink-2); }

.review-list { display: flex; flex-direction: column; gap: 10px; margin-top: 28px; }
.review-item {
  padding: 16px 18px;
  border-radius: 16px;
  border: 1px solid var(--line);
  background: rgba(250, 251, 253, 0.78);
}
.review-top { display: flex; align-items: flex-start; gap: 9px; }
.review-mark {
  flex: none;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 700;
  background: var(--danger-bg);
  color: var(--danger);
  margin-top: 1px;
}
.review-item.is-correct .review-mark { background: var(--ok-bg); color: var(--ok); }
.review-q { font-size: 15px; font-weight: 600; line-height: 1.65; }
.review-line { font-size: 13.5px; color: var(--ink-2); line-height: 1.7; margin: 8px 0 0 31px; }
.review-line strong { font-weight: 600; color: var(--ink); }
.review-exp { font-size: 13.5px; color: var(--ink-2); line-height: 1.75; margin: 6px 0 0 31px; }
.review-exp span {
  display: inline-block;
  font-size: 11.5px;
  color: var(--blue);
  background: var(--blue-soft);
  border-radius: 6px;
  padding: 1px 6px;
  margin-right: 7px;
  vertical-align: 1px;
}
.result-actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 28px; }
.result-limit { font-size: 13px; color: var(--warn); margin-top: 14px; line-height: 1.7; }

.exam-footnote { text-align: center; font-size: 12.5px; color: var(--ink-3); line-height: 1.8; margin-top: 26px; }

@media (max-width: 940px) {
  .hero { grid-template-columns: 1fr; gap: 36px; padding-bottom: 60px; }
  .hero-card { max-width: 560px; }
  .journey { grid-template-columns: 1fr; gap: 30px; padding: 56px 0 64px; }
  .journey-intro { position: static; }
  .exam-section { padding-top: 56px; }
}

@media (max-width: 640px) {
  .start-page { padding-top: 22px; }
  .hero { padding-bottom: 46px; }
  .hero-copy h1 { margin: 14px 0 18px; }
  .lead { font-size: 15.5px; }
  .hero-card { padding: 22px; border-radius: 24px; }
  .journey-item { grid-template-columns: 32px minmax(0, 1fr); gap: 10px; padding: 22px 0; }
  .exam-section { padding-top: 44px; }
  .section-head--center { margin-bottom: 28px; }
  .exam-card { padding: 22px 18px; border-radius: 22px; }
  .metrics { grid-template-columns: 1fr; }
  .metric { flex-direction: row; align-items: baseline; justify-content: space-between; padding: 14px 18px; }
  .metric-value { font-size: 22px; }
  .status-strip { grid-template-columns: 1fr; }
  .status-strip > div { flex-direction: row; justify-content: space-between; align-items: baseline; }
  .required-head { flex-direction: column; gap: 8px; }
  .required-head h3 { font-size: 22px; }
  .exam-top { flex-direction: column; gap: 12px; }
  .timer { align-self: flex-start; }
  .question-prompt { font-size: 18px; }
  .result-head { flex-direction: column; align-items: flex-start; gap: 18px; }
  .score-box { width: 92px; height: 92px; border-radius: 22px; }
  .score-box strong { font-size: 34px; }
  .review-line, .review-exp { margin-left: 0; }
  .exam-nav { align-items: stretch; }
  .exam-actions { justify-content: flex-end; }
}

@media (prefers-reduced-motion: reduce) {
  .g-btn, .option, .q-dot, .exam-progress span { transition: none; }
  .spinner { animation-duration: 1.6s; }
}
</style>
