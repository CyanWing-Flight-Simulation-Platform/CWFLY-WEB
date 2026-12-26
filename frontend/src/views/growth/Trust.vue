<template>
  <GrowthShell>
    <div class="trust">
      <header class="trust-hero">
        <div class="trust-hero__copy">
          <p class="eyebrow">TRUST &amp; TRANSPARENCY</p>
          <h1>信任中心</h1>
          <p class="trust-lead">
            制度、名录、变更与系统状态，集中公开展示。我们只公开应当公开的信息：不展示证件号、真实姓名、邮箱、QQ 或坐标等个人敏感信息。
          </p>
        </div>
        <aside class="trust-hero__aside" aria-label="公开原则">
          <span class="hero-chip"><i aria-hidden="true"></i>公开 · 可查 · 可申诉</span>
          <p>公开信息以站内最新发布版本为准。如发现记录有误，可提交申诉，由复核人跟进处理。</p>
        </aside>
      </header>

      <div class="trust-tabs" role="tablist" aria-label="信任中心栏目">
        <button
          v-for="tab in TABS"
          :key="tab.key"
          type="button"
          role="tab"
          class="trust-tab"
          :class="{ 'is-active': activeTab === tab.key }"
          :aria-selected="activeTab === tab.key"
          @click="switchTab(tab.key)"
        >
          <i class="trust-tab__mark" aria-hidden="true"></i>
          {{ tab.label }}
        </button>
      </div>

      <!-- ============================ 制度文档 ============================ -->
      <section v-if="activeTab === 'docs'" class="trust-pane" role="tabpanel" aria-label="制度文档">
        <div class="pane-head">
          <div>
            <h2>制度文档</h2>
            <p>每个 slug 只展示最新已发布版本；点击左侧条目，在此阅读纯文本正文。</p>
          </div>
          <button type="button" class="tbtn" :disabled="docsLoading" @click="loadDocs(true)">
            {{ docsLoading ? '读取中…' : '刷新' }}
          </button>
        </div>

        <div v-if="docsError" class="notice notice--error" role="alert">
          <strong>制度列表读取失败</strong>
          <p>{{ docsError }}</p>
          <button type="button" class="tbtn tbtn--sm" @click="loadDocs(true)">重试</button>
        </div>

        <div v-if="docsLoading && !docs.length" class="loading-row" role="status">正在读取已发布制度…</div>

        <div v-else-if="!docs.length && !docsError" class="empty">
          <span class="empty-mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
              <polyline points="14 2 14 8 20 8" />
              <line x1="8" y1="13" x2="16" y2="13" />
              <line x1="8" y1="17" x2="13" y2="17" />
            </svg>
          </span>
          <strong>暂无已发布制度</strong>
          <p>制度文档发布后会展示在这里；在此之前，请以站内公告与活动规则为准。</p>
        </div>

        <div v-else-if="docs.length" class="docs-layout">
          <ul class="doc-list" aria-label="已发布制度列表">
            <li v-for="d in docs" :key="d.id || d.slug">
              <button
                type="button"
                class="doc-item"
                :class="{ 'is-active': selectedSlug === d.slug }"
                :aria-pressed="selectedSlug === d.slug"
                @click="openDoc(d)"
              >
                <span class="doc-item__meta">
                  <span v-if="d.category" class="tag">{{ d.category }}</span>
                  <span class="doc-item__ver">v{{ d.version || '—' }}</span>
                </span>
                <strong>{{ d.title || d.slug }}</strong>
                <span v-if="d.excerpt" class="doc-item__excerpt">{{ d.excerpt }}</span>
                <span class="doc-item__date">生效 {{ fmtDate(d.effectiveAt, '待定') }}</span>
              </button>
            </li>
          </ul>

          <article class="doc-reader" aria-live="polite">
            <div v-if="detailLoading" class="loading-row">正在读取制度正文…</div>
            <div v-else-if="detailError" class="notice notice--error" role="alert">
              <strong>正文读取失败</strong>
              <p>{{ detailError }}</p>
              <button type="button" class="tbtn tbtn--sm" @click="openDoc(selectedDoc || {}, true)">重试</button>
            </div>
            <template v-else-if="activeDoc">
              <header class="doc-reader__head">
                <p class="eyebrow">POLICY DOCUMENT</p>
                <h3>{{ activeDoc.title || activeDoc.slug }}</h3>
                <div class="doc-reader__meta">
                  <span v-if="activeDoc.category" class="tag">{{ activeDoc.category }}</span>
                  <span>版本 <strong>{{ activeDoc.version || '—' }}</strong></span>
                  <span>生效日期 <strong>{{ fmtDate(activeDoc.effectiveAt, '待定') }}</strong></span>
                  <span v-if="activeDoc.publishedAt">发布 {{ fmtDateTime(activeDoc.publishedAt) }}</span>
                </div>
              </header>
              <div v-if="activeDoc.changelog" class="doc-changelog">
                <span>变更说明</span>
                <p>{{ activeDoc.changelog }}</p>
              </div>
              <pre v-if="activeDoc.contentMd" class="doc-body">{{ activeDoc.contentMd }}</pre>
              <p v-else class="doc-body doc-body--empty">该制度暂无正文内容。</p>
            </template>
            <div v-else class="doc-reader__idle">
              <strong>选择左侧制度开始阅读</strong>
              <p>正文以纯文本方式呈现，保留原始换行；页面不解析 HTML，也不加载外部脚本。</p>
            </div>
          </article>
        </div>
      </section>

      <!-- ============================ 公开名录 ============================ -->
      <section v-if="activeTab === 'roster'" class="trust-pane" role="tabpanel" aria-label="公开名录">
        <div class="pane-head">
          <div>
            <h2>公开名录</h2>
            <p>仅展示成员公开的显示名、角色与当前有效资格，不包含联系方式或其他个人敏感信息。</p>
          </div>
          <button type="button" class="tbtn" :disabled="rosterLoading" @click="loadRoster(true)">
            {{ rosterLoading ? '读取中…' : '刷新' }}
          </button>
        </div>

        <div class="roster-tools">
          <label class="search-field">
            <span class="sr-only">按显示名或角色筛选</span>
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
              <circle cx="11" cy="11" r="8" />
              <line x1="21" y1="21" x2="16.65" y2="16.65" />
            </svg>
            <input v-model="rosterQuery" type="search" placeholder="按显示名或角色筛选" />
          </label>
          <span v-if="roster.length" class="roster-count">共 {{ roster.length }} 位成员 · 当前显示 {{ filteredRoster.length }} 位</span>
        </div>

        <div v-if="rosterError" class="notice notice--error" role="alert">
          <strong>公开名录读取失败</strong>
          <p>{{ rosterError }}</p>
          <button type="button" class="tbtn tbtn--sm" @click="loadRoster(true)">重试</button>
        </div>

        <div v-if="rosterLoading && !roster.length" class="loading-row" role="status">正在读取公开名录…</div>

        <div v-else-if="!roster.length && !rosterError" class="empty">
          <span class="empty-mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
              <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
              <circle cx="9" cy="7" r="4" />
              <path d="M23 21v-2a4 4 0 0 0-3-3.87" />
              <path d="M16 3.13a4 4 0 0 1 0 7.75" />
            </svg>
          </span>
          <strong>暂无公开名录</strong>
          <p>目前没有可公开展示的有效资格记录。</p>
        </div>

        <div v-else-if="roster.length && !filteredRoster.length" class="empty empty--small">
          <strong>没有匹配的成员</strong>
          <p>换一个关键词试试，或清除筛选查看全部成员。</p>
          <button type="button" class="tbtn tbtn--sm" @click="rosterQuery = ''">清除筛选</button>
        </div>

        <ul v-else-if="filteredRoster.length" class="roster-grid">
          <li v-for="(m, i) in filteredRoster" :key="(m.displayName || 'member') + '-' + i" class="roster-card">
            <div class="roster-card__top">
              <span class="avatar" aria-hidden="true">{{ initialOf(m.displayName) }}</span>
              <div class="roster-card__who">
                <strong>{{ m.displayName || '未命名成员' }}</strong>
                <span class="roster-role">{{ m.roleLabel || '成员' }}</span>
              </div>
            </div>
            <ul class="qual-list" aria-label="有效资格">
              <li v-for="(q, qi) in normalizedQuals(m.qualifications)" :key="qi" class="qual-chip">
                <span>{{ qualificationLabel(q.qualification) }}</span>
                <small v-if="q.scope">{{ q.scope }}</small>
              </li>
            </ul>
          </li>
        </ul>
      </section>

      <!-- ============================ 更新日志 ============================ -->
      <section v-if="activeTab === 'changelog'" class="trust-pane" role="tabpanel" aria-label="更新日志">
        <div class="pane-head">
          <div>
            <h2>更新日志</h2>
            <p>规则、功能与治理调整的公开记录，按发布时间由近到远排列。</p>
          </div>
          <button type="button" class="tbtn" :disabled="changelogLoading" @click="loadChangelog(true)">
            {{ changelogLoading ? '读取中…' : '刷新' }}
          </button>
        </div>

        <div v-if="changelogError" class="notice notice--error" role="alert">
          <strong>更新日志读取失败</strong>
          <p>{{ changelogError }}</p>
          <button type="button" class="tbtn tbtn--sm" @click="loadChangelog(true)">重试</button>
        </div>

        <div v-if="changelogLoading && !changes.length" class="loading-row" role="status">正在读取更新日志…</div>

        <div v-else-if="!changes.length && !changelogError" class="empty">
          <span class="empty-mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
              <circle cx="12" cy="12" r="9" />
              <polyline points="12 7 12 12 15.5 14" />
            </svg>
          </span>
          <strong>暂无更新日志</strong>
          <p>有新的规则或功能变更时，会在这里公开记录。</p>
        </div>

        <ol v-else-if="changes.length" class="timeline">
          <li v-for="(c, i) in changes" :key="c.id || i" class="timeline-item">
            <span class="timeline-dot" aria-hidden="true"></span>
            <article class="timeline-card">
              <div class="timeline-head">
                <span class="ver-chip">v{{ c.version || '—' }}</span>
                <time>{{ fmtDateTime(c.publishedAt) }}</time>
              </div>
              <h3>{{ c.title || '未命名更新' }}</h3>
              <pre v-if="c.body" class="changelog-body">{{ c.body }}</pre>
            </article>
          </li>
        </ol>
      </section>

      <!-- ============================ 系统状态 ============================ -->
      <section v-if="activeTab === 'status'" class="trust-pane" role="tabpanel" aria-label="系统状态">
        <div class="pane-head">
          <div>
            <h2>系统状态</h2>
            <p>当前运行级别、服务组件与状态事件记录；状态变更会同步更新在此。</p>
          </div>
          <button type="button" class="tbtn" :disabled="statusLoading" @click="loadStatus(true)">
            {{ statusLoading ? '读取中…' : '刷新' }}
          </button>
        </div>

        <div v-if="statusError" class="notice notice--error" role="alert">
          <strong>系统状态读取失败</strong>
          <p>{{ statusError }}</p>
          <button type="button" class="tbtn tbtn--sm" @click="loadStatus(true)">重试</button>
        </div>

        <div v-if="statusLoading && !statusView" class="loading-row" role="status">正在读取系统状态…</div>

        <template v-else-if="statusView">
          <div class="status-hero" :class="'status-hero--' + statusView.level">
            <div class="status-hero__level">
              <i class="status-dot" aria-hidden="true"></i>
              {{ levelLabel(statusView.level) }}
            </div>
            <p class="status-summary">{{ statusView.summary || '暂无状态摘要' }}</p>
            <span v-if="statusView.updatedAt" class="status-updated">最近更新 {{ fmtDateTime(statusView.updatedAt) }}</span>
          </div>

          <section class="status-section" aria-label="服务组件">
            <h3>服务组件</h3>
            <ul v-if="componentItems.length" class="component-grid">
              <li v-for="(c, i) in componentItems" :key="i" class="component-card">
                <div class="component-head">
                  <strong>{{ c.name }}</strong>
                  <span v-if="c.status" class="tag">{{ c.status }}</span>
                </div>
                <p v-if="c.detail">{{ c.detail }}</p>
              </li>
            </ul>
            <p v-else class="muted-line">暂无组件状态明细。</p>
          </section>

          <section class="status-section" aria-label="状态事件">
            <h3>状态事件 <span class="count">共 {{ statusView.incidents.length }} 条</span></h3>
            <p v-if="!statusView.incidents.length" class="muted-line">暂无已记录的状态事件。</p>
            <ul v-else class="incident-list">
              <li v-for="it in statusView.incidents" :key="it.id" class="incident-card">
                <div class="incident-head">
                  <strong>{{ it.title || '未命名事件' }}</strong>
                  <span class="incident-badges">
                    <span v-if="it.level" class="tag">{{ incidentLevelLabel(it.level) }}</span>
                    <span v-if="it.status" class="tag">{{ incidentStatusLabel(it.status) }}</span>
                  </span>
                </div>
                <p v-if="it.body" class="incident-body">{{ it.body }}</p>
                <div class="incident-times">
                  <span>开始 {{ fmtDateTime(it.startedAt) }}</span>
                  <span v-if="it.resolvedAt">恢复 {{ fmtDateTime(it.resolvedAt) }}</span>
                </div>
              </li>
            </ul>
          </section>
        </template>
      </section>

      <!-- ============================ 申诉 ============================ -->
      <section v-if="activeTab === 'appeals'" class="trust-pane" role="tabpanel" aria-label="申诉">
        <div class="pane-head">
          <div>
            <h2>申诉</h2>
            <p>对到场判定、积分、资格名录或制度执行有异议时，可在此提交并跟踪处理进度。</p>
          </div>
        </div>

        <div v-if="!loggedIn" class="login-gate glass-card">
          <span class="empty-mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
              <rect x="3" y="11" width="18" height="11" rx="2" />
              <path d="M7 11V7a5 5 0 0 1 10 0v4" />
            </svg>
          </span>
          <strong>登录后提交与查看申诉</strong>
          <p>申诉仅对当前登录账号开放，只记录申诉类别、对象与理由。请勿在理由中填写证件号、联系方式或其他敏感信息。</p>
          <router-link :to="loginTo" class="tbtn tbtn--primary">前往登录</router-link>
        </div>

        <div v-else class="appeal-layout">
          <form class="glass-card appeal-form" @submit.prevent="submitAppeal">
            <h3>提交申诉</h3>
            <p class="form-intro">请说明事实与希望复核的内容，同一账号 24 小时内最多提交 3 次。</p>

            <label class="field">
              <span>申诉类别</span>
              <select v-model="appealForm.category">
                <option v-for="c in APPEAL_CATEGORIES" :key="c" :value="c">{{ c }}</option>
              </select>
            </label>

            <label class="field">
              <span>申诉对象</span>
              <input v-model="appealForm.target" type="text" maxlength="120" placeholder="例如：活动 #12 / 某条资格记录" autocomplete="off" />
            </label>

            <label class="field">
              <span>申诉理由 <small>{{ trimmedReasonLength }}/2000（至少 10 字）</small></span>
              <textarea v-model="appealForm.reason" rows="5" maxlength="2000" placeholder="请说明事实、时间与你希望复核的内容，不要填写个人敏感信息"></textarea>
            </label>

            <div v-if="appealFormError" class="inline-error" role="alert">{{ appealFormError }}</div>
            <div v-if="appealFormNotice" class="inline-ok" role="status">{{ appealFormNotice }}</div>

            <div class="form-actions">
              <button type="submit" class="tbtn tbtn--primary" :disabled="appealSubmitting">
                {{ appealSubmitting ? '提交中…' : '提交申诉' }}
              </button>
              <span class="form-hint">提交后可在右侧查看处理进度。</span>
            </div>
          </form>

          <div class="appeal-mine">
            <div class="panel-subhead">
              <h3>我的申诉</h3>
              <button type="button" class="tbtn tbtn--sm" :disabled="appealsLoading" @click="loadMyAppeals(true)">
                {{ appealsLoading ? '读取中…' : '刷新' }}
              </button>
            </div>

            <div v-if="appealsError" class="notice notice--error" role="alert">
              <strong>我的申诉读取失败</strong>
              <p>{{ appealsError }}</p>
              <button type="button" class="tbtn tbtn--sm" @click="loadMyAppeals(true)">重试</button>
            </div>

            <div v-if="appealsLoading && !myAppeals.length" class="loading-row" role="status">正在读取我的申诉…</div>

            <div v-else-if="!myAppeals.length && !appealsError" class="empty empty--small">
              <strong>还没有提交过申诉</strong>
              <p>提交后会在这里显示处理状态与复核说明。</p>
            </div>

            <ul v-else-if="myAppeals.length" class="appeal-list">
              <li v-for="a in myAppeals" :key="a.id" class="appeal-card glass-card">
                <div class="appeal-card__head">
                  <span class="tag">{{ a.category || '申诉' }}</span>
                  <span class="pill" :class="'pill--' + appealTone(a.status)">{{ appealStatusLabel(a.status) }}</span>
                </div>
                <p class="appeal-target">对象：<strong>{{ a.target || '—' }}</strong></p>
                <p class="appeal-reason">{{ a.reason }}</p>
                <div v-if="a.resolution" class="appeal-resolution">
                  <span>处理说明</span>
                  <p>{{ a.resolution }}</p>
                </div>
                <div class="appeal-times">
                  <span>提交 {{ fmtDateTime(a.createdAt) }}</span>
                  <span v-if="a.reviewedAt">处理 {{ fmtDateTime(a.reviewedAt) }}</span>
                </div>
              </li>
            </ul>
          </div>
        </div>
      </section>
    </div>
  </GrowthShell>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import GrowthShell from '@/components/growth/GrowthShell.vue'
import { growthApi } from '@/api'
import {
  dataOf,
  errText,
  fmtDate,
  fmtDateTime,
  isLoggedIn,
  listOf,
  qualificationLabel
} from './_shared'

const TABS = [
  { key: 'docs', label: '制度文档' },
  { key: 'roster', label: '公开名录' },
  { key: 'changelog', label: '更新日志' },
  { key: 'status', label: '系统状态' },
  { key: 'appeals', label: '申诉' }
]

const APPEAL_CATEGORIES = ['活动到场与积分', '首连与豁免', 'ATC 学院', '资格与名录', '制度执行', '其他']
const APPEAL_STATUS = {
  pending: { label: '待处理', tone: 'warn' },
  accepted: { label: '已受理', tone: 'success' },
  rejected: { label: '已驳回', tone: 'muted' }
}
const STATUS_LEVEL = {
  operational: '运行正常',
  degraded: '部分服务降级',
  maintenance: '计划维护'
}
const INCIDENT_STATUS = {
  investigating: '调查中',
  identified: '已定位',
  monitoring: '观察中',
  resolved: '已恢复'
}
const INCIDENT_LEVEL = {
  info: '提示',
  minor: '轻微',
  major: '重大',
  critical: '严重',
  maintenance: '维护',
  degraded: '降级',
  operational: '正常'
}

const activeTab = ref('docs')
const loggedIn = ref(false)
const loginTo = computed(() => ({ path: '/login', query: { redirect: '/trust' } }))

/* ---------------------------- 制度文档 ---------------------------- */
const docs = ref([])
const docsLoading = ref(false)
const docsError = ref('')
const docsLoaded = ref(false)
const selectedSlug = ref('')
const selectedDoc = ref(null)
const activeDoc = ref(null)
const detailLoading = ref(false)
const detailError = ref('')
let docReq = 0

async function openDoc(d, force = false) {
  const slug = d && d.slug
  if (!slug) return
  if (!force && selectedSlug.value === slug && activeDoc.value && !detailError.value) return
  const req = ++docReq
  selectedDoc.value = d
  selectedSlug.value = slug
  detailLoading.value = true
  detailError.value = ''
  try {
    const r = await growthApi.trustDoc(slug)
    if (req !== docReq) return
    const detail = dataOf(r)
    if (!detail || typeof detail !== 'object' || Array.isArray(detail)) {
      throw new Error('未找到已发布正文')
    }
    activeDoc.value = detail
  } catch (e) {
    if (req !== docReq) return
    activeDoc.value = null
    detailError.value = errText(e)
  } finally {
    if (req === docReq) detailLoading.value = false
  }
}

async function loadDocs(force = false) {
  if (docsLoading.value) return
  if (docsLoaded.value && !force) return
  docsLoading.value = true
  docsError.value = ''
  try {
    const r = await growthApi.trustDocs()
    docs.value = listOf(r, 'docs')
    docsLoaded.value = true
    if (!docs.value.length) {
      selectedSlug.value = ''
      selectedDoc.value = null
      activeDoc.value = null
      detailError.value = ''
      return
    }
    const stillThere = docs.value.find((d) => d.slug === selectedSlug.value)
    if (stillThere) {
      selectedDoc.value = stillThere
    } else {
      selectedSlug.value = ''
      activeDoc.value = null
      await openDoc(docs.value[0])
    }
  } catch (e) {
    docsError.value = errText(e)
  } finally {
    docsLoading.value = false
  }
}

/* ---------------------------- 公开名录 ---------------------------- */
const roster = ref([])
const rosterLoading = ref(false)
const rosterError = ref('')
const rosterLoaded = ref(false)
const rosterQuery = ref('')

const filteredRoster = computed(() => {
  const q = rosterQuery.value.trim().toLowerCase()
  if (!q) return roster.value
  return roster.value.filter((m) =>
    String(m.displayName || '').toLowerCase().includes(q) ||
    String(m.roleLabel || '').toLowerCase().includes(q)
  )
})

function normalizedQuals(raw) {
  if (!Array.isArray(raw)) return []
  return raw
    .map((q) => {
      if (typeof q === 'string') return { qualification: q, scope: '' }
      return { qualification: (q && (q.qualification || q.key)) || '', scope: (q && q.scope) || '' }
    })
    .filter((q) => q.qualification)
}

function initialOf(name) {
  const text = String(name || '').trim()
  return text ? text.slice(0, 1).toUpperCase() : '·'
}

async function loadRoster(force = false) {
  if (rosterLoading.value) return
  if (rosterLoaded.value && !force) return
  rosterLoading.value = true
  rosterError.value = ''
  try {
    const r = await growthApi.trustRoster()
    roster.value = listOf(r, 'roster')
    rosterLoaded.value = true
  } catch (e) {
    rosterError.value = errText(e)
  } finally {
    rosterLoading.value = false
  }
}

/* ---------------------------- 更新日志 ---------------------------- */
const changes = ref([])
const changelogLoading = ref(false)
const changelogError = ref('')
const changelogLoaded = ref(false)

async function loadChangelog(force = false) {
  if (changelogLoading.value) return
  if (changelogLoaded.value && !force) return
  changelogLoading.value = true
  changelogError.value = ''
  try {
    const r = await growthApi.trustChangelog()
    changes.value = listOf(r, 'releases', 'changelog', 'items')
    changelogLoaded.value = true
  } catch (e) {
    changelogError.value = errText(e)
  } finally {
    changelogLoading.value = false
  }
}

/* ---------------------------- 系统状态 ---------------------------- */
const statusRaw = ref(null)
const statusLoading = ref(false)
const statusError = ref('')
const statusLoaded = ref(false)

const statusView = computed(() => {
  const d = statusRaw.value
  if (!d || typeof d !== 'object') return null
  return {
    level: d.level || 'operational',
    summary: d.summary || '',
    updatedAt: d.updatedAt || '',
    components: d.components,
    incidents: Array.isArray(d.incidents) ? d.incidents : []
  }
})

const componentItems = computed(() => {
  const view = statusView.value
  if (!view) return []
  const raw = view.components
  const out = []
  if (Array.isArray(raw)) {
    raw.forEach((c, i) => {
      if (c == null) return
      if (typeof c === 'string') {
        out.push({ name: c, status: '', detail: '' })
        return
      }
      if (typeof c === 'object') {
        out.push({
          name: String(c.name || c.label || c.component || c.key || `组件 ${i + 1}`),
          status: String(c.status || c.state || c.level || ''),
          detail: String(c.detail || c.description || c.message || c.summary || '')
        })
      }
    })
  } else if (raw && typeof raw === 'object') {
    for (const [key, value] of Object.entries(raw)) {
      if (value && typeof value === 'object') {
        out.push({
          name: key,
          status: String(value.status || value.state || value.level || ''),
          detail: String(value.detail || value.description || value.message || value.summary || '')
        })
      } else {
        out.push({ name: key, status: String(value ?? ''), detail: '' })
      }
    }
  }
  return out
})

function levelLabel(level) {
  return STATUS_LEVEL[level] || level || '未知状态'
}

function incidentStatusLabel(status) {
  return INCIDENT_STATUS[status] || status || '未知'
}

function incidentLevelLabel(level) {
  return INCIDENT_LEVEL[level] || level || '事件'
}

async function loadStatus(force = false) {
  if (statusLoading.value) return
  if (statusLoaded.value && !force) return
  statusLoading.value = true
  statusError.value = ''
  try {
    const r = await growthApi.trustStatus()
    const d = dataOf(r)
    statusRaw.value = d && typeof d === 'object' && !Array.isArray(d) ? d : {}
    statusLoaded.value = true
  } catch (e) {
    statusError.value = errText(e)
  } finally {
    statusLoading.value = false
  }
}

/* ---------------------------- 申诉（仅登录） ---------------------------- */
const appealForm = reactive({ category: APPEAL_CATEGORIES[0], target: '', reason: '' })
const appealFormError = ref('')
const appealFormNotice = ref('')
const appealSubmitting = ref(false)
const myAppeals = ref([])
const appealsLoading = ref(false)
const appealsError = ref('')
const appealsLoaded = ref(false)

const trimmedReasonLength = computed(() => appealForm.reason.trim().length)

function appealStatusLabel(status) {
  return (APPEAL_STATUS[status] && APPEAL_STATUS[status].label) || status || '未知状态'
}

function appealTone(status) {
  return (APPEAL_STATUS[status] && APPEAL_STATUS[status].tone) || 'muted'
}

async function loadMyAppeals(force = false) {
  if (!isLoggedIn()) return
  if (appealsLoading.value) return
  if (appealsLoaded.value && !force) return
  appealsLoading.value = true
  appealsError.value = ''
  try {
    const r = await growthApi.trustAppealsMy()
    myAppeals.value = listOf(r, 'appeals')
    appealsLoaded.value = true
  } catch (e) {
    appealsError.value = errText(e)
  } finally {
    appealsLoading.value = false
  }
}

async function submitAppeal() {
  appealFormError.value = ''
  appealFormNotice.value = ''
  const category = appealForm.category
  const target = appealForm.target.trim()
  const reason = appealForm.reason.trim()
  if (!category) {
    appealFormError.value = '请选择申诉类别'
    return
  }
  if (!target) {
    appealFormError.value = '请填写申诉对象'
    return
  }
  if (reason.length < 10) {
    appealFormError.value = '申诉理由至少需要 10 个字'
    return
  }
  if (reason.length > 2000) {
    appealFormError.value = '申诉理由不能超过 2000 个字'
    return
  }
  appealSubmitting.value = true
  try {
    const r = await growthApi.trustAppeal({ category, target, reason })
    appealFormNotice.value = (r && r.message) || '申诉已提交，等待处理'
    appealForm.target = ''
    appealForm.reason = ''
    await loadMyAppeals(true)
  } catch (e) {
    appealFormError.value = errText(e)
  } finally {
    appealSubmitting.value = false
  }
}

function ensureTab(tab) {
  if (tab === 'docs') loadDocs()
  else if (tab === 'roster') loadRoster()
  else if (tab === 'changelog') loadChangelog()
  else if (tab === 'status') loadStatus()
  else if (tab === 'appeals') {
    loggedIn.value = isLoggedIn()
    if (loggedIn.value) loadMyAppeals()
  }
}

function switchTab(tab) {
  if (activeTab.value === tab) return
  activeTab.value = tab
  ensureTab(tab)
}

function syncLogin() {
  const now = isLoggedIn()
  if (now === loggedIn.value) return
  loggedIn.value = now
  if (now) {
    // 账号可能已切换：清空旧列表后强制重新读取，避免残留上一账号的申诉
    myAppeals.value = []
    appealsLoaded.value = false
    appealsError.value = ''
    loadMyAppeals(true)
  } else {
    myAppeals.value = []
    appealsLoaded.value = false
    appealsError.value = ''
  }
}

onMounted(() => {
  loggedIn.value = isLoggedIn()
  window.addEventListener('focus', syncLogin)
  loadDocs()
})

onBeforeUnmount(() => {
  window.removeEventListener('focus', syncLogin)
  docReq += 1
})
</script>

<style scoped>
.trust {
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
  --g-glass: rgba(255, 255, 255, 0.76);
  --g-shadow: 0 16px 48px rgba(20, 36, 60, 0.06), 0 2px 8px rgba(20, 36, 60, 0.035);
  --g-shadow-soft: 0 6px 22px rgba(20, 36, 60, 0.045);
  padding-top: 46px;
  color: var(--g-ink);
}

.trust h1,
.trust h2,
.trust h3,
.trust p {
  margin: 0;
}

.eyebrow {
  margin: 0;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.18em;
  color: var(--g-blue);
}

/* ---------------------------- Hero ---------------------------- */
.trust-hero {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(0, 0.65fr);
  gap: 44px;
  align-items: end;
  margin-bottom: 40px;
}

.trust-hero h1 {
  margin: 14px 0 16px;
  font-size: clamp(38px, 5vw, 58px);
  line-height: 1.12;
  letter-spacing: -0.04em;
  font-weight: 700;
  color: var(--g-ink);
}

.trust-lead {
  max-width: 640px;
  font-size: 15.5px;
  line-height: 1.9;
  color: var(--g-ink-2);
}

.trust-hero__aside {
  padding: 24px 26px;
  border-radius: 24px;
  border: 1px solid var(--g-line);
  background: var(--g-glass);
  -webkit-backdrop-filter: blur(22px) saturate(140%);
  backdrop-filter: blur(22px) saturate(140%);
  box-shadow: var(--g-shadow-soft);
}

.hero-chip {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 12px;
  border-radius: 999px;
  background: #fff;
  border: 1px solid var(--g-line);
  font-size: 12.5px;
  font-weight: 600;
  color: var(--g-ink);
}

.hero-chip i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--g-ok);
  box-shadow: 0 0 0 4px rgba(28, 122, 69, 0.1);
}

.trust-hero__aside p {
  margin-top: 12px;
  font-size: 13px;
  line-height: 1.8;
  color: var(--g-ink-2);
}

/* ---------------------------- Tabs ---------------------------- */
.trust-tabs {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 100%;
  padding: 6px;
  border-radius: 999px;
  border: 1px solid var(--g-line);
  background: rgba(255, 255, 255, 0.68);
  -webkit-backdrop-filter: blur(22px) saturate(150%);
  backdrop-filter: blur(22px) saturate(150%);
  box-shadow: 0 8px 28px rgba(20, 36, 60, 0.045);
  overflow-x: auto;
  scrollbar-width: none;
}

.trust-tabs::-webkit-scrollbar {
  display: none;
}

.trust-tab {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 40px;
  padding: 9px 20px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--g-ink-2);
  font-family: inherit;
  font-size: 14px;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition: color 0.2s ease, background-color 0.2s ease, box-shadow 0.2s ease;
}

.trust-tab:hover {
  color: var(--g-ink);
  background: rgba(255, 255, 255, 0.7);
}

.trust-tab.is-active {
  color: var(--g-blue);
  font-weight: 600;
  background: #fff;
  box-shadow: 0 6px 18px rgba(20, 36, 60, 0.08), inset 0 1px 0 rgba(255, 255, 255, 0.9);
}

.trust-tab:focus-visible {
  outline: 2px solid var(--g-blue);
  outline-offset: 2px;
}

.trust-tab__mark {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: rgba(20, 28, 40, 0.18);
  transition: background-color 0.2s ease, box-shadow 0.2s ease;
}

.trust-tab.is-active .trust-tab__mark {
  background: var(--g-blue);
  box-shadow: 0 0 0 4px rgba(0, 113, 227, 0.1);
}

/* ---------------------------- Pane ---------------------------- */
.trust-pane {
  margin-top: 34px;
}

.pane-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 24px;
  margin-bottom: 22px;
}

.pane-head h2 {
  margin: 0 0 8px;
  font-size: clamp(23px, 2.4vw, 28px);
  font-weight: 650;
  letter-spacing: -0.025em;
  color: var(--g-ink);
}

.pane-head p:not(.eyebrow) {
  max-width: 620px;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--g-ink-3);
}

/* ---------------------------- Buttons ---------------------------- */
.tbtn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 40px;
  padding: 9px 20px;
  border-radius: 999px;
  border: 1px solid var(--g-line-strong);
  background: rgba(255, 255, 255, 0.8);
  color: var(--g-ink);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.4;
  white-space: nowrap;
  text-decoration: none;
  cursor: pointer;
  transition: border-color 0.2s ease, color 0.2s ease, background-color 0.2s ease, box-shadow 0.2s ease;
}

.tbtn:hover:not(:disabled) {
  border-color: rgba(0, 113, 227, 0.32);
  color: var(--g-blue);
  background: #fff;
  text-decoration: none;
}

.tbtn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.tbtn:focus-visible {
  outline: 2px solid var(--g-blue);
  outline-offset: 2px;
}

.tbtn--sm {
  min-height: 34px;
  padding: 6px 15px;
  font-size: 12.5px;
}

.tbtn--primary {
  border-color: transparent;
  background: var(--g-blue);
  color: #fff;
  box-shadow: 0 8px 22px rgba(0, 113, 227, 0.2), inset 0 1px 0 rgba(255, 255, 255, 0.22);
}

.tbtn--primary:hover:not(:disabled) {
  background: var(--g-blue-dark);
  border-color: transparent;
  color: #fff;
}

/* ---------------------------- Shared bits ---------------------------- */
.glass-card {
  border-radius: 24px;
  border: 1px solid var(--g-line);
  background: rgba(255, 255, 255, 0.72);
  -webkit-backdrop-filter: blur(24px) saturate(140%);
  backdrop-filter: blur(24px) saturate(140%);
  box-shadow: var(--g-shadow-soft);
}

.tag {
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  border-radius: 999px;
  background: rgba(20, 28, 40, 0.05);
  color: var(--g-ink-2);
  font-size: 11.5px;
  line-height: 1.6;
  white-space: nowrap;
}

.pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 10px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 500;
  line-height: 1.6;
  white-space: nowrap;
}

.pill--warn {
  color: var(--g-warn);
  background: var(--g-warn-bg);
}

.pill--success {
  color: var(--g-ok);
  background: var(--g-ok-bg);
}

.pill--muted {
  color: var(--g-ink-2);
  background: rgba(20, 28, 40, 0.055);
}

.pill--danger {
  color: var(--g-danger);
  background: var(--g-danger-bg);
}

.notice {
  padding: 13px 16px;
  border-radius: 14px;
  font-size: 13px;
  line-height: 1.7;
  margin-bottom: 16px;
}

.notice strong {
  display: block;
  font-weight: 600;
}

.notice p {
  margin-top: 2px;
}

.notice .tbtn {
  margin-top: 10px;
}

.notice--error {
  color: var(--g-danger);
  background: var(--g-danger-bg);
  border: 1px solid rgba(179, 38, 30, 0.16);
}

.notice--error p {
  color: var(--g-ink-2);
}

.loading-row {
  padding: 30px 4px;
  font-size: 13.5px;
  color: var(--g-ink-3);
}

.muted-line {
  font-size: 13px;
  line-height: 1.8;
  color: var(--g-ink-3);
}

.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  padding: 56px 20px 50px;
  border-radius: 26px;
  border: 1px dashed var(--g-line-strong);
  background: rgba(255, 255, 255, 0.62);
}

.empty-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 54px;
  height: 54px;
  margin-bottom: 16px;
  border-radius: 18px;
  color: var(--g-blue);
  background: var(--g-blue-soft);
}

.empty strong {
  font-size: 16px;
  font-weight: 600;
  color: var(--g-ink);
}

.empty p {
  max-width: 400px;
  margin: 8px 0 16px;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--g-ink-2);
}

.empty--small {
  padding: 34px 16px 30px;
}

.empty--small strong {
  font-size: 14.5px;
}

.empty--small p {
  font-size: 12.5px;
  margin-bottom: 12px;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

/* ---------------------------- 制度文档 ---------------------------- */
.docs-layout {
  display: grid;
  grid-template-columns: minmax(250px, 0.82fr) minmax(0, 1.55fr);
  gap: 22px;
  align-items: start;
}

.doc-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.doc-item {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  width: 100%;
  padding: 18px 20px;
  border: 1px solid transparent;
  border-radius: 20px;
  background: rgba(255, 255, 255, 0.52);
  color: var(--g-ink);
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  transition: background-color 0.2s ease, border-color 0.2s ease, box-shadow 0.2s ease;
}

.doc-item:hover {
  background: rgba(255, 255, 255, 0.86);
  border-color: var(--g-line);
}

.doc-item.is-active {
  background: #fff;
  border-color: var(--g-line-strong);
  box-shadow: var(--g-shadow-soft);
}

.doc-item:focus-visible {
  outline: 2px solid var(--g-blue);
  outline-offset: 2px;
}

.doc-item__meta {
  display: flex;
  align-items: center;
  gap: 8px;
}

.doc-item__ver {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--g-blue);
  letter-spacing: 0.02em;
}

.doc-item strong {
  font-size: 15px;
  font-weight: 600;
  line-height: 1.5;
  letter-spacing: -0.01em;
}

.doc-item__excerpt {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--g-ink-3);
}

.doc-item__date {
  font-size: 11.5px;
  color: var(--g-ink-3);
  font-variant-numeric: tabular-nums;
}

.doc-reader {
  min-height: 360px;
  padding: 30px 34px 34px;
  border-radius: 26px;
  border: 1px solid var(--g-line);
  background: rgba(255, 255, 255, 0.82);
  -webkit-backdrop-filter: blur(26px) saturate(140%);
  backdrop-filter: blur(26px) saturate(140%);
  box-shadow: var(--g-shadow);
}

.doc-reader__head {
  padding-bottom: 20px;
  border-bottom: 1px solid var(--g-line);
}

.doc-reader__head h3 {
  margin: 10px 0 12px;
  font-size: clamp(22px, 2.4vw, 30px);
  line-height: 1.3;
  letter-spacing: -0.03em;
  font-weight: 650;
}

.doc-reader__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 16px;
  font-size: 12.5px;
  color: var(--g-ink-3);
}

.doc-reader__meta strong {
  font-weight: 600;
  color: var(--g-ink-2);
}

.doc-changelog {
  margin-top: 20px;
  padding: 14px 18px;
  border-radius: 16px;
  background: var(--g-blue-soft);
}

.doc-changelog span {
  display: block;
  margin-bottom: 4px;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--g-blue);
}

.doc-changelog p {
  font-size: 13px;
  line-height: 1.8;
  color: var(--g-ink-2);
  white-space: pre-wrap;
  word-break: break-word;
}

.doc-body {
  margin: 24px 0 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--g-ink-2);
  font-family: inherit;
  font-size: 14.5px;
  line-height: 1.95;
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.doc-body--empty {
  color: var(--g-ink-3);
}

.doc-reader__idle {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 300px;
  text-align: center;
  padding: 20px;
}

.doc-reader__idle strong {
  font-size: 15px;
  font-weight: 600;
}

.doc-reader__idle p {
  max-width: 340px;
  margin-top: 8px;
  font-size: 13px;
  line-height: 1.8;
  color: var(--g-ink-3);
}

/* ---------------------------- 公开名录 ---------------------------- */
.roster-tools {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  margin-bottom: 20px;
}

.search-field {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  width: min(320px, 100%);
  padding: 9px 16px;
  border-radius: 999px;
  border: 1px solid var(--g-line);
  background: rgba(255, 255, 255, 0.82);
  color: var(--g-ink-3);
  transition: border-color 0.2s ease, box-shadow 0.2s ease;
}

.search-field:focus-within {
  border-color: rgba(0, 113, 227, 0.38);
  box-shadow: 0 0 0 4px rgba(0, 113, 227, 0.07);
}

.search-field input {
  flex: 1;
  min-width: 0;
  border: 0;
  padding: 0;
  background: transparent;
  color: var(--g-ink);
  font-family: inherit;
  font-size: 13.5px;
  outline: none;
}

.search-field input::placeholder {
  color: var(--g-ink-3);
}

.roster-count {
  font-size: 12.5px;
  color: var(--g-ink-3);
  font-variant-numeric: tabular-nums;
}

.roster-grid {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 16px;
}

.roster-card {
  padding: 22px 24px;
  border-radius: 22px;
  border: 1px solid var(--g-line);
  background: rgba(255, 255, 255, 0.7);
  -webkit-backdrop-filter: blur(22px) saturate(140%);
  backdrop-filter: blur(22px) saturate(140%);
  box-shadow: var(--g-shadow-soft);
  transition: transform 0.22s ease, box-shadow 0.22s ease, background-color 0.22s ease;
}

.roster-card:hover {
  transform: translateY(-2px);
  background: rgba(255, 255, 255, 0.9);
  box-shadow: 0 14px 36px rgba(20, 36, 60, 0.07);
}

.roster-card__top {
  display: flex;
  align-items: center;
  gap: 13px;
}

.avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  flex: none;
  border-radius: 50%;
  background: var(--g-blue-soft);
  color: var(--g-blue);
  font-size: 16px;
  font-weight: 650;
}

.roster-card__who {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.roster-card__who strong {
  font-size: 15px;
  font-weight: 600;
  color: var(--g-ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.roster-role {
  font-size: 12.5px;
  color: var(--g-blue);
}

.qual-list {
  list-style: none;
  margin: 16px 0 0;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.qual-chip {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  padding: 3px 10px;
  border-radius: 9px;
  background: rgba(20, 28, 40, 0.035);
  color: var(--g-ink-2);
  font-size: 12px;
  line-height: 1.6;
}

.qual-chip small {
  font-size: 10.5px;
  color: var(--g-ink-3);
}

/* ---------------------------- 更新日志 ---------------------------- */
.timeline {
  list-style: none;
  margin: 0;
  padding: 0;
  max-width: 880px;
}

.timeline-item {
  position: relative;
  padding: 0 0 18px 30px;
}

.timeline-item::before {
  content: '';
  position: absolute;
  left: 5px;
  top: 20px;
  bottom: -4px;
  width: 1px;
  background: var(--g-line);
}

.timeline-item:last-child::before {
  display: none;
}

.timeline-dot {
  position: absolute;
  left: 0;
  top: 16px;
  width: 11px;
  height: 11px;
  border-radius: 50%;
  background: #fff;
  border: 2.5px solid var(--g-blue);
  box-shadow: 0 0 0 4px rgba(0, 113, 227, 0.07);
}

.timeline-card {
  padding: 22px 26px 24px;
  border-radius: 22px;
  border: 1px solid var(--g-line);
  background: rgba(255, 255, 255, 0.74);
  -webkit-backdrop-filter: blur(22px) saturate(140%);
  backdrop-filter: blur(22px) saturate(140%);
  box-shadow: var(--g-shadow-soft);
}

.timeline-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.ver-chip {
  display: inline-flex;
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--g-blue-soft);
  color: var(--g-blue);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.timeline-head time {
  font-size: 12px;
  color: var(--g-ink-3);
  font-variant-numeric: tabular-nums;
}

.timeline-card h3 {
  margin: 12px 0 8px;
  font-size: 18px;
  font-weight: 650;
  letter-spacing: -0.015em;
  line-height: 1.45;
}

.changelog-body {
  margin: 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--g-ink-2);
  font-family: inherit;
  font-size: 13.5px;
  line-height: 1.85;
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
}

/* ---------------------------- 系统状态 ---------------------------- */
.status-hero {
  position: relative;
  padding: 28px 32px 26px;
  margin-bottom: 30px;
  border-radius: 26px;
  border: 1px solid var(--g-line);
  background: rgba(255, 255, 255, 0.78);
  -webkit-backdrop-filter: blur(24px) saturate(140%);
  backdrop-filter: blur(24px) saturate(140%);
  box-shadow: var(--g-shadow-soft);
}

.status-hero__level {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  font-size: 16px;
  font-weight: 650;
  letter-spacing: -0.01em;
}

.status-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: currentColor;
  box-shadow: 0 0 0 5px rgba(28, 122, 69, 0.1);
}

.status-hero--operational .status-hero__level {
  color: var(--g-ok);
}

.status-hero--degraded .status-hero__level {
  color: var(--g-warn);
}

.status-hero--degraded .status-dot {
  box-shadow: 0 0 0 5px rgba(255, 159, 10, 0.13);
}

.status-hero--maintenance .status-hero__level {
  color: var(--g-blue);
}

.status-hero--maintenance .status-dot {
  box-shadow: 0 0 0 5px rgba(0, 113, 227, 0.1);
}

.status-summary {
  margin: 12px 0 10px;
  font-size: 15px;
  line-height: 1.85;
  color: var(--g-ink-2);
  max-width: 760px;
}

.status-updated {
  font-size: 12px;
  color: var(--g-ink-3);
  font-variant-numeric: tabular-nums;
}

.status-section {
  margin-bottom: 30px;
}

.status-section h3 {
  display: flex;
  align-items: baseline;
  gap: 10px;
  margin: 0 0 14px;
  font-size: 18px;
  font-weight: 650;
  letter-spacing: -0.015em;
}

.status-section .count {
  font-size: 12px;
  font-weight: 400;
  color: var(--g-ink-3);
}

.component-grid {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 12px;
}

.component-card {
  padding: 16px 18px;
  border-radius: 18px;
  border: 1px solid var(--g-line);
  background: rgba(255, 255, 255, 0.68);
}

.component-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.component-head strong {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--g-ink);
}

.component-card p {
  margin-top: 6px;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--g-ink-3);
}

.incident-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.incident-card {
  padding: 18px 22px;
  border-radius: 18px;
  border: 1px solid var(--g-line);
  background: rgba(255, 255, 255, 0.66);
}

.incident-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.incident-head strong {
  font-size: 14.5px;
  font-weight: 600;
  color: var(--g-ink);
}

.incident-badges {
  display: inline-flex;
  gap: 6px;
  flex-wrap: wrap;
}

.incident-body {
  margin-top: 8px;
  font-size: 13px;
  line-height: 1.8;
  color: var(--g-ink-2);
  white-space: pre-wrap;
  word-break: break-word;
}

.incident-times {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 18px;
  margin-top: 10px;
  font-size: 11.5px;
  color: var(--g-ink-3);
  font-variant-numeric: tabular-nums;
}

/* ---------------------------- 申诉 ---------------------------- */
.login-gate {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  max-width: 620px;
  margin: 0 auto;
  padding: 48px 32px 44px;
}

.login-gate .empty-mark {
  margin-bottom: 18px;
}

.login-gate strong {
  font-size: 18px;
  font-weight: 650;
  letter-spacing: -0.015em;
}

.login-gate p {
  max-width: 440px;
  margin: 10px 0 22px;
  font-size: 13.5px;
  line-height: 1.85;
  color: var(--g-ink-2);
}

.appeal-layout {
  display: grid;
  grid-template-columns: minmax(0, 0.95fr) minmax(0, 1.05fr);
  gap: 22px;
  align-items: start;
}

.appeal-form {
  padding: 28px 30px 30px;
}

.appeal-form h3,
.appeal-mine h3 {
  margin: 0;
  font-size: 18px;
  font-weight: 650;
  letter-spacing: -0.015em;
}

.form-intro {
  margin: 8px 0 20px;
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--g-ink-3);
}

.field {
  display: flex;
  flex-direction: column;
  gap: 7px;
  margin-bottom: 16px;
}

.field > span {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--g-ink-2);
}

.field > span small {
  font-weight: 400;
  font-size: 11.5px;
  color: var(--g-ink-3);
  font-variant-numeric: tabular-nums;
}

.field input,
.field select,
.field textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 11px 14px;
  border-radius: 14px;
  border: 1px solid var(--g-line-strong);
  background: #fff;
  color: var(--g-ink);
  font-family: inherit;
  font-size: 14px;
  line-height: 1.6;
  transition: border-color 0.2s ease, box-shadow 0.2s ease;
}

.field textarea {
  resize: vertical;
  min-height: 112px;
}

.field input:focus,
.field select:focus,
.field textarea:focus {
  outline: none;
  border-color: rgba(0, 113, 227, 0.45);
  box-shadow: 0 0 0 4px rgba(0, 113, 227, 0.08);
}

.field input::placeholder,
.field textarea::placeholder {
  color: #7a7f88;
}

.inline-error {
  margin-bottom: 14px;
  padding: 10px 14px;
  border-radius: 12px;
  background: var(--g-danger-bg);
  color: var(--g-danger);
  font-size: 12.5px;
  line-height: 1.7;
}

.inline-ok {
  margin-bottom: 14px;
  padding: 10px 14px;
  border-radius: 12px;
  background: var(--g-ok-bg);
  color: var(--g-ok);
  font-size: 12.5px;
  line-height: 1.7;
}

.form-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 4px;
}

.form-hint {
  font-size: 12px;
  color: var(--g-ink-3);
}

.panel-subhead {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  margin-bottom: 14px;
}

.appeal-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.appeal-card {
  padding: 20px 22px;
}

.appeal-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.appeal-target {
  margin-top: 10px;
  font-size: 12.5px;
  color: var(--g-ink-3);
}

.appeal-target strong {
  font-weight: 600;
  color: var(--g-ink);
}

.appeal-reason {
  margin-top: 8px;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--g-ink-2);
  white-space: pre-wrap;
  word-break: break-word;
}

.appeal-resolution {
  margin-top: 12px;
  padding: 12px 14px;
  border-radius: 14px;
  background: rgba(20, 28, 40, 0.035);
}

.appeal-resolution span {
  display: block;
  margin-bottom: 3px;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--g-ink-3);
}

.appeal-resolution p {
  font-size: 13px;
  line-height: 1.75;
  color: var(--g-ink-2);
  white-space: pre-wrap;
  word-break: break-word;
}

.appeal-times {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  margin-top: 12px;
  font-size: 11.5px;
  color: var(--g-ink-3);
  font-variant-numeric: tabular-nums;
}

/* ---------------------------- Responsive ---------------------------- */
@media (max-width: 900px) {
  .trust {
    padding-top: 32px;
  }

  .trust-hero {
    grid-template-columns: 1fr;
    gap: 24px;
    margin-bottom: 30px;
  }

  .trust-hero__aside {
    max-width: 520px;
  }

  .docs-layout,
  .appeal-layout {
    grid-template-columns: 1fr;
  }

  .doc-reader {
    padding: 24px 22px 26px;
    min-height: 260px;
  }

  .trust-tabs {
    display: flex;
    width: 100%;
    box-sizing: border-box;
  }
}

@media (max-width: 600px) {
  .trust {
    padding-top: 26px;
  }

  .trust-hero h1 {
    margin: 10px 0 12px;
    font-size: 38px;
  }

  .trust-lead {
    font-size: 14px;
  }

  .trust-tab {
    padding: 8px 15px;
    font-size: 13px;
  }

  .trust-pane {
    margin-top: 26px;
  }

  .pane-head {
    flex-direction: column;
    gap: 10px;
  }

  .appeal-form {
    padding: 22px 18px 24px;
  }

  .status-hero {
    padding: 22px 20px;
  }

  .doc-reader {
    padding: 20px 18px 22px;
  }

  .timeline-card {
    padding: 18px 18px 20px;
  }

  .roster-grid {
    grid-template-columns: 1fr;
  }
}
</style>
