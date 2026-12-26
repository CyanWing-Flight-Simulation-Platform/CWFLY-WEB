<template>
  <GrowthCanvas>
    <div class="admin-growth">
      <header class="ag-head">
        <div>
          <p class="eyebrow">OPERATIONS</p>
          <h1>增长运营</h1>
          <p class="ag-lead">
            按当前账号能力开放运营工具：首连题库、活动 2.0、ATC 学院、资格治理、会话复核，以及信任文档与客户端发布。
          </p>
        </div>
        <div class="ag-head__side">
          <span v-if="who" class="ag-who">当前账号 · <strong>{{ who }}</strong></span>
          <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="accessLoading" @click="initAccess(true)">
            {{ accessLoading ? '读取中…' : '刷新权限' }}
          </button>
        </div>
      </header>

      <div v-if="flash" class="notice" :class="flash.tone === 'ok' ? 'notice--ok' : 'notice--error'" role="status">
        <p>{{ flash.text }}</p>
        <button type="button" class="notice-close" aria-label="关闭提示" @click="flash = null">×</button>
      </div>

      <div v-if="accessLoading && !accessLoaded" class="loading-row" role="status">正在读取当前账号的运营能力…</div>

      <div v-else-if="accessError" class="notice notice--error" role="alert">
        <strong>无法读取运营能力</strong>
        <p>{{ accessError }}</p>
        <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="initAccess(true)">重试</button>
      </div>

      <div v-else-if="accessLoaded && !tabs.length" class="empty">
        <span class="empty-mark" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
            <rect x="3" y="11" width="18" height="11" rx="2" />
            <path d="M7 11V7a5 5 0 0 1 10 0v4" />
          </svg>
        </span>
        <strong>当前账号暂无增长运营能力</strong>
        <p>本页按 /me/access 返回的运营能力开放。若你刚获得权限，请点击右上角「刷新权限」；仍为空请联系管理员确认能力配置。</p>
        <button type="button" class="g-btn g-btn--primary g-btn--sm" @click="initAccess(true)">刷新权限</button>
      </div>

      <template v-else-if="accessLoaded">
        <nav class="ag-tabs" role="tablist" aria-label="增长运营功能">
          <button
            v-for="tab in tabs"
            :key="tab.key"
            type="button"
            role="tab"
            class="ag-tab"
            :class="{ 'is-active': activeTab === tab.key }"
            :aria-selected="activeTab === tab.key"
            @click="activeTab = tab.key"
          >
            {{ tab.label }}
          </button>
        </nav>

        <!-- ==================================================================== -->
        <!-- 首连                                                                 -->
        <!-- ==================================================================== -->
        <section v-if="activeTab === 'onboarding'" class="ag-pane" role="tabpanel" aria-label="首连运营">
          <div class="pane-head">
            <div>
              <h2>首连与规则入门</h2>
              <p>发布题库版本、查看通过率与最近作答，并为个别账号登记豁免。</p>
            </div>
            <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="obLoading" @click="loadOnboarding(true)">
              {{ obLoading ? '读取中…' : '刷新' }}
            </button>
          </div>

          <div v-if="obError" class="notice notice--error" role="alert">
            <strong>首连数据读取失败</strong>
            <p>{{ obError }}</p>
            <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadOnboarding(true)">重试</button>
          </div>

          <div v-if="obLoading && !obOverview" class="loading-row" role="status">正在读取首连数据…</div>

          <template v-else-if="obOverview">
            <div class="stat-grid">
              <article class="stat-card">
                <span class="stat-label">当前版本</span>
                <strong class="stat-value">{{ obOverview.activeVersion ? 'v' + obOverview.activeVersion.version : '—' }}</strong>
                <small v-if="obOverview.activeVersion">
                  及格 {{ obOverview.activeVersion.passScore }} 分 · {{ obOverview.activeVersion.questionCount ?? '—' }} 题 · {{ obOverview.activeVersion.timeLimitSec }} 秒
                </small>
                <small v-else>暂无启用中的题库版本</small>
              </article>
              <article class="stat-card">
                <span class="stat-label">通过率</span>
                <strong class="stat-value">{{ obStats.passRate != null ? obStats.passRate + '%' : '—' }}</strong>
                <small>通过 {{ obStats.passedAttempts ?? 0 }} / {{ obStats.totalAttempts ?? 0 }} 次作答</small>
              </article>
              <article class="stat-card">
                <span class="stat-label">作答用户</span>
                <strong class="stat-value">{{ obStats.uniqueUsers ?? '—' }}</strong>
                <small>已通过 {{ obStats.passedUsers ?? 0 }} 人</small>
              </article>
              <article class="stat-card">
                <span class="stat-label">豁免用户</span>
                <strong class="stat-value">{{ obStats.exemptUsers ?? '—' }}</strong>
                <small>当前生效的豁免记录</small>
              </article>
            </div>

            <div class="ag-cols">
              <div class="ag-col">
                <section class="panel">
                  <div class="panel-head">
                    <div>
                      <h3>题库版本</h3>
                      <p>当前启用版本与历史版本；新版本发布后立即生效。</p>
                    </div>
                  </div>
                  <div class="table-wrap">
                    <table class="mini-table">
                      <thead>
                        <tr><th>版本</th><th>状态</th><th>及格</th><th>题数</th><th>创建时间</th></tr>
                      </thead>
                      <tbody>
                        <tr v-for="v in obVersions" :key="v.id || v.version">
                          <td><strong>{{ v.version }}</strong></td>
                          <td><span class="pill" :class="v.active ? 'pill--success' : 'pill--muted'">{{ v.active ? '启用中' : '历史版本' }}</span></td>
                          <td>{{ v.passScore }}</td>
                          <td>{{ v.questionCount ?? '—' }}</td>
                          <td>{{ fmtDateTime(v.createdAt) }}</td>
                        </tr>
                        <tr v-if="!obVersions.length"><td colspan="5" class="muted-line">暂无题库版本。</td></tr>
                      </tbody>
                    </table>
                  </div>
                </section>

                <section class="panel">
                  <div class="panel-head">
                    <div>
                      <h3>最近作答</h3>
                      <p>按作答编号倒序展示最近 {{ obAttempts.length }} 条。</p>
                    </div>
                  </div>
                  <div class="table-wrap">
                    <table class="mini-table">
                      <thead>
                        <tr><th>用户</th><th>版本</th><th>得分</th><th>结果</th><th>提交时间</th></tr>
                      </thead>
                      <tbody>
                        <tr v-for="a in obAttempts" :key="a.id">
                          <td>{{ a.username || a.cid || '—' }}</td>
                          <td>{{ a.version || '—' }}</td>
                          <td>{{ a.score ?? '—' }}</td>
                          <td><span class="pill" :class="a.passed ? 'pill--success' : 'pill--muted'">{{ a.passed ? '通过' : '未通过' }}</span></td>
                          <td>{{ fmtDateTime(a.submittedAt || a.startedAt) }}</td>
                        </tr>
                        <tr v-if="!obAttempts.length"><td colspan="5" class="muted-line">暂无作答记录。</td></tr>
                      </tbody>
                    </table>
                  </div>
                </section>

                <section class="panel">
                  <div class="panel-head">
                    <div>
                      <h3>豁免记录</h3>
                      <p>已登记豁免的账号与原因，共 {{ obExemptions.length }} 条。</p>
                    </div>
                  </div>
                  <ul v-if="obExemptions.length" class="plain-list">
                    <li v-for="x in obExemptions" :key="x.cid + '-' + (x.grantedAt || '')" class="plain-row">
                      <div>
                        <strong>{{ x.username || x.cid }}</strong>
                        <span class="plain-row__sub">CID {{ x.cid }} · 登记 {{ fmtDateTime(x.grantedAt) }}</span>
                      </div>
                      <p>{{ x.reason }}</p>
                    </li>
                  </ul>
                  <p v-else class="muted-line">暂无豁免记录。</p>
                </section>
              </div>

              <div class="ag-col">
                <form class="panel" @submit.prevent="submitObVersion">
                  <div class="panel-head">
                    <div>
                      <h3>发布新题库版本</h3>
                      <p>发布后立即成为启用版本；旧版本保留为历史记录。</p>
                    </div>
                  </div>
                  <div class="form-grid">
                    <label class="field">
                      <span>版本号</span>
                      <input v-model="obForm.version" class="inp" type="text" maxlength="32" placeholder="例如 2026.12" autocomplete="off" />
                    </label>
                    <label class="field">
                      <span>及格分（1–100）</span>
                      <input v-model.number="obForm.passScore" class="inp" type="number" min="1" max="100" />
                    </label>
                    <label class="field">
                      <span>答题时限（秒，60–3600）</span>
                      <input v-model.number="obForm.timeLimitSec" class="inp" type="number" min="60" max="3600" />
                    </label>
                    <div class="field span-2">
                      <div class="field-label">
                        <span>questions（JSON 数组，1–100 题）</span>
                        <button type="button" class="text-link" @click="fillObExample">填入示例</button>
                      </div>
                      <textarea
                        v-model="obForm.questions"
                        class="inp mono-area"
                        rows="11"
                        placeholder="粘贴 questions JSON 数组：prompt、options、correctIndex、explanation、orderNo"
                      ></textarea>
                    </div>
                  </div>
                  <div v-if="obFormError" class="inline-error" role="alert">{{ obFormError }}</div>
                  <div class="form-actions">
                    <button type="submit" class="g-btn g-btn--primary g-btn--sm" :disabled="obSubmitting">
                      {{ obSubmitting ? '发布中…' : '发布题库版本' }}
                    </button>
                    <span class="form-hint">选项 2–6 个，正确答案序号从 0 开始。</span>
                  </div>
                </form>

                <form class="panel" @submit.prevent="submitObExemption">
                  <div class="panel-head">
                    <div>
                      <h3>登记豁免</h3>
                      <p>为已具备同等规则的账号免除首连小测；操作会写入审计。</p>
                    </div>
                  </div>
                  <label class="field">
                    <span>用户 CID</span>
                    <input v-model="obExempt.cid" class="inp" type="text" maxlength="24" placeholder="例如 10001" autocomplete="off" />
                  </label>
                  <label class="field">
                    <span>豁免原因</span>
                    <textarea v-model="obExempt.reason" class="inp" rows="3" maxlength="200" placeholder="请填写可核查的豁免依据"></textarea>
                  </label>
                  <div v-if="obExemptError" class="inline-error" role="alert">{{ obExemptError }}</div>
                  <div class="form-actions">
                    <button type="submit" class="g-btn g-btn--primary g-btn--sm" :disabled="obExemptBusy">
                      {{ obExemptBusy ? '提交中…' : '授予豁免' }}
                    </button>
                  </div>
                </form>
              </div>
            </div>
          </template>
        </section>

        <!-- ==================================================================== -->
        <!-- 活动                                                                 -->
        <!-- ==================================================================== -->
        <section v-if="activeTab === 'events'" class="ag-pane" role="tabpanel" aria-label="活动运营">
          <div class="pane-head">
            <div>
              <h2>活动 2.0 运营</h2>
              <p>维护活动模板、配置生命周期与席位、查看统计、结算到场积分并处理申诉。</p>
            </div>
            <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="evLoading" @click="loadEventsTab(true)">
              {{ evLoading ? '读取中…' : '刷新活动' }}
            </button>
          </div>

          <div v-if="evError" class="notice notice--error" role="alert">
            <strong>活动数据读取失败</strong>
            <p>{{ evError }}</p>
            <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadEventsTab(true)">重试</button>
          </div>
          <div v-if="evActionError" class="notice notice--error" role="alert">
            <strong>操作未完成</strong>
            <p>{{ evActionError }}</p>
            <button type="button" class="notice-close" aria-label="关闭错误提示" @click="evActionError = ''">×</button>
          </div>

          <div v-if="evSettleResult" class="notice notice--info" role="status">
            <strong>活动 #{{ evSettleResult.eventId }} 结算完成</strong>
            <p>
              到场 {{ evSettleResult.data.eligibleCount ?? 0 }} 人（自动 {{ evSettleResult.data.autoEligibleCount ?? 0 }} 人，人工 {{ evSettleResult.data.manualCount ?? 0 }} 人），
              发放 {{ evSettleResult.data.awardedCount ?? 0 }} 笔共 {{ evSettleResult.data.awardedPoints ?? 0 }} 积分；跳过人工记录 {{ evSettleResult.data.skippedManual ?? 0 }} 条。
            </p>
            <button type="button" class="notice-close" aria-label="关闭结算结果" @click="evSettleResult = null">×</button>
          </div>

          <div v-if="evLoading && !evEvents.length && !evTemplates.length" class="loading-row" role="status">正在读取活动与模板…</div>

          <template v-else>
            <section class="panel">
              <div class="panel-head">
                <div>
                  <h3>活动列表</h3>
                  <p>共 {{ evEvents.length }} 场活动；状态只能按相邻阶段向前或取消。{{ canEventManage ? '可展开统计查看报名与到场概览。' : '' }}</p>
                </div>
              </div>

              <div v-if="!evEvents.length" class="empty empty--small">
                <strong>暂无活动</strong>
                <p>活动创建后可在此配置 2.0 规则与席位。</p>
              </div>

              <ul v-else class="event-admin-list">
                <li v-for="ev in evEvents" :key="ev.id" class="event-admin">
                  <div class="event-admin__main">
                    <div class="event-admin__title">
                      <strong>{{ ev.title || '未命名活动' }}</strong>
                      <span class="pill" :class="'pill--' + lifecycleMeta(ev.lifecycle).tone">{{ lifecycleMeta(ev.lifecycle).label }}</span>
                      <span class="id-chip">#{{ ev.id }}</span>
                    </div>
                    <p class="event-admin__meta">
                      {{ eventWhen(ev) }}
                      <template v-if="ev.dep || ev.arr"> · 航线 {{ ev.dep || '—' }} → {{ ev.arr || '—' }}</template>
                      <template v-if="ev.route"> · {{ ev.route }}</template>
                    </p>
                    <p class="event-admin__meta">
                      报名 {{ ev.registrationCount ?? 0 }} 人（飞行员 {{ ev.pilotCount ?? 0 }} · 管制 {{ ev.controllerCount ?? 0 }}）
                      · 席位 {{ Array.isArray(ev.seats) ? ev.seats.length : 0 }} 个
                      <template v-if="ev.pointsReward"> · 奖励 {{ ev.pointsReward }} 积分</template>
                      <template v-if="ev.settledAt"> · 已结算 {{ fmtDateTime(ev.settledAt) }}</template>
                    </p>
                    <p v-if="ev.lifecycle === 'legacy'" class="muted-line">旧版活动，尚未进入 2.0 生命周期；配置后将从草稿状态开始流转。</p>
                  </div>

                  <div class="action-row">
                    <template v-if="canEventManage">
                      <button
                        v-for="target in nextStates(ev.lifecycle)"
                        :key="target"
                        type="button"
                        class="g-btn g-btn--ghost g-btn--sm"
                        :disabled="!!evActionBusy"
                        @click="changeEventStatus(ev, target)"
                      >
                        {{ evActionBusy === 'status:' + ev.id + ':' + target ? '更新中…' : '→ ' + lifecycleMeta(target).label }}
                      </button>
                      <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="toggleEventStats(ev)">
                        {{ evExpandedId === ev.id ? '收起统计' : '查看统计' }}
                      </button>
                    </template>
                    <button
                      v-if="canEventSettle"
                      type="button"
                      class="g-btn g-btn--primary g-btn--sm"
                      :disabled="!!evActionBusy"
                      @click="settleEvent(ev)"
                    >
                      {{ evActionBusy === 'settle:' + ev.id ? '结算中…' : '结算到场' }}
                    </button>
                    <span v-if="!canEventManage && !canEventSettle" class="muted-line">当前账号仅可查看活动列表。</span>
                  </div>

                  <div v-if="evExpandedId === ev.id" class="event-stats">
                    <div v-if="evStatsLoadingId === ev.id" class="loading-row">正在读取活动统计…</div>
                    <div v-else-if="evStatsError" class="notice notice--error" role="alert">
                      <p>{{ evStatsError }}</p>
                      <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="fetchEventStats(ev.id)">重试</button>
                    </div>
                    <template v-else-if="evStats[ev.id]">
                      <div class="stats-grid">
                        <div class="stats-mini"><span>报名人数</span><strong>{{ evStats[ev.id].registrationCount ?? 0 }}</strong></div>
                        <div class="stats-mini"><span>参与人数</span><strong>{{ evStats[ev.id].participantCount ?? 0 }}</strong></div>
                        <div class="stats-mini"><span>到场记录</span><strong>{{ evStats[ev.id].attendanceCount ?? 0 }}</strong></div>
                        <div class="stats-mini"><span>有效到场</span><strong>{{ evStats[ev.id].eligibleCount ?? 0 }}</strong></div>
                        <div class="stats-mini"><span>自动有效</span><strong>{{ evStats[ev.id].autoEligibleCount ?? 0 }}</strong></div>
                        <div class="stats-mini"><span>人工更正</span><strong>{{ evStats[ev.id].manualCount ?? 0 }}</strong></div>
                        <div class="stats-mini"><span>自动覆盖率</span><strong>{{ evStats[ev.id].autoCoveragePct ?? 0 }}%</strong></div>
                        <div class="stats-mini"><span>已发积分</span><strong>{{ evStats[ev.id].pointsTotal ?? 0 }}</strong></div>
                        <div class="stats-mini"><span>到场阈值</span><strong>{{ evStats[ev.id].thresholdMinutes ?? '—' }} 分钟</strong></div>
                        <div class="stats-mini"><span>单人奖励</span><strong>{{ evStats[ev.id].pointsReward ?? 0 }}</strong></div>
                        <div class="stats-mini"><span>总到场时长</span><strong>{{ fmtDuration(evStats[ev.id].totalMinutes || 0) }}</strong></div>
                        <div class="stats-mini"><span>结算时间</span><strong class="small-value">{{ evStats[ev.id].settledAt ? fmtDateTime(evStats[ev.id].settledAt) : '未结算' }}</strong></div>
                      </div>
                    </template>
                  </div>
                </li>
              </ul>
            </section>

            <!-- 模板 -->
            <div class="ag-cols">
              <section class="panel">
                <div class="panel-head">
                  <div>
                    <h3>活动模板</h3>
                    <p>共 {{ evTemplates.length }} 个模板；defaults 在配置活动时作为字段默认值。</p>
                  </div>
                </div>
                <ul v-if="evTemplates.length" class="tpl-list">
                  <li v-for="t in evTemplates" :key="t.id" class="tpl-card">
                    <div class="tpl-card__head">
                      <strong>{{ t.name || '未命名模板' }}</strong>
                      <span class="pill" :class="t.active ? 'pill--success' : 'pill--muted'">{{ t.active ? '启用' : '停用' }}</span>
                    </div>
                    <p v-if="t.description" class="tpl-desc">{{ t.description }}</p>
                    <pre v-if="t.defaults && Object.keys(t.defaults).length" class="json-box">{{ prettyJson(t.defaults) }}</pre>
                  </li>
                </ul>
                <p v-else class="muted-line">暂无活动模板。</p>
              </section>

              <form v-if="canEventManage" class="panel" @submit.prevent="createEventTemplate">
                <div class="panel-head">
                  <div>
                    <h3>新建活动模板</h3>
                    <p>defaults 可放 attendanceMinMinutes、pointsReward、autoSettle 等默认字段。</p>
                  </div>
                </div>
                <label class="field">
                  <span>模板名称</span>
                  <input v-model="evTplForm.name" class="inp" type="text" maxlength="120" placeholder="例如 周末连飞标准模板" autocomplete="off" />
                </label>
                <label class="field">
                  <span>模板说明</span>
                  <textarea v-model="evTplForm.description" class="inp" rows="2" maxlength="2000" placeholder="可选：说明适用场景与默认规则"></textarea>
                </label>
                <div class="field">
                  <div class="field-label">
                    <span>defaults（JSON 对象，可选）</span>
                    <button type="button" class="text-link" @click="fillEventDefaultsExample">填入示例</button>
                  </div>
                  <textarea v-model="evTplForm.defaults" class="inp mono-area" rows="5" placeholder="留空表示无默认值；必须是 JSON 对象"></textarea>
                </div>
                <div v-if="evTplError" class="inline-error" role="alert">{{ evTplError }}</div>
                <div class="form-actions">
                  <button type="submit" class="g-btn g-btn--primary g-btn--sm" :disabled="evTplBusy">
                    {{ evTplBusy ? '创建中…' : '创建模板' }}
                  </button>
                </div>
              </form>
              <section v-else class="panel">
                <h3>新建活动模板</h3>
                <p class="muted-line">需要 event.manage 能力才能创建模板。</p>
              </section>
            </div>

            <!-- 活动配置 -->
            <section v-if="canEventManage" class="panel">
              <div class="panel-head">
                <div>
                  <h3>活动配置（2.0）</h3>
              <p>选择活动会自动载入当前配置再修改；时间、阈值、积分、模板、资格留空表示保持原值，seats 留空保持原席位、填 [] 可清空席位。</p>
                </div>
              </div>
              <div class="form-grid">
                <label class="field">
                  <span>活动</span>
                  <div class="inline-control">
                  <select v-model="evConfig.eventId" class="inp" @change="fillEventConfig">
                      <option value="">选择活动</option>
                      <option v-for="ev in evEvents" :key="ev.id" :value="String(ev.id)">#{{ ev.id }} · {{ ev.title || '未命名活动' }}（{{ lifecycleMeta(ev.lifecycle).label }}）</option>
                    </select>
                    <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="!evConfig.eventId" @click="fillEventConfig">载入所选配置</button>
                  </div>
                </label>
                <label class="field">
                  <span>绑定模板（留空保持原绑定）</span>
                  <select v-model="evConfig.templateId" class="inp">
                    <option value="">不绑定 / 保持原值</option>
                    <option v-for="t in evTemplates" :key="t.id" :value="String(t.id)">{{ t.name || '未命名模板' }}</option>
                  </select>
                </label>
                <label class="field">
                  <span>报名开始（本地时间）</span>
                  <input v-model="evConfig.registrationOpenAt" class="inp" type="datetime-local" />
                </label>
                <label class="field">
                  <span>报名截止（本地时间）</span>
                  <input v-model="evConfig.registrationCloseAt" class="inp" type="datetime-local" />
                </label>
                <label class="field">
                  <span>活动开始（本地时间）</span>
                  <input v-model="evConfig.windowStartAt" class="inp" type="datetime-local" />
                </label>
                <label class="field">
                  <span>活动结束（本地时间）</span>
                  <input v-model="evConfig.windowEndAt" class="inp" type="datetime-local" />
                </label>
                <label class="field">
                  <span>到场阈值（分钟，5–15，留空保持）</span>
                  <input v-model="evConfig.attendanceMinMinutes" class="inp" type="number" min="5" max="15" />
                </label>
                <label class="field">
                  <span>单人积分奖励（留空保持）</span>
                  <input v-model="evConfig.pointsReward" class="inp" type="number" min="0" max="100000" />
                </label>
                <label class="field">
                  <span>资格要求（留空保持原值）</span>
                  <select v-model="evConfig.qualificationRequired" class="inp">
                    <option value="">无额外资格要求</option>
                    <option v-for="q in QUALIFICATION_OPTIONS" :key="q.value" :value="q.value">{{ q.label }}</option>
                  </select>
                </label>
                <label class="check">
                  <input v-model="evConfig.autoSettle" type="checkbox" />
                  <span>活动结束后允许自动结算（autoSettle）</span>
                </label>
                <div class="field span-2">
                  <div class="field-label">
                    <span>seats（JSON 数组，可选）</span>
                    <span class="muted-line">字段：position、role、minRating、minFsdLevel、requiredQualification、capacity、sortNo</span>
                  </div>
                  <textarea v-model="evConfig.seats" class="inp mono-area" rows="6" placeholder="留空保持原席位；填 [] 清空；或载入所选活动当前配置后编辑"></textarea>
                </div>
              </div>
              <div v-if="evConfigError" class="inline-error" role="alert">{{ evConfigError }}</div>
              <div class="form-actions">
                <button type="button" class="g-btn g-btn--primary g-btn--sm" :disabled="evConfigBusy || !evConfig.eventId" @click="submitEventConfig">
                  {{ evConfigBusy ? '保存中…' : '保存活动配置' }}
                </button>
                <span class="form-hint">状态流转请使用活动列表上的阶段按钮或「结算到场」。</span>
              </div>
            </section>

            <!-- 活动申诉 -->
            <section v-if="canEventSettle" class="panel">
              <div class="panel-head">
                <div>
                  <h3>活动申诉</h3>
                  <p>受理后可补发积分（bonusPoints）；驳回不补发。处理说明必填。</p>
                </div>
                <div class="head-tools">
                  <select v-model="evAppealFilter" class="inp inp--sm" aria-label="活动申诉状态筛选" @change="loadEventAppeals">
                    <option value="pending">待处理</option>
                    <option value="accepted">已受理</option>
                    <option value="rejected">已驳回</option>
                    <option value="">全部</option>
                  </select>
                  <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="evAppealsLoading" @click="loadEventAppeals">
                    {{ evAppealsLoading ? '读取中…' : '刷新' }}
                  </button>
                </div>
              </div>

              <div v-if="evAppealsError" class="notice notice--error" role="alert">
                <p>{{ evAppealsError }}</p>
                <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadEventAppeals">重试</button>
              </div>
              <div v-if="evAppealsLoading && !evAppeals.length" class="loading-row">正在读取活动申诉…</div>
              <p v-else-if="!evAppeals.length && !evAppealsError" class="muted-line">当前筛选下没有活动申诉。</p>

              <ul v-else class="appeal-admin-list">
                <li v-for="a in evAppeals" :key="a.id" class="appeal-admin">
                  <div class="appeal-admin__head">
                    <strong>{{ a.eventTitle || '活动 #' + a.eventId }}</strong>
                    <span class="pill" :class="'pill--' + appealTone(a.status)">{{ appealLabel(a.status) }}</span>
                  </div>
                  <p class="appeal-admin__meta">
                    申诉 #{{ a.id }} · 活动 #{{ a.eventId }}
                    <template v-if="a.username || a.cid"> · {{ a.username || a.cid }}<template v-if="a.username && a.cid">（CID {{ a.cid }}）</template></template>
                    · {{ fmtDateTime(a.createdAt) }}
                  </p>
                  <p class="appeal-admin__reason">{{ a.reason || '—' }}</p>
                  <div v-if="a.resolution" class="appeal-admin__resolution">
                    <span>处理说明</span>
                    <p>{{ a.resolution }}</p>
                  </div>

                  <div v-if="a.status === 'pending' && evAppealDrafts[a.id]" class="appeal-admin__form">
                    <input v-model="evAppealDrafts[a.id].resolution" class="inp" type="text" maxlength="500" placeholder="处理说明（必填，≤500 字）" />
                    <input v-model.number="evAppealDrafts[a.id].bonusPoints" class="inp inp--num" type="number" min="0" max="100000" placeholder="补发积分" aria-label="补发积分" />
                    <button
                      type="button"
                      class="g-btn g-btn--primary g-btn--sm"
                      :disabled="!!evAppealDrafts[a.id].busy"
                      @click="resolveEventAppeal(a, 'accepted')"
                    >
                      {{ evAppealDrafts[a.id].busy === 'accepted' ? '处理中…' : '受理' }}
                    </button>
                    <button
                      type="button"
                      class="g-btn g-btn--danger g-btn--sm"
                      :disabled="!!evAppealDrafts[a.id].busy"
                      @click="resolveEventAppeal(a, 'rejected')"
                    >
                      {{ evAppealDrafts[a.id].busy === 'rejected' ? '处理中…' : '驳回' }}
                    </button>
                    <p v-if="evAppealDrafts[a.id].error" class="inline-error full-line" role="alert">{{ evAppealDrafts[a.id].error }}</p>
                  </div>
                </li>
              </ul>
            </section>
          </template>
        </section>

        <!-- ==================================================================== -->
        <!-- 学院                                                                 -->
        <!-- ==================================================================== -->
        <section v-if="activeTab === 'academy'" class="ag-pane" role="tabpanel" aria-label="ATC 学院运营">
          <div class="pane-head">
            <div>
              <h2>ATC 培养学院</h2>
              <p>查看 R3 门禁、维护学院配置与理论题库，并办理面试、预约、实习与放行复核。</p>
            </div>
            <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="acGateLoading || acAppsLoading" @click="loadAcademyTab(true)">
              刷新学院数据
            </button>
          </div>

          <div v-if="acActionError" class="notice notice--error" role="alert">
            <strong>操作未完成</strong>
            <p>{{ acActionError }}</p>
            <button type="button" class="notice-close" aria-label="关闭错误提示" @click="acActionError = ''">×</button>
          </div>

          <!-- 仅 atc.release：按申请编号签批 -->
          <section v-if="!canAcademyManage" class="panel">
            <div class="panel-head">
              <div>
                <h3>放行签批（按申请编号）</h3>
                <p>当前账号只有 atc.release 能力，没有 atc.academy.manage，无法查看题库与申请列表；可凭申请编号直接签批。</p>
              </div>
            </div>
            <div v-if="!canRelease" class="warn-line">当前账号缺少 atc.release 能力，无法进行放行签批。</div>
            <div v-else-if="!canSignRelease" class="warn-line">
              放行签批需要当前有效的 atc.examiner 或 atc.instructor 资格；你的账号具备 atc.release，但未检测到有效教员/考官资格。
            </div>
            <div class="form-grid">
              <label class="field">
                <span>申请编号</span>
                <input v-model="acReleaseOnly.appId" class="inp" type="text" inputmode="numeric" placeholder="例如 12" autocomplete="off" />
              </label>
              <label class="field">
                <span>放行资格</span>
                <select v-model="acReleaseOnly.qualification" class="inp">
                  <option v-for="q in SEAT_QUAL_OPTIONS" :key="q.value" :value="q.value">{{ q.label }}</option>
                </select>
              </label>
              <label class="field span-2">
                <span>签批备注（可选）</span>
                <input v-model="acReleaseOnly.note" class="inp" type="text" maxlength="1000" placeholder="补充说明，将记录在签批记录中" />
              </label>
            </div>
            <div class="form-actions">
              <button type="button" class="g-btn g-btn--primary g-btn--sm" :disabled="!canSignRelease || !!acActionBusy" @click="submitReleaseOnly">
                {{ acActionBusy === 'release-only' ? '提交中…' : '签批放行' }}
              </button>
              <span class="form-hint">需两名不同的有效教员/考官签批，且非申请人本人；放行后授予对应席位资格。</span>
            </div>
          </section>

          <template v-if="canAcademyManage">
            <!-- Gate -->
            <section class="panel">
              <div class="panel-head">
                <div>
                  <h3>R3 门禁状态</h3>
                  <p>四项条件全部满足才会开放：已启用、至少 1 名有效教员、至少 1 名有效考官、有效理论题数量达到下限。</p>
                </div>
                <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="acGateLoading" @click="loadAcademyGate">
                  {{ acGateLoading ? '读取中…' : '刷新门禁' }}
                </button>
              </div>
              <div v-if="acGateError" class="notice notice--error" role="alert">
                <p>{{ acGateError }}</p>
                <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadAcademyGate">重试</button>
              </div>
              <div v-if="acGateLoading && !acGate" class="loading-row">正在检查 R3 门禁…</div>
              <template v-else-if="acGate">
                <div class="gate" :class="acGate.open ? 'gate--open' : 'gate--closed'">
                  <div class="gate__head">
                    <strong>{{ acGate.open ? 'R3 门禁已开放' : 'R3 尚未开放' }}</strong>
                    <span class="pill" :class="acGate.open ? 'pill--success' : 'pill--warn'">{{ acGate.open ? '已开放' : '未开放' }}</span>
                  </div>
                  <ul v-if="!acGate.open && (acGate.reasons || []).length" class="gate-reasons">
                    <li v-for="(r, i) in acGate.reasons" :key="i">{{ r }}</li>
                  </ul>
                  <p v-else-if="acGate.open" class="muted-line">学员现在可以提交申请、参加理论考试与预约培训。</p>
                  <div class="gate-counts">
                    <span>教员 <strong>{{ acGate.instructorCount ?? 0 }}</strong> 名</span>
                    <span>考官 <strong>{{ acGate.examinerCount ?? 0 }}</strong> 名</span>
                    <span>有效理论题 <strong>{{ acGate.theoryQuestionCount ?? 0 }}</strong> / 下限 {{ acGate.minTheoryQuestions ?? '—' }}</span>
                    <span>开关 <strong>{{ acGate.settings && acGate.settings.enabled ? '已启用' : '未启用' }}</strong></span>
                  </div>
                </div>
              </template>
            </section>

            <!-- 配置 + 题库 -->
            <div class="ag-cols">
              <form class="panel" @submit.prevent="submitAcConfig">
                <div class="panel-head">
                  <div>
                    <h3>学院配置</h3>
                    <p>修改后立即生效；开放状态由门禁实时计算。</p>
                  </div>
                </div>
                <label class="check">
                  <input v-model="acConfig.enabled" type="checkbox" />
                  <span>启用 ATC 培养学院（R3 开关）</span>
                </label>
                <div class="form-grid">
                  <label class="field">
                    <span>理论及格分（1–100）</span>
                    <input v-model.number="acConfig.passScore" class="inp" type="number" min="1" max="100" />
                  </label>
                  <label class="field">
                    <span>最少理论题数（1–500）</span>
                    <input v-model.number="acConfig.minTheoryQuestions" class="inp" type="number" min="1" max="500" />
                  </label>
                  <label class="field">
                    <span>最低飞行时长（分钟）</span>
                    <input v-model.number="acConfig.minPilotMinutes" class="inp" type="number" min="0" max="100000" />
                  </label>
                  <label class="field">
                    <span>最低账号年龄（小时）</span>
                    <input v-model.number="acConfig.minAccountAgeHours" class="inp" type="number" min="0" max="100000" />
                  </label>
                  <label class="field">
                    <span>最低实习时长（分钟）</span>
                    <input v-model.number="acConfig.minInternshipMinutes" class="inp" type="number" min="0" max="1000000" />
                  </label>
                </div>
                <div v-if="acConfigError" class="inline-error" role="alert">{{ acConfigError }}</div>
                <div class="form-actions">
                  <button type="submit" class="g-btn g-btn--primary g-btn--sm" :disabled="acConfigBusy">
                    {{ acConfigBusy ? '保存中…' : '保存学院配置' }}
                  </button>
                </div>
              </form>

              <section class="panel">
                <div class="panel-head">
                  <div>
                    <h3>理论题库</h3>
                    <p>共 {{ acQuestions.length }} 题有效题库；支持批量导入校验。</p>
                  </div>
                  <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="acQLoading" @click="loadAcademyQuestions">
                    {{ acQLoading ? '读取中…' : '刷新题库' }}
                  </button>
                </div>
                <div v-if="acQError" class="notice notice--error" role="alert">
                  <p>{{ acQError }}</p>
                  <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadAcademyQuestions">重试</button>
                </div>
                <div v-if="acQLoading && !acQuestions.length" class="loading-row">正在读取题库…</div>
                <div v-else-if="acQuestions.length" class="scroll-box">
                  <ul class="q-list">
                    <li v-for="q in acQuestions" :key="q.id" class="q-item">
                      <div class="q-item__head">
                        <span class="id-chip">#{{ q.id }}</span>
                        <strong>{{ q.prompt }}</strong>
                        <span class="pill" :class="q.active ? 'pill--success' : 'pill--muted'">{{ q.active ? '启用' : '停用' }}</span>
                      </div>
                      <ol class="q-options">
                        <li v-for="(opt, oi) in q.options" :key="oi" :class="{ 'is-correct': oi === q.correctIndex }">
                          {{ String.fromCharCode(65 + oi) }}. {{ opt }}
                        </li>
                      </ol>
                      <p v-if="q.explanation" class="muted-line">解析：{{ q.explanation }}</p>
                    </li>
                  </ul>
                </div>
                <p v-else-if="!acQError" class="muted-line">题库为空；请导入理论题后再开放学院。</p>

                <form class="import-box" @submit.prevent="importAcQuestions">
                  <div class="field-label">
                    <span>批量导入（JSON 数组）</span>
                    <button type="button" class="text-link" @click="fillAcQuestionExample">填入示例</button>
                  </div>
                  <textarea v-model="acImportText" class="inp mono-area" rows="6" placeholder="每题包含 prompt、options（2–8 项）、correctIndex、explanation（可选）、active（可选）"></textarea>
                  <div v-if="acImportError" class="inline-error" role="alert">{{ acImportError }}</div>
                  <div class="form-actions">
                    <button type="submit" class="g-btn g-btn--primary g-btn--sm" :disabled="acImportBusy">
                      {{ acImportBusy ? '导入中…' : '导入理论题' }}
                    </button>
                    <span class="form-hint">单次最多 500 题；校验失败时整批不导入。</span>
                  </div>
                </form>
              </section>
            </div>

            <!-- 待放行复核 -->
            <section v-if="pendingReleaseApps.length" class="panel">
              <div class="panel-head">
                <div>
                  <h3>待放行复核 · {{ pendingReleaseApps.length }} 条</h3>
                  <p>双人复核（2 名不同且有效的教员/考官，非申请人）；下方展示已签批记录，展开申请可办理签批。</p>
                </div>
              </div>
              <div v-if="acReleaseLoadError" class="notice notice--error" role="alert">
                <p>签批记录读取失败：{{ acReleaseLoadError }}</p>
                <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="preloadFinalReviewDetails">重试</button>
              </div>
              <ul class="release-pending">
                <li v-for="app in pendingReleaseApps" :key="app.id" class="release-pending__item">
                  <div class="release-pending__main">
                    <strong>#{{ app.id }} · {{ app.username || app.cid }} → {{ app.targetPosition || '—' }}</strong>
                    <span class="muted-line">
                      签批 {{ approvalsOf(app.id).length }}/{{ requiredOf(app.id) }}
                      <template v-if="approvalsOf(app.id).length"> · </template>
                      <template v-for="(ap, ai) in approvalsOf(app.id)" :key="ai">
                        {{ ai > 0 ? '、' : '' }}{{ ap.username || ap.cid }}{{ ap.qualification ? '（' + qualificationLabel(ap.qualification) + '）' : '' }}
                      </template>
                    </span>
                  </div>
                  <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="toggleAcApp(app)">
                    {{ acExpandedId === app.id ? '收起办理' : '展开办理' }}
                  </button>
                </li>
              </ul>
              <p v-if="!canSignRelease" class="warn-line">当前账号不满足放行签批条件（需 atc.release 能力 + 有效的 atc.examiner / atc.instructor 资格），仅可查看记录。</p>
            </section>

            <!-- 申请列表 -->
            <section class="panel">
              <div class="panel-head">
                <div>
                  <h3>学院申请</h3>
                  <p>按状态筛选申请，展开后可办理面试、预约完成、实习登记与放行签批。</p>
                </div>
                <div class="head-tools">
                  <select v-model="acAppFilter" class="inp inp--sm" aria-label="申请状态筛选" @change="loadAcademyApps(true)">
                    <option value="">全部状态</option>
                    <option v-for="(meta, key) in ACADEMY_STATUS_META" :key="key" :value="key">{{ meta.label }}</option>
                  </select>
                  <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="acAppsLoading" @click="loadAcademyApps(true)">
                    {{ acAppsLoading ? '读取中…' : '刷新申请' }}
                  </button>
                </div>
              </div>

              <div v-if="acAppsError" class="notice notice--error" role="alert">
                <p>{{ acAppsError }}</p>
                <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadAcademyApps(true)">重试</button>
              </div>
              <div v-if="acAppsLoading && !acApps.length" class="loading-row">正在读取学院申请…</div>
              <p v-else-if="!acApps.length && !acAppsError" class="muted-line">当前筛选下没有学院申请。</p>

              <ul v-else class="app-list">
                <li v-for="app in acApps" :key="app.id" class="app-card">
                  <div class="app-card__head">
                    <div class="app-card__who">
                      <strong>#{{ app.id }} · {{ app.username || app.cid || '未知用户' }}</strong>
                      <span class="pill" :class="'pill--' + academyStatusMeta(app.status).tone">{{ academyStatusMeta(app.status).label }}</span>
                      <span class="tag">目标 {{ app.targetPosition || '—' }}</span>
                    </div>
                    <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="toggleAcApp(app)">
                      {{ acExpandedId === app.id ? '收起' : '展开办理' }}
                    </button>
                  </div>
                  <p class="app-card__meta">
                    CID {{ app.cid || '—' }} · 提交 {{ fmtDateTime(app.createdAt) }}
                    <template v-if="app.theoryAttempts"> · 理论作答 {{ app.theoryAttempts }} 次</template>
                    <template v-if="app.internshipMinutes"> · 实习 {{ app.internshipMinutes }} 分钟</template>
                    <template v-if="app.interviewAt"> · 面试 {{ fmtDateTime(app.interviewAt) }}</template>
                    <template v-if="app.simExamScore != null"> · 模拟机得分 {{ app.simExamScore }}</template>
                    <template v-if="app.releasedAt"> · 放行 {{ fmtDateTime(app.releasedAt) }}</template>
                  </p>
                  <p v-if="app.motivation" class="app-card__motivation">申请陈述：{{ app.motivation }}</p>

                  <div v-if="acExpandedId === app.id" class="app-detail">
                    <div v-if="acDetailLoadingId === app.id" class="loading-row">正在读取申请详情…</div>
                    <div v-else-if="acDetailError" class="notice notice--error" role="alert">
                      <p>{{ acDetailError }}</p>
                      <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="fetchAcDetail(app.id)">重试</button>
                    </div>
                    <template v-else-if="acDetails[app.id]">
                      <!-- 放行签批 -->
                      <div v-if="app.status === 'final_review' || approvalsOf(app.id).length" class="detail-block">
                        <h4>放行签批 {{ approvalsOf(app.id).length }}/{{ requiredOf(app.id) }}</h4>
                        <ul v-if="approvalsOf(app.id).length" class="approval-list">
                          <li v-for="(ap, ai) in approvalsOf(app.id)" :key="ai">
                            <strong>{{ ap.username || ap.cid }}</strong>
                            <span class="tag">{{ qualificationLabel(ap.qualification) }}</span>
                            <span class="muted-line">{{ fmtDateTime(ap.createdAt) }}<template v-if="ap.note"> · {{ ap.note }}</template></span>
                          </li>
                        </ul>
                        <p v-else class="muted-line">尚无签批记录。</p>

                        <div v-if="app.status === 'final_review'">
                          <div v-if="canSignRelease && acRelease[app.id]" class="form-grid">
                            <label class="field">
                              <span>放行资格</span>
                              <select v-model="acRelease[app.id].qualification" class="inp">
                                <option v-for="q in SEAT_QUAL_OPTIONS" :key="q.value" :value="q.value">{{ q.label }}</option>
                              </select>
                            </label>
                            <label class="field">
                              <span>签批备注（可选）</span>
                              <input v-model="acRelease[app.id].note" class="inp" type="text" maxlength="1000" placeholder="补充说明" />
                            </label>
                          </div>
                          <div class="form-actions">
                            <button
                              v-if="canSignRelease"
                              type="button"
                              class="g-btn g-btn--primary g-btn--sm"
                              :disabled="!!acActionBusy"
                              @click="submitRelease(app)"
                            >
                              {{ acActionBusy === 'release:' + app.id ? '签批中…' : '签批放行' }}
                            </button>
                            <span v-if="!canRelease" class="muted-line">当前账号没有 atc.release 能力，只能查看签批记录。</span>
                            <span v-else-if="!canSignRelease" class="warn-line">需要当前有效的 atc.examiner 或 atc.instructor 资格，才能进行放行签批。</span>
                            <span v-else class="form-hint">需两名不同的有效教员/考官签批；达到 2 人后自动授予席位资格。</span>
                          </div>
                        </div>
                      </div>

                      <!-- 面试 -->
                      <form v-if="acInterview[app.id] && (app.status === 'applied' || app.status === 'interview_scheduled')" class="detail-block" @submit.prevent="submitInterview(app)">
                        <h4>面试安排 / 结果</h4>
                        <div class="form-grid">
                          <label class="field">
                            <span>面试结果</span>
                            <select v-model="acInterview[app.id].result" class="inp">
                              <option value="scheduled">安排面试（scheduled）</option>
                              <option value="passed">通过（passed）</option>
                              <option value="rejected">未通过（rejected）</option>
                              <option value="no_show">未到场（no_show）</option>
                            </select>
                          </label>
                          <label class="field">
                            <span>面试时间（安排时必填）</span>
                            <input v-model="acInterview[app.id].at" class="inp" type="datetime-local" />
                          </label>
                          <label class="field span-2">
                            <span>面试备注（可选）</span>
                            <input v-model="acInterview[app.id].note" class="inp" type="text" maxlength="1000" placeholder="记录评估要点或改约原因" />
                          </label>
                        </div>
                        <div class="form-actions">
                          <button type="submit" class="g-btn g-btn--primary g-btn--sm" :disabled="!!acActionBusy">
                            {{ acActionBusy === 'interview:' + app.id ? '提交中…' : '记录面试结果' }}
                          </button>
                          <span class="form-hint">当前状态：{{ academyStatusMeta(app.status).label }}<template v-if="app.interviewNote"> · 上次备注：{{ app.interviewNote }}</template></span>
                        </div>
                      </form>

                      <!-- 预约 -->
                      <div v-if="bookingsOf(app.id).length" class="detail-block">
                        <h4>培训 / 考核预约</h4>
                        <ul class="booking-list">
                          <li v-for="b in bookingsOf(app.id)" :key="b.id" class="booking-item">
                            <div class="booking-item__head">
                              <strong>{{ bookingKindLabel(b.kind) }} · 预约 #{{ b.id }}</strong>
                              <span class="pill" :class="'pill--' + bookingTone(b.status)">{{ bookingStatusLabel(b.status) }}</span>
                            </div>
                            <p class="muted-line">
                              {{ fmtDateTime(b.slotStart) }} → {{ fmtDateTime(b.slotEnd) }}
                              <template v-if="b.trainerCid"> · 教员 {{ b.trainerCid }}</template>
                              <template v-if="b.examinerCid"> · 考官 {{ b.examinerCid }}</template>
                              <template v-if="b.resultScore != null"> · 得分 {{ b.resultScore }}</template>
                            </p>
                            <p v-if="b.note" class="muted-line">备注：{{ b.note }}</p>
                            <div v-if="(b.status === 'requested' || b.status === 'approved') && acBooking[b.id]" class="booking-form">
                              <select v-model="acBooking[b.id].passed" class="inp inp--sm" aria-label="预约结果">
                                <option :value="true">通过</option>
                                <option :value="false">未通过</option>
                              </select>
                              <input v-model="acBooking[b.id].score" class="inp inp--sm inp--num" type="number" min="0" max="100" placeholder="得分 0–100（可选）" aria-label="得分" />
                              <input v-model="acBooking[b.id].note" class="inp inp--sm" type="text" maxlength="1000" placeholder="备注（可选）" aria-label="预约备注" />
                              <button type="button" class="g-btn g-btn--primary g-btn--sm" :disabled="!!acActionBusy" @click="submitBooking(app, b)">
                                {{ acActionBusy === 'booking:' + b.id ? '提交中…' : '确认结果' }}
                              </button>
                            </div>
                          </li>
                        </ul>
                      </div>

                      <!-- 实习 -->
                      <form v-if="acIntern[app.id] && app.status === 'sim_exam_passed'" class="detail-block" @submit.prevent="submitInternship(app)">
                        <h4>实习登记（当前累计 {{ app.internshipMinutes || 0 }} 分钟）</h4>
                        <div class="form-grid">
                          <label class="field">
                            <span>本次实习分钟数</span>
                            <input v-model.number="acIntern[app.id].minutes" class="inp" type="number" min="0" max="100000" />
                          </label>
                          <label class="field">
                            <span>实习结果</span>
                            <select v-model="acIntern[app.id].passed" class="inp">
                              <option :value="true">通过，进入放行复核</option>
                              <option :value="false">暂不通过（仅累计时长）</option>
                            </select>
                          </label>
                          <label class="field span-2">
                            <span>实习备注（可选）</span>
                            <input v-model="acIntern[app.id].note" class="inp" type="text" maxlength="1000" placeholder="记录带教情况" />
                          </label>
                        </div>
                        <div class="form-actions">
                          <button type="submit" class="g-btn g-btn--primary g-btn--sm" :disabled="!!acActionBusy">
                            {{ acActionBusy === 'internship:' + app.id ? '提交中…' : '保存实习记录' }}
                          </button>
                          <span class="form-hint">累计时长达到学院最低要求且选择通过后，进入放行复核。</span>
                        </div>
                      </form>

                      <p v-if="app.status === 'applied' || app.status === 'interview_scheduled' || app.status === 'sim_exam_passed' || app.status === 'final_review'" class="muted-line">
                        面试记录：{{ app.interviewNote || '暂无' }}<template v-if="app.internshipNote"> · 实习备注：{{ app.internshipNote }}</template>
                      </p>
                    </template>
                  </div>
                </li>
              </ul>
            </section>
          </template>
        </section>

        <!-- ==================================================================== -->
        <!-- 资格与治理                                                           -->
        <!-- ==================================================================== -->
        <section v-if="activeTab === 'access'" class="ag-pane" role="tabpanel" aria-label="资格与治理">
          <div class="pane-head">
            <div>
              <h2>资格与治理</h2>
              <p>授予或撤销业务资格，查看能力迁移 shadow 对比，并处理双人复核的治理请求。</p>
            </div>
            <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadAccessTab(true)">刷新本页数据</button>
          </div>

          <template v-if="canAccessAdmin">
            <div v-if="qualActionError" class="notice notice--error" role="alert">
              <strong>资格操作未完成</strong>
              <p>{{ qualActionError }}</p>
              <button type="button" class="notice-close" aria-label="关闭错误提示" @click="qualActionError = ''">×</button>
            </div>

            <section class="panel">
              <div class="panel-head">
                <div>
                  <h3>授予 / 撤销资格</h3>
                  <p>授予为幂等 upsert；撤销需填写原因。资格与 scope 需和后端目录一致。</p>
                </div>
              </div>
              <div class="form-split">
                <form @submit.prevent="submitGrant">
                  <h4>授予资格</h4>
                  <div class="form-grid">
                    <label class="field">
                      <span>用户 CID</span>
                      <input v-model="qualGrant.cid" class="inp" type="text" maxlength="24" placeholder="例如 10001" autocomplete="off" />
                    </label>
                    <label class="field">
                      <span>资格类型</span>
                      <select v-model="qualGrant.qualification" class="inp">
                        <option v-for="q in QUALIFICATION_OPTIONS" :key="q.value" :value="q.value">{{ q.label }}</option>
                      </select>
                    </label>
                    <label class="field">
                      <span>scope（可选）</span>
                      <input v-model="qualGrant.scope" class="inp" type="text" maxlength="64" placeholder="例如 TWR / 机场代码" autocomplete="off" />
                    </label>
                    <label class="field">
                      <span>到期时间（可选，本地时间）</span>
                      <input v-model="qualGrant.expiresAt" class="inp" type="datetime-local" />
                    </label>
                    <label class="field span-2">
                      <span>授予依据 / 证据（可选）</span>
                      <input v-model="qualGrant.evidence" class="inp" type="text" maxlength="512" placeholder="例如 考核通过记录、任命文件编号" autocomplete="off" />
                    </label>
                  </div>
                  <div class="form-actions">
                    <button type="submit" class="g-btn g-btn--primary g-btn--sm" :disabled="!!qualBusy">
                      {{ qualBusy === 'grant' ? '授予中…' : '授予资格' }}
                    </button>
                  </div>
                </form>

                <form @submit.prevent="submitRevoke">
                  <h4>撤销资格</h4>
                  <div class="form-grid">
                    <label class="field">
                      <span>用户 CID</span>
                      <input v-model="qualRevoke.cid" class="inp" type="text" maxlength="24" placeholder="例如 10001" autocomplete="off" />
                    </label>
                    <label class="field">
                      <span>资格类型</span>
                      <select v-model="qualRevoke.qualification" class="inp">
                        <option v-for="q in QUALIFICATION_OPTIONS" :key="q.value" :value="q.value">{{ q.label }}</option>
                      </select>
                    </label>
                    <label class="field">
                      <span>scope（可选，精确匹配）</span>
                      <input v-model="qualRevoke.scope" class="inp" type="text" maxlength="64" placeholder="留空撤销该资格全部 scope" autocomplete="off" />
                    </label>
                    <label class="field span-2">
                      <span>撤销原因（必填）</span>
                      <input v-model="qualRevoke.reason" class="inp" type="text" maxlength="512" placeholder="例如 资格过期、考核未通过复核" autocomplete="off" />
                    </label>
                  </div>
                  <div class="form-actions">
                    <button type="submit" class="g-btn g-btn--danger g-btn--sm" :disabled="!!qualBusy">
                      {{ qualBusy === 'revoke' ? '撤销中…' : '撤销资格' }}
                    </button>
                  </div>
                </form>
              </div>
            </section>

            <section class="panel">
              <div class="panel-head">
                <div>
                  <h3>Shadow 对比</h3>
                  <p>旧 rating/permissions 判定与 capability 判定的等价性对比；最近一次结果摘要。</p>
                </div>
                <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="shadowLoading" @click="loadShadow">
                  {{ shadowLoading ? '读取中…' : '重新读取' }}
                </button>
              </div>
              <div v-if="shadowError" class="notice notice--error" role="alert">
                <p>{{ shadowError }}</p>
                <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadShadow">重试</button>
              </div>
              <div v-if="shadowLoading && !shadowData" class="loading-row">正在读取 shadow 报告…</div>
              <template v-else-if="shadowSummary">
                <div class="stat-grid">
                  <article class="stat-card">
                    <span class="stat-label">diffCount · 差异项</span>
                    <strong class="stat-value">{{ shadowSummary.diffCount }}</strong>
                    <small>旧判定与新判定的差异数量</small>
                  </article>
                  <article class="stat-card">
                    <span class="stat-label">zeroDiff · 是否零差异</span>
                    <strong class="stat-value">{{ shadowSummary.zeroDiff ? '是' : '否' }}</strong>
                    <small>{{ shadowSummary.zeroDiff ? '本次对比未发现差异' : '存在差异，请勿切换模式' }}</small>
                  </article>
                  <article class="stat-card">
                    <span class="stat-label">usersTested · 测试用户</span>
                    <strong class="stat-value">{{ shadowSummary.usersTested }}</strong>
                    <small>参与对比的用户快照数</small>
                  </article>
                  <article class="stat-card">
                    <span class="stat-label">mode</span>
                    <strong class="stat-value stat-value--text">{{ shadowSummary.mode || '—' }}</strong>
                    <small>检查项 {{ shadowSummary.totalChecks ?? '—' }}<template v-if="shadowSummary.generatedAt"> · {{ fmtDateTime(shadowSummary.generatedAt) }}</template></small>
                  </article>
                </div>
              </template>
              <p v-else-if="!shadowError" class="muted-line">暂无 shadow 对比记录。切换到 shadow 模式运行后会生成首次报告。</p>
            </section>

            <section class="panel">
              <div class="panel-head">
                <div>
                  <h3>资格列表</h3>
                  <p>共 {{ quals.length }} 条记录，按更新时间倒序；可按 CID 精确筛选。</p>
                </div>
                <div class="head-tools">
                  <input v-model="qualFilterCid" class="inp inp--sm" type="text" placeholder="按 CID 筛选" aria-label="按 CID 筛选资格" @keyup.enter="loadQualifications" />
                  <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="qualLoading" @click="loadQualifications">
                    {{ qualLoading ? '读取中…' : '查询' }}
                  </button>
                </div>
              </div>
              <div v-if="qualError" class="notice notice--error" role="alert">
                <p>{{ qualError }}</p>
                <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadQualifications">重试</button>
              </div>
              <div v-if="qualLoading && !quals.length" class="loading-row">正在读取资格列表…</div>
              <div v-else-if="quals.length" class="table-wrap">
                <table class="mini-table">
                  <thead>
                    <tr><th>用户</th><th>资格</th><th>scope</th><th>状态</th><th>证据</th><th>到期</th><th>操作</th></tr>
                  </thead>
                  <tbody>
                    <tr v-for="q in quals" :key="q.id || q.cid + '-' + q.qualification">
                      <td>
                        <strong>{{ q.username || q.cid }}</strong>
                        <span v-if="q.username" class="table-sub">CID {{ q.cid }}</span>
                      </td>
                      <td>{{ qualificationLabel(q.qualification) }}<span class="table-sub">{{ q.qualification }}</span></td>
                      <td>{{ q.scope || '—' }}</td>
                      <td><span class="pill" :class="q.status === 'active' ? 'pill--success' : 'pill--muted'">{{ q.status === 'active' ? '有效' : (q.status || '—') }}</span></td>
                      <td class="wrap-cell">{{ q.evidence || '—' }}</td>
                      <td>{{ q.expiresAt ? fmtDateTime(q.expiresAt) : '长期' }}</td>
                      <td>
                        <button v-if="q.status === 'active'" type="button" class="text-link" @click="fillRevoke(q)">填入撤销</button>
                        <span v-else class="muted-line">—</span>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <p v-else-if="!qualError" class="muted-line">暂无资格记录。</p>
            </section>
          </template>

          <!-- 治理请求 -->
          <section class="panel">
            <div class="panel-head">
              <div>
                <h3>治理请求（双人复核）</h3>
                <p>批准需 2 名不同复核人；申请人、涉及本人或已声明回避者不可批准。拒绝时必须填写理由。</p>
              </div>
              <div class="head-tools">
                <select v-model="govFilter" class="inp inp--sm" aria-label="治理请求状态筛选" @change="loadGovRequests">
                  <option value="">全部状态</option>
                  <option value="pending">待复核</option>
                  <option value="approved">已通过（执行中）</option>
                  <option value="rejected">已拒绝</option>
                  <option value="executed">已执行</option>
                  <option value="failed">执行失败</option>
                </select>
                <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="govLoading" @click="loadGovRequests">
                  {{ govLoading ? '读取中…' : '刷新' }}
                </button>
              </div>
            </div>

            <div v-if="govError" class="notice notice--error" role="alert">
              <p>{{ govError }}</p>
              <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadGovRequests">重试</button>
            </div>
            <div v-if="govLoading && !govRequests.length" class="loading-row">正在读取治理请求…</div>
            <p v-else-if="!govRequests.length && !govError" class="muted-line">当前筛选下没有治理请求。</p>

            <ul v-else class="gov-list">
              <li v-for="q in govRequests" :key="q.id" class="gov-card">
                <div class="gov-card__head">
                  <div class="gov-card__title">
                    <span class="tag">#{{ q.id }} · {{ q.kind || 'request' }}</span>
                    <strong>{{ q.title || '未命名治理请求' }}</strong>
                  </div>
                  <span class="pill" :class="'pill--' + govTone(q.status)">{{ govStatusLabel(q.status) }}</span>
                </div>
                <p v-if="q.detail" class="gov-detail">{{ q.detail }}</p>
                <p class="gov-meta">
                  发起人 {{ q.requestedBy || '—' }}
                  · 复核 {{ q.approvalCount ?? (q.approvals ? q.approvals.length : 0) }} / {{ q.requiredApprovals ?? 2 }}
                  · 创建 {{ fmtDateTime(q.createdAt) }}
                  <template v-if="q.executedAt"> · 执行 {{ fmtDateTime(q.executedAt) }}</template>
                </p>
                <div v-if="q.approvals && q.approvals.length" class="approval-chips">
                  <span v-for="(ap, ai) in q.approvals" :key="ai" class="approval-chip">
                    {{ ap.reviewerCid || ap.cid || '复核人' }}{{ ap.note ? ' · ' + ap.note : '' }}
                  </span>
                </div>
                <details v-if="q.payload && Object.keys(q.payload).length" class="fold">
                  <summary>payload</summary>
                  <pre class="json-box">{{ prettyJson(q.payload) }}</pre>
                </details>
                <p v-if="q.decisionNote" class="gov-note">决定说明：{{ q.decisionNote }}</p>
                <details v-if="q.result" class="fold">
                  <summary>执行结果</summary>
                  <pre class="json-box">{{ typeof q.result === 'object' ? prettyJson(q.result) : q.result }}</pre>
                </details>

                <div v-if="q.status === 'pending'" class="gov-actions">
                  <template v-if="canGovernanceReview && govDrafts[q.id]">
                    <input v-model="govDrafts[q.id].note" class="inp" type="text" maxlength="500" placeholder="复核备注（拒绝时必填）" aria-label="复核备注" />
                    <button type="button" class="g-btn g-btn--primary g-btn--sm" :disabled="!!govDrafts[q.id].busy" @click="decideGov(q, 'approve')">
                      {{ govDrafts[q.id].busy === 'approve' ? '提交中…' : '批准' }}
                    </button>
                    <button type="button" class="g-btn g-btn--danger g-btn--sm" :disabled="!!govDrafts[q.id].busy" @click="decideGov(q, 'reject')">
                      {{ govDrafts[q.id].busy === 'reject' ? '提交中…' : '拒绝' }}
                    </button>
                    <p v-if="govDrafts[q.id].error" class="inline-error full-line" role="alert">{{ govDrafts[q.id].error }}</p>
                  </template>
                  <span v-else class="muted-line">仅具备 governance.review 能力的复核人可批准或拒绝。</span>
                </div>
              </li>
            </ul>
          </section>
        </section>

        <!-- ==================================================================== -->
        <!-- 会话异常                                                             -->
        <!-- ==================================================================== -->
        <section v-if="activeTab === 'sessions'" class="ag-pane" role="tabpanel" aria-label="会话异常复核">
          <div class="pane-head">
            <div>
              <h2>会话异常复核</h2>
              <p>查看异常或作废会话，人工作废 / 恢复会重算日聚合；重算为全局操作，请谨慎执行。</p>
            </div>
            <div class="head-tools">
              <select v-model="sessStatus" class="inp inp--sm" aria-label="会话状态筛选" @change="loadSessions(true)">
                <option value="anomaly">异常待复核</option>
                <option value="all">全部会话</option>
                <option value="invalid">已作废</option>
              </select>
              <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="sessLoading" @click="loadSessions(true)">
                {{ sessLoading ? '读取中…' : '刷新列表' }}
              </button>
              <button type="button" class="g-btn g-btn--primary g-btn--sm" :disabled="sessRecomputeBusy" @click="recomputeSessions">
                {{ sessRecomputeBusy ? '重算中…' : '重算全部' }}
              </button>
            </div>
          </div>

          <div v-if="sessError" class="notice notice--error" role="alert">
            <strong>会话列表读取失败</strong>
            <p>{{ sessError }}</p>
            <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadSessions(true)">重试</button>
          </div>
          <div v-if="sessActionError" class="notice notice--error" role="alert">
            <p>{{ sessActionError }}</p>
            <button type="button" class="notice-close" aria-label="关闭错误提示" @click="sessActionError = ''">×</button>
          </div>
          <div v-if="sessRecomputeResult" class="notice notice--info" role="status">
            <p>
              重算完成：覆盖 {{ sessRecomputeResult.days ?? 0 }} 天 / {{ sessRecomputeResult.cids ?? 0 }} 个账号，
              识别重叠会话 {{ sessRecomputeResult.overlapSessions ?? 0 }} 条，标记变化 {{ sessRecomputeResult.anomalyChanged ?? 0 }} 条。
            </p>
            <button type="button" class="notice-close" aria-label="关闭重算结果" @click="sessRecomputeResult = null">×</button>
          </div>

          <section class="panel">
            <div class="panel-head">
              <div>
                <h3>会话列表</h3>
                <p>当前筛选下共 {{ sessItems.length }} 条；作废原因必填（≤200 字）。</p>
              </div>
            </div>

            <div v-if="sessLoading && !sessItems.length" class="loading-row">正在读取会话…</div>
            <div v-else-if="!sessItems.length && !sessError" class="empty empty--small">
              <strong>当前筛选下没有会话</strong>
              <p>可以切换状态筛选查看全部或已作废会话。</p>
            </div>

            <ul v-else class="sess-list">
              <li v-for="s in sessItems" :key="s.id" class="sess-card">
                <div class="sess-card__head">
                  <div class="sess-card__who">
                    <strong>{{ s.callsign || '—' }}</strong>
                    <span class="tag">{{ roleLabel(s.role) }}</span>
                    <span v-if="s.seat" class="tag">{{ s.seat }}</span>
                    <span class="pill" :class="s.valid ? 'pill--success' : 'pill--danger'">{{ s.valid ? '有效' : '已作废' }}</span>
                    <span class="id-chip">#{{ s.id }}</span>
                  </div>
                  <span class="muted-line">{{ fmtDuration(sessDuration(s)) }}</span>
                </div>
                <p class="sess-card__meta">
                  {{ s.username || '—' }}<template v-if="s.cid">（CID {{ s.cid }}）</template>
                  · {{ fmtDateTime(s.connectedAt) }} → {{ s.disconnectedAt ? fmtDateTime(s.disconnectedAt) : '未结束' }}
                  <template v-if="s.source"> · 来源 {{ s.source }}</template>
                </p>
                <p v-if="s.invalidReason || sessFlags(s).length" class="sess-card__flags">
                  <span v-if="s.invalidReason" class="flag-reason">异常原因：{{ s.invalidReason }}</span>
                  <span v-for="f in sessFlags(s)" :key="f" class="tag tag--warn">{{ f }}</span>
                </p>

                <div v-if="s.valid && sessDrafts[s.id]" class="sess-action">
                  <input v-model="sessDrafts[s.id].reason" class="inp" type="text" maxlength="200" placeholder="作废原因（必填，≤200 字）" :aria-label="'会话 #' + s.id + ' 作废原因'" />
                  <button type="button" class="g-btn g-btn--danger g-btn--sm" :disabled="!!sessDrafts[s.id].busy" @click="invalidateSession(s)">
                    {{ sessDrafts[s.id].busy ? '作废中…' : '作废会话' }}
                  </button>
                  <p v-if="sessDrafts[s.id].error" class="inline-error full-line" role="alert">{{ sessDrafts[s.id].error }}</p>
                </div>
                <div v-else-if="!s.valid" class="sess-action">
                  <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="sessBusyId === s.id" @click="restoreSession(s)">
                    {{ sessBusyId === s.id ? '恢复中…' : '恢复会话（按规则重判）' }}
                  </button>
                </div>
              </li>
            </ul>
          </section>
        </section>

        <!-- ==================================================================== -->
        <!-- 文档与发布                                                           -->
        <!-- ==================================================================== -->
        <section v-if="activeTab === 'docs'" class="ag-pane" role="tabpanel" aria-label="文档与发布">
          <div class="pane-head">
            <div>
              <h2>文档与发布</h2>
              <p>发布制度文档、更新日志与系统状态，处理信任申诉，并管理客户端版本发布。</p>
            </div>
            <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadDocsTab(true)">刷新本页数据</button>
          </div>

          <!-- ========== 制度文档（docs.publish） ========== -->
          <template v-if="canDocsPublish">
            <div class="ag-cols">
              <section class="panel">
                <div class="panel-head">
                  <div>
                    <h3>制度文档</h3>
                    <p>共 {{ docsAdmin.length }} 份文档（含草稿与归档）；同 slug 发布新版本会自动归档旧的已发布版本。</p>
                  </div>
                  <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="docsAdminLoading" @click="loadDocsAdmin">
                    {{ docsAdminLoading ? '读取中…' : '刷新' }}
                  </button>
                </div>
                <div v-if="docsAdminError" class="notice notice--error" role="alert">
                  <p>{{ docsAdminError }}</p>
                  <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadDocsAdmin">重试</button>
                </div>
                <div v-if="docsAdminLoading && !docsAdmin.length" class="loading-row">正在读取制度文档…</div>
                <p v-else-if="!docsAdmin.length && !docsAdminError" class="muted-line">暂无制度文档。</p>
                <ul v-else class="doc-admin-list">
                  <li v-for="d in docsAdmin" :key="d.id || d.slug + '-' + d.version" class="doc-admin">
                    <div class="doc-admin__head">
                      <strong>{{ d.title || d.slug }}</strong>
                      <span class="pill" :class="docStatusTone(d.status)">{{ docStatusLabel(d.status) }}</span>
                    </div>
                    <p class="muted-line">
                      {{ d.slug }} · v{{ d.version || '—' }}
                      <template v-if="d.category"> · {{ d.category }}</template>
                      · 生效 {{ fmtDate(d.effectiveAt) }}
                      <template v-if="d.updatedAt"> · 更新 {{ fmtDateTime(d.updatedAt) }}</template>
                    </p>
                    <p v-if="d.changelog" class="doc-admin__changelog">变更说明：{{ d.changelog }}</p>
                  </li>
                </ul>
              </section>

              <form class="panel" @submit.prevent="submitDoc">
                <div class="panel-head">
                  <div>
                    <h3>发布制度文档</h3>
                    <p>内容以纯文本展示（不解析 HTML）；发布时正文不能为空。</p>
                  </div>
                </div>
                <div class="form-grid">
                  <label class="field">
                    <span>slug</span>
                    <input v-model="docForm.slug" class="inp" type="text" maxlength="64" placeholder="小写短横线，例如 code-of-conduct" autocomplete="off" />
                  </label>
                  <label class="field">
                    <span>标题</span>
                    <input v-model="docForm.title" class="inp" type="text" maxlength="191" placeholder="制度标题" autocomplete="off" />
                  </label>
                  <label class="field">
                    <span>分类</span>
                    <input v-model="docForm.category" class="inp" type="text" maxlength="64" placeholder="例如 社区制度" autocomplete="off" />
                  </label>
                  <label class="field">
                    <span>版本</span>
                    <input v-model="docForm.version" class="inp" type="text" maxlength="32" placeholder="例如 1.0" autocomplete="off" />
                  </label>
                  <label class="field">
                    <span>生效时间（可选，本地时间）</span>
                    <input v-model="docForm.effectiveAt" class="inp" type="datetime-local" />
                  </label>
                  <label class="field">
                    <span>changelog（变更说明）</span>
                    <input v-model="docForm.changelog" class="inp" type="text" maxlength="500" placeholder="本次版本改了什么" autocomplete="off" />
                  </label>
                  <div class="field span-2">
                    <span>contentMd（正文纯文本 / Markdown 源文本，≤ 大文本限制）</span>
                    <textarea v-model="docForm.contentMd" class="inp mono-area" rows="7" placeholder="正文内容将按纯文本原样展示（保留换行）"></textarea>
                  </div>
                </div>
                <label class="check">
                  <input v-model="docForm.publish" type="checkbox" />
                  <span>立即发布（publish）；不勾选则保存为草稿</span>
                </label>
                <div v-if="docFormError" class="inline-error" role="alert">{{ docFormError }}</div>
                <div class="form-actions">
                  <button type="submit" class="g-btn g-btn--primary g-btn--sm" :disabled="docBusy">
                    {{ docBusy ? '提交中…' : (docForm.publish ? '发布制度文档' : '保存草稿') }}
                  </button>
                </div>
              </form>
            </div>

            <!-- 更新日志 + 系统状态 -->
            <div class="ag-cols">
              <form class="panel" @submit.prevent="submitChangelog">
                <div class="panel-head">
                  <div>
                    <h3>发布更新日志</h3>
                    <p>用于信任中心公开更新记录与客户端版本说明同步。</p>
                  </div>
                </div>
                <div class="form-grid">
                  <label class="field">
                    <span>版本</span>
                    <input v-model="clForm.version" class="inp" type="text" maxlength="32" placeholder="例如 2026.12" autocomplete="off" />
                  </label>
                  <label class="field">
                    <span>标题</span>
                    <input v-model="clForm.title" class="inp" type="text" maxlength="191" placeholder="本次更新标题" autocomplete="off" />
                  </label>
                  <label class="field span-2">
                    <span>正文</span>
                    <textarea v-model="clForm.body" class="inp" rows="5" placeholder="更新内容，支持多行纯文本"></textarea>
                  </label>
                </div>
                <div v-if="clError" class="inline-error" role="alert">{{ clError }}</div>
                <div class="form-actions">
                  <button type="submit" class="g-btn g-btn--primary g-btn--sm" :disabled="clBusy">
                    {{ clBusy ? '发布中…' : '发布更新日志' }}
                  </button>
                </div>
              </form>

              <form class="panel" @submit.prevent="submitStatus">
                <div class="panel-head">
                  <div>
                    <h3>更新系统状态</h3>
                    <p>level 取值 operational / degraded / maintenance；components 留空表示保持当前值。</p>
                  </div>
                </div>
                <div class="form-grid">
                  <label class="field">
                    <span>状态级别</span>
                    <select v-model="stForm.level" class="inp">
                      <option value="operational">operational · 运行正常</option>
                      <option value="degraded">degraded · 部分降级</option>
                      <option value="maintenance">maintenance · 计划维护</option>
                    </select>
                  </label>
                  <label class="field">
                    <span>状态摘要</span>
                    <input v-model="stForm.summary" class="inp" type="text" maxlength="500" placeholder="向用户说明当前整体状态" autocomplete="off" />
                  </label>
                  <label class="field span-2">
                    <span>components（JSON 数组或对象，可选）</span>
                    <textarea v-model="stForm.components" class="inp mono-area" rows="4" placeholder='例如 [{"name":"客户端下载","status":"operational"}]；留空保持'></textarea>
                  </label>
                </div>
                <div v-if="stError" class="inline-error" role="alert">{{ stError }}</div>
                <div class="form-actions">
                  <button type="submit" class="g-btn g-btn--primary g-btn--sm" :disabled="stBusy">
                    {{ stBusy ? '保存中…' : '更新系统状态' }}
                  </button>
                </div>
              </form>
            </div>

            <!-- 状态事件 -->
            <section class="panel">
              <div class="panel-head">
                <div>
                  <h3>状态事件</h3>
                  <p>记录故障、降级与维护事件；最近 20 条来自公开状态接口，未恢复事件可在此处标记恢复。</p>
                </div>
                <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="incLoading" @click="loadIncidents">
                  {{ incLoading ? '读取中…' : '刷新事件' }}
                </button>
              </div>
              <div v-if="incError" class="notice notice--error" role="alert">
                <p>{{ incError }}</p>
                <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadIncidents">重试</button>
              </div>
              <div class="ag-cols">
                <form @submit.prevent="submitIncident">
                  <h4>新建状态事件</h4>
                  <div class="form-grid">
                    <label class="field">
                      <span>事件标题</span>
                      <input v-model="incForm.title" class="inp" type="text" maxlength="191" placeholder="例如 模拟机连接短暂中断" autocomplete="off" />
                    </label>
                    <label class="field">
                      <span>事件级别</span>
                      <select v-model="incForm.level" class="inp">
                        <option v-for="lv in INCIDENT_LEVELS" :key="lv" :value="lv">{{ incidentLevelLabel(lv) }}（{{ lv }}）</option>
                      </select>
                    </label>
                    <label class="field">
                      <span>初始状态</span>
                      <select v-model="incForm.status" class="inp">
                        <option v-for="st in INCIDENT_STATUSES" :key="st" :value="st">{{ incidentStatusLabel(st) }}（{{ st }}）</option>
                      </select>
                    </label>
                    <label class="field span-2">
                      <span>事件说明</span>
                      <textarea v-model="incForm.body" class="inp" rows="3" placeholder="说明影响范围与当前处置进展"></textarea>
                    </label>
                  </div>
                  <div v-if="incFormError" class="inline-error" role="alert">{{ incFormError }}</div>
                  <div class="form-actions">
                    <button type="submit" class="g-btn g-btn--primary g-btn--sm" :disabled="!!incBusy">
                      {{ incBusy === 'create' ? '提交中…' : '创建事件' }}
                    </button>
                  </div>
                </form>

                <div>
                  <h4>最近状态事件</h4>
                  <p v-if="!incList.length" class="muted-line">暂无状态事件。</p>
                  <ul v-else class="incident-admin-list">
                    <li v-for="it in incList" :key="it.id" class="incident-admin">
                      <div class="incident-admin__head">
                        <strong>{{ it.title || '未命名事件' }}</strong>
                        <span class="tag">{{ incidentLevelLabel(it.level) }}</span>
                        <span class="pill" :class="it.status === 'resolved' ? 'pill--success' : 'pill--warn'">{{ incidentStatusLabel(it.status) }}</span>
                      </div>
                      <p v-if="it.body" class="muted-line">{{ it.body }}</p>
                      <p class="muted-line">开始 {{ fmtDateTime(it.startedAt) }}<template v-if="it.resolvedAt"> · 恢复 {{ fmtDateTime(it.resolvedAt) }}</template></p>
                      <button
                        v-if="it.status !== 'resolved'"
                        type="button"
                        class="g-btn g-btn--ghost g-btn--sm"
                        :disabled="!!incBusy"
                        @click="resolveIncident(it)"
                      >
                        {{ incBusy === 'resolve:' + it.id ? '处理中…' : '标记已恢复' }}
                      </button>
                    </li>
                  </ul>
                </div>
              </div>
            </section>
          </template>

          <!-- ========== 信任申诉（governance.review） ========== -->
          <section v-if="canGovernanceReview" class="panel">
            <div class="panel-head">
              <div>
                <h3>信任申诉复核</h3>
                <p>对公开信任中心提交的申诉给出受理或驳回决定；处理说明必填，将展示给申请人。</p>
              </div>
              <div class="head-tools">
                <select v-model="taFilter" class="inp inp--sm" aria-label="信任申诉状态筛选" @change="loadTrustAppealsAdmin">
                  <option value="pending">待处理</option>
                  <option value="accepted">已受理</option>
                  <option value="rejected">已驳回</option>
                  <option value="">全部</option>
                </select>
                <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="taLoading" @click="loadTrustAppealsAdmin">
                  {{ taLoading ? '读取中…' : '刷新' }}
                </button>
              </div>
            </div>

            <div v-if="taError" class="notice notice--error" role="alert">
              <p>{{ taError }}</p>
              <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadTrustAppealsAdmin">重试</button>
            </div>
            <div v-if="taLoading && !taAdmin.length" class="loading-row">正在读取信任申诉…</div>
            <p v-else-if="!taAdmin.length && !taError" class="muted-line">当前筛选下没有信任申诉。</p>

            <ul v-else class="appeal-admin-list">
              <li v-for="a in taAdmin" :key="a.id" class="appeal-admin">
                <div class="appeal-admin__head">
                  <strong>{{ a.category || '申诉' }} · 对象 {{ a.target || '—' }}</strong>
                  <span class="pill" :class="'pill--' + appealTone(a.status)">{{ appealLabel(a.status) }}</span>
                </div>
                <p class="appeal-admin__meta">
                  申诉 #{{ a.id }} · {{ a.username || '—' }}<template v-if="a.cid">（CID {{ a.cid }}）</template> · 提交 {{ fmtDateTime(a.createdAt) }}
                  <template v-if="a.reviewedAt"> · 处理 {{ fmtDateTime(a.reviewedAt) }}</template>
                </p>
                <p class="appeal-admin__reason">{{ a.reason || '—' }}</p>
                <div v-if="a.resolution" class="appeal-admin__resolution">
                  <span>处理说明</span>
                  <p>{{ a.resolution }}</p>
                </div>
                <div v-if="a.status === 'pending' && taDrafts[a.id]" class="appeal-admin__form">
                  <input v-model="taDrafts[a.id].resolution" class="inp" type="text" maxlength="500" placeholder="处理说明（必填）" />
                  <button type="button" class="g-btn g-btn--primary g-btn--sm" :disabled="!!taDrafts[a.id].busy" @click="resolveTrustAppeal(a, 'accepted')">
                    {{ taDrafts[a.id].busy === 'accepted' ? '提交中…' : '受理' }}
                  </button>
                  <button type="button" class="g-btn g-btn--danger g-btn--sm" :disabled="!!taDrafts[a.id].busy" @click="resolveTrustAppeal(a, 'rejected')">
                    {{ taDrafts[a.id].busy === 'rejected' ? '提交中…' : '驳回' }}
                  </button>
                  <p v-if="taDrafts[a.id].error" class="inline-error full-line" role="alert">{{ taDrafts[a.id].error }}</p>
                </div>
              </li>
            </ul>
          </section>

          <!-- ========== 客户端发布（releases.publish） ========== -->
          <section v-if="canReleasesPublish" class="panel">
            <div class="panel-head">
              <div>
                <h3>客户端版本发布</h3>
                <p>新建版本默认未发布；确认 URL 为 https 且 SHA-256 为 64 位十六进制后方可发布。</p>
              </div>
              <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="relLoading" @click="loadReleases">
                {{ relLoading ? '读取中…' : '刷新版本' }}
              </button>
            </div>

            <form class="release-form" @submit.prevent="submitClientRelease">
              <h4>新建版本（未发布）</h4>
              <div class="form-grid">
                <label class="field">
                  <span>channel</span>
                  <select v-model="relForm.channel" class="inp">
                    <option value="stable">stable</option>
                    <option value="beta">beta</option>
                  </select>
                </label>
                <label class="field">
                  <span>platform</span>
                  <select v-model="relForm.platform" class="inp">
                    <option value="win">win</option>
                    <option value="mac">mac</option>
                    <option value="linux">linux</option>
                  </select>
                </label>
                <label class="field">
                  <span>version</span>
                  <input v-model="relForm.version" class="inp" type="text" maxlength="64" placeholder="例如 2.4.0" autocomplete="off" />
                </label>
                <label class="field">
                  <span>url（https）</span>
                  <input v-model="relForm.url" class="inp" type="url" maxlength="1024" placeholder="https://download.example.com/..." autocomplete="off" />
                </label>
                <label class="field span-2">
                  <span>sha256（64 位十六进制）</span>
                  <input v-model="relForm.sha256" class="inp mono-input" type="text" maxlength="64" placeholder="文件 SHA-256" autocomplete="off" />
                </label>
                <label class="field span-2">
                  <span>signature（可选，≤512 字符）</span>
                  <input v-model="relForm.signature" class="inp" type="text" maxlength="512" placeholder="可选：发布签名" autocomplete="off" />
                </label>
                <label class="field span-2">
                  <span>notes（可选，≤4000 字符）</span>
                  <textarea v-model="relForm.notes" class="inp" rows="2" placeholder="版本说明"></textarea>
                </label>
              </div>
              <div v-if="relFormError" class="inline-error" role="alert">{{ relFormError }}</div>
              <div class="form-actions">
                <button type="submit" class="g-btn g-btn--primary g-btn--sm" :disabled="!!relBusy">
                  {{ relBusy === 'create' ? '创建中…' : '创建版本（未发布）' }}
                </button>
              </div>
            </form>

            <div v-if="relError" class="notice notice--error" role="alert">
              <p>{{ relError }}</p>
              <button type="button" class="g-btn g-btn--ghost g-btn--sm" @click="loadReleases">重试</button>
            </div>
            <div v-if="relActionError" class="inline-error" role="alert">{{ relActionError }}</div>
            <div v-if="relLoading && !relList.length" class="loading-row">正在读取客户端版本…</div>
            <p v-else-if="!relList.length && !relError" class="muted-line">暂无客户端版本。</p>

            <ul v-else class="release-list">
              <li v-for="rel in relList" :key="rel.id" class="release-card">
                <div class="release-card__head">
                  <div class="release-card__title">
                    <strong>{{ rel.version }}</strong>
                    <span class="tag">{{ rel.channel }}</span>
                    <span class="tag">{{ rel.platform }}</span>
                    <span class="pill" :class="rel.published ? 'pill--success' : 'pill--muted'">{{ rel.published ? '已发布' : '未发布' }}</span>
                  </div>
                  <div class="action-row">
                    <button
                      v-if="!rel.published"
                      type="button"
                      class="g-btn g-btn--primary g-btn--sm"
                      :disabled="!!relBusy"
                      @click="setReleasePublished(rel, true)"
                    >
                      {{ relBusy === 'publish:' + rel.id ? '发布中…' : '发布' }}
                    </button>
                    <button
                      v-else
                      type="button"
                      class="g-btn g-btn--ghost g-btn--sm"
                      :disabled="!!relBusy"
                      @click="setReleasePublished(rel, false)"
                    >
                      {{ relBusy === 'unpublish:' + rel.id ? '撤回中…' : '撤回' }}
                    </button>
                  </div>
                </div>
                <p class="release-card__meta">
                  <a :href="rel.url" target="_blank" rel="noopener noreferrer">{{ rel.url }}</a>
                </p>
                <p class="release-card__sha">SHA-256：<code>{{ rel.sha256 }}</code></p>
                <p class="muted-line">
                  创建 {{ fmtDateTime(rel.createdAt) }}
                  <template v-if="rel.createdBy"> · 创建人 {{ rel.createdBy }}</template>
                  <template v-if="rel.publishedAt"> · 发布 {{ fmtDateTime(rel.publishedAt) }}</template>
                </p>
                <p v-if="rel.notes" class="release-card__notes">{{ rel.notes }}</p>
              </li>
            </ul>
          </section>
        </section>
      </template>
    </div>
  </GrowthCanvas>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import GrowthCanvas from '@/components/growth/GrowthCanvas.vue'
import { growthApi } from '@/api'
import {
  ACADEMY_STATUS_META,
  QUALIFICATION_OPTIONS,
  academyStatusMeta,
  dataOf,
  errText,
  eventWhen,
  flagLabel,
  flagList,
  fmtDate,
  fmtDateTime,
  fmtDuration,
  isoToLocalInput,
  lifecycleMeta,
  listOf,
  localInputToIso,
  prettyJson,
  qualificationLabel,
  readStoredUser,
  roleLabel
} from './_shared'

/* ============================ 枚举与常量 ============================ */

const NEXT_EVENT_STATES = {
  draft: ['published', 'cancelled'],
  published: ['registration_open', 'cancelled'],
  registration_open: ['registration_closed', 'cancelled'],
  registration_closed: ['live', 'cancelled'],
  live: ['completed', 'cancelled'],
  completed: [],
  cancelled: []
}

const APPEAL_META = {
  pending: { label: '待处理', tone: 'warn' },
  accepted: { label: '已受理', tone: 'success' },
  rejected: { label: '已驳回', tone: 'muted' }
}

const GOV_STATUS_META = {
  pending: { label: '待复核', tone: 'warn' },
  approved: { label: '已通过（执行中）', tone: 'info' },
  rejected: { label: '已拒绝', tone: 'muted' },
  executed: { label: '已执行', tone: 'success' },
  failed: { label: '执行失败', tone: 'danger' }
}

const DOC_STATUS_META = {
  draft: { label: '草稿', tone: 'muted' },
  published: { label: '已发布', tone: 'success' },
  archived: { label: '已归档', tone: 'muted' }
}

const INCIDENT_STATUS_LABEL = {
  investigating: '调查中',
  identified: '已定位',
  monitoring: '观察中',
  resolved: '已恢复'
}

const INCIDENT_LEVEL_LABEL = {
  info: '提示',
  minor: '轻微',
  major: '重大',
  critical: '严重',
  maintenance: '维护',
  degraded: '降级',
  operational: '正常'
}

const BOOKING_STATUS_META = {
  requested: { label: '已预约（待确认）', tone: 'warn' },
  approved: { label: '已批准', tone: 'info' },
  completed: { label: '已完成', tone: 'success' },
  failed: { label: '未通过', tone: 'danger' },
  cancelled: { label: '已取消', tone: 'muted' }
}

const INCIDENT_LEVELS = ['info', 'minor', 'major', 'critical', 'maintenance', 'degraded', 'operational']
const INCIDENT_STATUSES = ['investigating', 'identified', 'monitoring', 'resolved']
const SEAT_QUAL_OPTIONS = QUALIFICATION_OPTIONS.filter((q) => q.value.startsWith('atc.seat.'))

/* ============================ 访问信息 / 页签 ============================ */

const accessInfo = ref(null)
const accessLoading = ref(false)
const accessLoaded = ref(false)
const accessError = ref('')
const activeTab = ref('')
const who = ref('')

const loadedTabs = reactive({
  onboarding: false,
  events: false,
  academy: false,
  access: false,
  sessions: false,
  docs: false
})

const caps = computed(() => {
  const c = accessInfo.value && accessInfo.value.capabilities
  return Array.isArray(c) ? c : []
})

const qualKeys = computed(() => {
  const info = accessInfo.value || {}
  if (Array.isArray(info.qualificationKeys)) return info.qualificationKeys
  if (Array.isArray(info.qualifications)) {
    return info.qualifications.map((q) => (q && (q.qualification || q.key)) || '').filter(Boolean)
  }
  return []
})

function hasCap(key) {
  return caps.value.includes(key)
}

const canEventManage = computed(() => caps.value.includes('event.manage'))
const canEventSettle = computed(() => caps.value.includes('event.settle'))
const canAcademyManage = computed(() => caps.value.includes('atc.academy.manage'))
const canRelease = computed(() => caps.value.includes('atc.release'))
const canAccessAdmin = computed(() => caps.value.includes('access.admin'))
const canGovernanceReview = computed(() => caps.value.includes('governance.review'))
const canDocsPublish = computed(() => caps.value.includes('docs.publish'))
const canReleasesPublish = computed(() => caps.value.includes('releases.publish'))
const canSignRelease = computed(() =>
  canRelease.value && (qualKeys.value.includes('atc.examiner') || qualKeys.value.includes('atc.instructor'))
)

const tabs = computed(() => {
  const c = caps.value
  const out = []
  if (c.includes('onboarding.manage')) out.push({ key: 'onboarding', label: '首连' })
  if (c.includes('event.manage') || c.includes('event.settle')) out.push({ key: 'events', label: '活动' })
  if (c.includes('atc.academy.manage') || c.includes('atc.release')) out.push({ key: 'academy', label: '学院' })
  if (c.includes('access.admin') || c.includes('governance.review')) out.push({ key: 'access', label: '资格与治理' })
  if (c.includes('sessions.manage')) out.push({ key: 'sessions', label: '会话异常' })
  if (c.includes('docs.publish') || c.includes('releases.publish') || c.includes('governance.review')) {
    out.push({ key: 'docs', label: '文档与发布' })
  }
  return out
})

const flash = ref(null)
let flashTimer = null

function notify(text, tone = 'ok') {
  flash.value = { text, tone }
  if (flashTimer) clearTimeout(flashTimer)
  flashTimer = setTimeout(() => {
    flash.value = null
  }, 4200)
}

function loadTab(tab, force = false) {
  if (tab === 'onboarding') loadOnboarding(force)
  else if (tab === 'events') loadEventsTab(force)
  else if (tab === 'academy') loadAcademyTab(force)
  else if (tab === 'access') loadAccessTab(force)
  else if (tab === 'sessions') loadSessions(force)
  else if (tab === 'docs') loadDocsTab(force)
}

async function initAccess(force = false) {
  if (accessLoading.value) return
  if (accessLoaded.value && !force) return
  accessLoading.value = true
  accessError.value = ''
  try {
    const r = await growthApi.myAccess()
    const info = dataOf(r) || {}
    accessInfo.value = info
    accessLoaded.value = true
    if (!who.value) who.value = info.username || ''
    const beforeTab = activeTab.value
    if (force) {
      for (const key of Object.keys(loadedTabs)) loadedTabs[key] = false
    }
    if (!tabs.value.some((t) => t.key === beforeTab)) {
      activeTab.value = tabs.value.length ? tabs.value[0].key : ''
    }
    if (activeTab.value && activeTab.value === beforeTab) {
      loadTab(activeTab.value, force)
    }
  } catch (e) {
    accessError.value = errText(e)
  } finally {
    accessLoading.value = false
  }
}

watch(activeTab, (tab) => {
  if (tab && accessLoaded.value) loadTab(tab)
})

/* ============================ 首连 ============================ */

const obLoading = ref(false)
const obError = ref('')
const obOverview = ref(null)
const obSubmitting = ref(false)
const obFormError = ref('')
const obForm = reactive({ version: '', passScore: 80, timeLimitSec: 600, questions: '' })
const obExempt = reactive({ cid: '', reason: '' })
const obExemptBusy = ref(false)
const obExemptError = ref('')

const obStats = computed(() => {
  const s = obOverview.value && obOverview.value.stats
  return s && typeof s === 'object' ? s : {}
})

const obVersions = computed(() => {
  const v = obOverview.value && obOverview.value.versions
  return Array.isArray(v) ? v : []
})

const obAttempts = computed(() => {
  const a = obOverview.value && obOverview.value.recentAttempts
  return Array.isArray(a) ? a : []
})

const obExemptions = computed(() => {
  const e = obOverview.value && obOverview.value.exemptions
  return Array.isArray(e) ? e : []
})

async function loadOnboarding(force = false) {
  if (obLoading.value) return
  if (loadedTabs.onboarding && !force) return
  obLoading.value = true
  obError.value = ''
  try {
    const r = await growthApi.onboardingOverview()
    obOverview.value = dataOf(r) || {}
    loadedTabs.onboarding = true
  } catch (e) {
    obError.value = errText(e)
  } finally {
    obLoading.value = false
  }
}

function fillObExample() {
  obForm.questions = JSON.stringify(
    [
      {
        prompt: '首次连线前，应当先完成哪项准备？',
        options: ['阅读首连规则并完成规则小测', '直接进入跑道等待', '关闭应答机'],
        correctIndex: 0,
        explanation: '先完成规则小测，了解连飞礼仪与基本规则。'
      },
      {
        prompt: '联机时遇到管制指令不明确，正确的做法是？',
        options: ['反复复诵直到确认', '忽略指令继续滑行', '立即断开连接'],
        correctIndex: 0,
        explanation: '任何不确定都应通过复诵与管制确认。'
      }
    ],
    null,
    2
  )
}

async function submitObVersion() {
  if (obSubmitting.value) return
  obFormError.value = ''
  if (!obForm.version.trim()) {
    obFormError.value = '请填写版本号'
    return
  }
  let questions
  try {
    questions = JSON.parse(obForm.questions)
  } catch {
    obFormError.value = 'questions 不是合法 JSON，请检查括号、引号与逗号'
    return
  }
  if (!Array.isArray(questions) || questions.length === 0) {
    obFormError.value = 'questions 需为非空数组'
    return
  }
  obSubmitting.value = true
  try {
    const r = await growthApi.onboardingCreateVersion({
      version: obForm.version.trim(),
      passScore: Number(obForm.passScore),
      timeLimitSec: Number(obForm.timeLimitSec),
      questions
    })
    notify((r && r.message) || '题库版本已发布')
    obForm.version = ''
    obForm.questions = ''
    await loadOnboarding(true)
  } catch (e) {
    obFormError.value = errText(e)
  } finally {
    obSubmitting.value = false
  }
}

async function submitObExemption() {
  if (obExemptBusy.value) return
  obExemptError.value = ''
  if (!obExempt.cid.trim()) {
    obExemptError.value = '请填写用户 CID'
    return
  }
  if (!obExempt.reason.trim()) {
    obExemptError.value = '请填写豁免原因'
    return
  }
  obExemptBusy.value = true
  try {
    const r = await growthApi.onboardingAddExemption({ cid: obExempt.cid.trim(), reason: obExempt.reason.trim() })
    notify((r && r.message) || '已授予豁免')
    obExempt.cid = ''
    obExempt.reason = ''
    await loadOnboarding(true)
  } catch (e) {
    obExemptError.value = errText(e)
  } finally {
    obExemptBusy.value = false
  }
}

/* ============================ 活动 2.0 ============================ */

const evLoading = ref(false)
const evError = ref('')
const evActionError = ref('')
const evActionBusy = ref('')
const evTemplates = ref([])
const evEvents = ref([])

const evTplForm = reactive({ name: '', description: '', defaults: '' })
const evTplBusy = ref(false)
const evTplError = ref('')

const evStats = reactive({})
const evExpandedId = ref(null)
const evStatsLoadingId = ref(null)
const evStatsError = ref('')
const evSettleResult = ref(null)

const evAppeals = ref([])
const evAppealsLoading = ref(false)
const evAppealsError = ref('')
const evAppealFilter = ref('pending')
const evAppealDrafts = reactive({})

const evConfig = reactive({
  eventId: '',
  templateId: '',
  registrationOpenAt: '',
  registrationCloseAt: '',
  windowStartAt: '',
  windowEndAt: '',
  attendanceMinMinutes: '',
  pointsReward: '',
  qualificationRequired: '',
  autoSettle: false,
  seats: ''
})
const evConfigBusy = ref(false)
const evConfigError = ref('')

function nextStates(lifecycle) {
  return NEXT_EVENT_STATES[lifecycle] || []
}

function appealLabel(status) {
  return (APPEAL_META[status] && APPEAL_META[status].label) || status || '未知'
}

function appealTone(status) {
  return (APPEAL_META[status] && APPEAL_META[status].tone) || 'muted'
}

function ensureEvAppealDraft(id) {
  if (!evAppealDrafts[id]) evAppealDrafts[id] = { resolution: '', bonusPoints: 0, busy: '', error: '' }
  return evAppealDrafts[id]
}

async function loadEventAppeals() {
  if (!hasCap('event.settle')) return
  if (evAppealsLoading.value) return
  evAppealsLoading.value = true
  evAppealsError.value = ''
  try {
    const params = evAppealFilter.value ? { status: evAppealFilter.value } : undefined
    const r = await growthApi.eventAdminAppeals(params)
    const list = listOf(r, 'appeals')
    for (const a of list) ensureEvAppealDraft(a.id)
    evAppeals.value = list
  } catch (e) {
    evAppealsError.value = errText(e)
  } finally {
    evAppealsLoading.value = false
  }
}

async function loadEventsTab(force = false) {
  if (loadedTabs.events && !force) return
  if (evLoading.value) return
  evLoading.value = true
  evError.value = ''
  try {
    const [tr, er] = await Promise.all([growthApi.eventTemplates(), growthApi.events()])
    evTemplates.value = listOf(tr, 'templates')
    evEvents.value = listOf(er, 'events')
    loadedTabs.events = true
    if (hasCap('event.settle')) await loadEventAppeals()
  } catch (e) {
    evError.value = errText(e)
  } finally {
    evLoading.value = false
  }
}

async function reloadEvents() {
  try {
    const er = await growthApi.events()
    evEvents.value = listOf(er, 'events')
  } catch (e) {
    evError.value = errText(e)
  }
}

async function reloadEventTemplates() {
  try {
    const tr = await growthApi.eventTemplates()
    evTemplates.value = listOf(tr, 'templates')
  } catch (e) {
    evError.value = errText(e)
  }
}

function fillEventDefaultsExample() {
  evTplForm.defaults = prettyJson({ attendanceMinMinutes: 15, pointsReward: 20, autoSettle: false })
}

async function createEventTemplate() {
  if (evTplBusy.value) return
  evTplError.value = ''
  const name = evTplForm.name.trim()
  if (!name) {
    evTplError.value = '请填写模板名称'
    return
  }
  let defaults = {}
  if (evTplForm.defaults.trim()) {
    try {
      defaults = JSON.parse(evTplForm.defaults)
    } catch {
      evTplError.value = 'defaults 不是合法 JSON'
      return
    }
    if (!defaults || typeof defaults !== 'object' || Array.isArray(defaults)) {
      evTplError.value = 'defaults 需为 JSON 对象'
      return
    }
  }
  evTplBusy.value = true
  try {
    const r = await growthApi.createEventTemplate({
      name,
      description: evTplForm.description.trim(),
      defaults
    })
    notify((r && r.message) || '模板已创建')
    evTplForm.name = ''
    evTplForm.description = ''
    evTplForm.defaults = ''
    await reloadEventTemplates()
  } catch (e) {
    evTplError.value = errText(e)
  } finally {
    evTplBusy.value = false
  }
}

async function fetchEventStats(id) {
  evStatsError.value = ''
  evStatsLoadingId.value = Number(id)
  try {
    const r = await growthApi.eventStats(id)
    evStats[id] = dataOf(r) || {}
  } catch (e) {
    evStatsError.value = errText(e)
  } finally {
    if (evStatsLoadingId.value === Number(id)) evStatsLoadingId.value = null
  }
}

async function toggleEventStats(ev) {
  evStatsError.value = ''
  if (evExpandedId.value === ev.id) {
    evExpandedId.value = null
    return
  }
  evExpandedId.value = ev.id
  await fetchEventStats(ev.id)
}

async function changeEventStatus(ev, target) {
  if (evActionBusy.value) return
  const key = `status:${ev.id}:${target}`
  evActionError.value = ''
  evActionBusy.value = key
  try {
    const r = await growthApi.eventSetStatus(ev.id, target)
    notify((r && r.message) || `活动 #${ev.id} 状态已更新为「${lifecycleMeta(target).label}」`)
    await reloadEvents()
    if (evExpandedId.value === ev.id) await fetchEventStats(ev.id)
    if (hasCap('event.settle')) await loadEventAppeals()
  } catch (e) {
    evActionError.value = errText(e)
    notify(errText(e), 'error')
  } finally {
    evActionBusy.value = ''
  }
}

async function settleEvent(ev) {
  if (evActionBusy.value) return
  if (!window.confirm(`确认结算活动 #${ev.id}「${ev.title || '未命名活动'}」？将按到场规则发放积分，操作不可撤销。`)) return
  evActionError.value = ''
  evActionBusy.value = `settle:${ev.id}`
  try {
    const r = await growthApi.eventSettle(ev.id)
    const d = dataOf(r) || {}
    evSettleResult.value = { eventId: ev.id, data: d, message: (r && r.message) || '' }
    notify(`活动 #${ev.id} 已结算：到场 ${d.eligibleCount ?? 0} 人，发放 ${d.awardedPoints ?? 0} 积分`)
    await reloadEvents()
    if (evExpandedId.value === ev.id) await fetchEventStats(ev.id)
    if (hasCap('event.settle')) await loadEventAppeals()
  } catch (e) {
    evActionError.value = errText(e)
    notify(errText(e), 'error')
  } finally {
    evActionBusy.value = ''
  }
}

function seatForForm(s) {
  const o = s || {}
  return {
    position: o.position || '',
    role: o.role || 'controller',
    minRating: o.minRating ?? 0,
    minFsdLevel: o.minFsdLevel ?? 0,
    requiredQualification: o.requiredQualification || '',
    capacity: o.capacity ?? 1,
    sortNo: o.sortNo ?? 0
  }
}

function fillEventConfig() {
  evConfigError.value = ''
  if (!evConfig.eventId) return
  const ev = evEvents.value.find((x) => String(x.id) === String(evConfig.eventId))
  if (!ev) {
    evConfigError.value = '请先选择要配置的活动'
    return
  }
  evConfig.templateId = ev.templateId != null ? String(ev.templateId) : ''
  evConfig.registrationOpenAt = isoToLocalInput(ev.registrationOpenAt)
  evConfig.registrationCloseAt = isoToLocalInput(ev.registrationCloseAt)
  evConfig.windowStartAt = isoToLocalInput(ev.windowStartAt)
  evConfig.windowEndAt = isoToLocalInput(ev.windowEndAt)
  evConfig.attendanceMinMinutes = ev.attendanceMinMinutes != null ? ev.attendanceMinMinutes : ''
  evConfig.pointsReward = ev.pointsReward != null ? ev.pointsReward : 0
  evConfig.qualificationRequired = ev.qualificationRequired || ''
  evConfig.autoSettle = !!ev.autoSettle
  evConfig.seats = Array.isArray(ev.seats) && ev.seats.length ? prettyJson(ev.seats.map(seatForForm)) : ''
  notify(`已载入活动 #${ev.id} 的当前配置`)
}

async function submitEventConfig() {
  if (evConfigBusy.value) return
  evConfigError.value = ''
  if (!evConfig.eventId) {
    evConfigError.value = '请先选择活动'
    return
  }
  const payload = { autoSettle: !!evConfig.autoSettle }
  if (evConfig.templateId) payload.templateId = Number(evConfig.templateId)
  for (const key of ['registrationOpenAt', 'registrationCloseAt', 'windowStartAt', 'windowEndAt']) {
    if (evConfig[key]) {
      const iso = localInputToIso(evConfig[key])
      if (iso) payload[key] = iso
    }
  }
  if (evConfig.attendanceMinMinutes !== '' && evConfig.attendanceMinMinutes != null) {
    payload.attendanceMinMinutes = Number(evConfig.attendanceMinMinutes)
  }
  if (evConfig.pointsReward !== '' && evConfig.pointsReward != null) {
    payload.pointsReward = Number(evConfig.pointsReward)
  }
  if (evConfig.qualificationRequired) payload.qualificationRequired = evConfig.qualificationRequired
  if (evConfig.seats.trim()) {
    let seats
    try {
      seats = JSON.parse(evConfig.seats)
    } catch {
      evConfigError.value = 'seats 不是合法 JSON'
      return
    }
    if (!Array.isArray(seats)) {
      evConfigError.value = 'seats 需为 JSON 数组'
      return
    }
    payload.seats = seats
  }
  evConfigBusy.value = true
  try {
    const r = await growthApi.eventConfigure(evConfig.eventId, payload)
    notify((r && r.message) || '活动配置已保存')
    await reloadEvents()
    if (evExpandedId.value === Number(evConfig.eventId)) await fetchEventStats(evConfig.eventId)
  } catch (e) {
    evConfigError.value = errText(e)
  } finally {
    evConfigBusy.value = false
  }
}

async function resolveEventAppeal(a, decision) {
  const draft = ensureEvAppealDraft(a.id)
  if (draft.busy) return
  draft.error = ''
  const text = String(draft.resolution || '').trim()
  if (!text) {
    draft.error = '请填写处理说明'
    return
  }
  let bonus = 0
  if (decision === 'accepted') {
    bonus = Number(draft.bonusPoints || 0)
    if (!Number.isFinite(bonus) || !Number.isInteger(bonus) || bonus < 0) {
      draft.error = '补发积分需为非负整数'
      return
    }
  }
  draft.busy = decision
  try {
    const r = await growthApi.eventResolveAppeal(a.id, { decision, resolution: text, bonusPoints: bonus })
    notify((r && r.message) || '申诉已处理')
    delete evAppealDrafts[a.id]
    await loadEventAppeals()
    await reloadEvents()
  } catch (e) {
    draft.error = errText(e)
  } finally {
    draft.busy = ''
  }
}

/* ============================ ATC 学院 ============================ */

const acGate = ref(null)
const acGateLoading = ref(false)
const acGateError = ref('')
const acConfig = reactive({
  enabled: false,
  passScore: 80,
  minPilotMinutes: 60,
  minAccountAgeHours: 24,
  minInternshipMinutes: 60,
  minTheoryQuestions: 5
})
const acConfigBusy = ref(false)
const acConfigError = ref('')

const acQuestions = ref([])
const acQLoading = ref(false)
const acQError = ref('')
const acImportText = ref('')
const acImportBusy = ref(false)
const acImportError = ref('')

const acApps = ref([])
const acAppsLoading = ref(false)
const acAppsError = ref('')
const acAppsLoaded = ref(false)
const acAppFilter = ref('')
const acExpandedId = ref(null)
const acDetails = reactive({})
const acDetailLoadingId = ref(null)
const acDetailError = ref('')
const acActionError = ref('')
const acActionBusy = ref('')
const acReleaseLoadError = ref('')
const acReleaseOnly = reactive({ appId: '', qualification: 'atc.seat.GND', note: '' })

const acInterview = reactive({})
const acIntern = reactive({})
const acRelease = reactive({})
const acBooking = reactive({})

const pendingReleaseApps = computed(() => acApps.value.filter((a) => a.status === 'final_review'))

function bookingKindLabel(kind) {
  return kind === 'training' ? '模拟机培训' : kind === 'exam' ? '模拟机考核' : kind || '预约'
}

function bookingStatusLabel(status) {
  return (BOOKING_STATUS_META[status] && BOOKING_STATUS_META[status].label) || status || '未知'
}

function bookingTone(status) {
  return (BOOKING_STATUS_META[status] && BOOKING_STATUS_META[status].tone) || 'muted'
}

function approvalsOf(id) {
  const d = acDetails[id]
  return d && Array.isArray(d.approvals) ? d.approvals : []
}

function requiredOf(id) {
  const d = acDetails[id]
  const n = d && Number(d.requiredApprovals)
  return Number.isFinite(n) && n > 0 ? n : 2
}

function bookingsOf(id) {
  const d = acDetails[id]
  return d && Array.isArray(d.bookings) ? d.bookings : []
}

function syncAcConfig(settings) {
  if (!settings || typeof settings !== 'object') return
  for (const key of ['enabled', 'passScore', 'minPilotMinutes', 'minAccountAgeHours', 'minInternshipMinutes', 'minTheoryQuestions']) {
    if (settings[key] !== undefined && settings[key] !== null) acConfig[key] = settings[key]
  }
}

function ensureAcDrafts(app) {
  if (!app || app.id == null) return
  const id = app.id
  if (!acInterview[id]) {
    acInterview[id] = {
      result: app.status === 'applied' ? 'scheduled' : 'passed',
      at: isoToLocalInput(app.interviewAt),
      note: ''
    }
  }
  if (!acIntern[id]) acIntern[id] = { minutes: '', passed: true, note: '' }
  if (!acRelease[id]) acRelease[id] = { qualification: app.targetQualification || '', note: '' }
}

function ensureAcBookingDrafts(detail) {
  const bookings = detail && Array.isArray(detail.bookings) ? detail.bookings : []
  for (const b of bookings) {
    if (b && b.id != null && !acBooking[b.id]) acBooking[b.id] = { passed: true, score: '', note: '' }
  }
}

async function loadAcademyGate() {
  if (!hasCap('atc.academy.manage')) return
  if (acGateLoading.value) return
  acGateLoading.value = true
  acGateError.value = ''
  try {
    const r = await growthApi.academyAdminGate()
    acGate.value = dataOf(r) || {}
    syncAcConfig(acGate.value.settings)
  } catch (e) {
    acGateError.value = errText(e)
  } finally {
    acGateLoading.value = false
  }
}

async function loadAcademyQuestions() {
  if (!hasCap('atc.academy.manage')) return
  acQLoading.value = true
  acQError.value = ''
  try {
    const r = await growthApi.academyAdminQuestions()
    acQuestions.value = listOf(r, 'questions')
  } catch (e) {
    acQError.value = errText(e)
  } finally {
    acQLoading.value = false
  }
}

async function preloadFinalReviewDetails() {
  if (!hasCap('atc.academy.manage')) return
  acReleaseLoadError.value = ''
  const pending = acApps.value.filter((a) => a.status === 'final_review' && !acDetails[a.id])
  if (!pending.length) return
  const results = await Promise.allSettled(pending.map((a) => growthApi.academyAdminApplication(a.id)))
  let firstErr = ''
  results.forEach((res, i) => {
    const app = pending[i]
    if (res.status === 'fulfilled') {
      const d = dataOf(res.value) || {}
      acDetails[app.id] = d
      ensureAcBookingDrafts(d)
    } else if (!firstErr) {
      firstErr = errText(res.reason)
    }
  })
  if (firstErr) acReleaseLoadError.value = firstErr
}

async function loadAcademyApps(force = false) {
  if (!hasCap('atc.academy.manage')) return
  if (acAppsLoading.value) return
  if (acAppsLoaded.value && !force) return
  acAppsLoading.value = true
  acAppsError.value = ''
  try {
    const params = acAppFilter.value ? { status: acAppFilter.value } : undefined
    const r = await growthApi.academyAdminApplications(params)
    const list = listOf(r, 'applications')
    for (const app of list) ensureAcDrafts(app)
    acApps.value = list
    acAppsLoaded.value = true
    if (acExpandedId.value != null && !list.some((a) => a.id === acExpandedId.value)) acExpandedId.value = null
    await preloadFinalReviewDetails()
  } catch (e) {
    acAppsError.value = errText(e)
  } finally {
    acAppsLoading.value = false
  }
}

async function fetchAcDetail(id) {
  acDetailError.value = ''
  acDetailLoadingId.value = id
  try {
    const r = await growthApi.academyAdminApplication(id)
    const d = dataOf(r) || {}
    acDetails[id] = d
    ensureAcBookingDrafts(d)
  } catch (e) {
    acDetailError.value = errText(e)
  } finally {
    if (acDetailLoadingId.value === id) acDetailLoadingId.value = null
  }
}

async function toggleAcApp(app) {
  acActionError.value = ''
  acDetailError.value = ''
  if (acExpandedId.value === app.id) {
    acExpandedId.value = null
    return
  }
  acExpandedId.value = app.id
  ensureAcDrafts(app)
  if (!acDetails[app.id]) await fetchAcDetail(app.id)
}

async function loadAcademyTab(force = false) {
  if (loadedTabs.academy && !force) return
  if (hasCap('atc.academy.manage')) {
    acAppsLoaded.value = false
    await Promise.allSettled([loadAcademyGate(), loadAcademyQuestions(), loadAcademyApps(force)])
  }
  loadedTabs.academy = true
}

async function submitAcConfig() {
  if (acConfigBusy.value) return
  acConfigError.value = ''
  const payload = { enabled: !!acConfig.enabled }
  for (const key of ['passScore', 'minPilotMinutes', 'minAccountAgeHours', 'minInternshipMinutes', 'minTheoryQuestions']) {
    payload[key] = Number(acConfig[key])
  }
  acConfigBusy.value = true
  try {
    const r = await growthApi.academyAdminConfig(payload)
    const g = dataOf(r)
    if (g && typeof g === 'object') {
      acGate.value = g
      syncAcConfig(g.settings || g)
    }
    notify((r && r.message) || '学院配置已更新')
  } catch (e) {
    acConfigError.value = errText(e)
  } finally {
    acConfigBusy.value = false
  }
}

function fillAcQuestionExample() {
  acImportText.value = JSON.stringify(
    [
      {
        prompt: '地面席放行航空器前，最基本的确认事项是？',
        options: ['确认滑行路线与冲突已解除', '无需确认即可放行', '只需确认机型'],
        correctIndex: 0,
        explanation: '放行前应确认路线、冲突与机场运行条件。',
        active: true
      }
    ],
    null,
    2
  )
}

async function importAcQuestions() {
  if (acImportBusy.value) return
  acImportError.value = ''
  let list
  try {
    list = JSON.parse(acImportText.value)
  } catch {
    acImportError.value = '题库 JSON 解析失败，请检查括号、引号与逗号'
    return
  }
  if (!Array.isArray(list) || list.length === 0) {
    acImportError.value = '请提供一个非空的题目数组'
    return
  }
  acImportBusy.value = true
  try {
    const r = await growthApi.academyImportQuestions(list)
    const d = dataOf(r) || {}
    notify((r && r.message) || `已导入 ${d.imported ?? list.length} 题`)
    acImportText.value = ''
    await Promise.allSettled([loadAcademyQuestions(), loadAcademyGate()])
  } catch (e) {
    acImportError.value = errText(e)
  } finally {
    acImportBusy.value = false
  }
}

async function submitInterview(app) {
  if (acActionBusy.value) return
  acActionError.value = ''
  ensureAcDrafts(app)
  const draft = acInterview[app.id]
  if (!draft.result) {
    acActionError.value = '请选择面试结果'
    return
  }
  const payload = { result: draft.result, note: String(draft.note || '').trim() }
  if (draft.at) {
    const iso = localInputToIso(draft.at)
    if (iso) payload.at = iso
  }
  if (draft.result === 'scheduled' && !payload.at) {
    acActionError.value = '安排面试需填写有效的面试时间'
    return
  }
  acActionBusy.value = `interview:${app.id}`
  try {
    const r = await growthApi.academyInterview(app.id, payload)
    notify((r && r.message) || '面试结果已记录')
    await loadAcademyApps(true)
    await fetchAcDetail(app.id)
  } catch (e) {
    acActionError.value = errText(e)
  } finally {
    acActionBusy.value = ''
  }
}

async function submitBooking(app, booking) {
  if (acActionBusy.value) return
  acActionError.value = ''
  const draft = acBooking[booking.id] || { passed: true, score: '', note: '' }
  const payload = { passed: !!draft.passed, note: String(draft.note || '').trim() }
  if (draft.score !== '' && draft.score != null) {
    const score = Number(draft.score)
    if (!Number.isInteger(score) || score < 0 || score > 100) {
      acActionError.value = '考核分数需为 0–100 的整数'
      return
    }
    payload.score = score
  }
  const targetId = booking.applicationId || app.id
  acActionBusy.value = `booking:${booking.id}`
  try {
    const r = await growthApi.academyCompleteBooking(booking.id, payload)
    notify((r && r.message) || '预约结果已确认')
    await loadAcademyApps(true)
    await fetchAcDetail(targetId)
  } catch (e) {
    acActionError.value = errText(e)
  } finally {
    acActionBusy.value = ''
  }
}

async function submitInternship(app) {
  if (acActionBusy.value) return
  acActionError.value = ''
  ensureAcDrafts(app)
  const draft = acIntern[app.id]
  const minutes = Number(draft.minutes)
  if (!Number.isInteger(minutes) || minutes < 0) {
    acActionError.value = '实习分钟数需为非负整数'
    return
  }
  acActionBusy.value = `internship:${app.id}`
  try {
    const r = await growthApi.academyInternship(app.id, {
      minutes,
      passed: !!draft.passed,
      note: String(draft.note || '').trim()
    })
    notify((r && r.message) || '实习记录已保存')
    await loadAcademyApps(true)
    await fetchAcDetail(app.id)
  } catch (e) {
    acActionError.value = errText(e)
  } finally {
    acActionBusy.value = ''
  }
}

async function submitRelease(app) {
  if (acActionBusy.value) return
  acActionError.value = ''
  if (!canSignRelease.value) {
    acActionError.value = '需要 atc.release 能力，并持有效 atc.examiner / atc.instructor 资格'
    return
  }
  ensureAcDrafts(app)
  const draft = acRelease[app.id]
  const qualification = String(draft.qualification || '').trim()
  if (!qualification) {
    acActionError.value = '请选择放行资格'
    return
  }
  acActionBusy.value = `release:${app.id}`
  try {
    const r = await growthApi.academyReleaseApprove(app.id, {
      qualification,
      note: String(draft.note || '').trim()
    })
    notify((r && r.message) || '放行审批已提交')
    await loadAcademyApps(true)
    await fetchAcDetail(app.id)
  } catch (e) {
    acActionError.value = errText(e)
  } finally {
    acActionBusy.value = ''
  }
}

async function submitReleaseOnly() {
  if (acActionBusy.value) return
  acActionError.value = ''
  if (!canSignRelease.value) {
    acActionError.value = '需要 atc.release 能力，并持有效 atc.examiner / atc.instructor 资格'
    return
  }
  const id = Number(acReleaseOnly.appId)
  if (!Number.isInteger(id) || id <= 0) {
    acActionError.value = '请填写有效的申请编号'
    return
  }
  const qualification = String(acReleaseOnly.qualification || '').trim()
  if (!qualification) {
    acActionError.value = '请选择放行资格'
    return
  }
  acActionBusy.value = 'release-only'
  try {
    const r = await growthApi.academyReleaseApprove(id, {
      qualification,
      note: String(acReleaseOnly.note || '').trim()
    })
    notify((r && r.message) || '放行审批已提交')
    acReleaseOnly.appId = ''
    acReleaseOnly.note = ''
  } catch (e) {
    acActionError.value = errText(e)
  } finally {
    acActionBusy.value = ''
  }
}

/* ============================ 资格与治理 ============================ */

const quals = ref([])
const qualLoading = ref(false)
const qualError = ref('')
const qualFilterCid = ref('')
const qualBusy = ref('')
const qualActionError = ref('')
const qualGrant = reactive({ cid: '', qualification: 'pilot.basic', scope: '', evidence: '', expiresAt: '' })
const qualRevoke = reactive({ cid: '', qualification: 'pilot.basic', scope: '', reason: '' })

const shadowData = ref(null)
const shadowLoading = ref(false)
const shadowError = ref('')

const govRequests = ref([])
const govLoading = ref(false)
const govError = ref('')
const govFilter = ref('')
const govDrafts = reactive({})

const shadowSummary = computed(() => {
  const d = shadowData.value || {}
  const report = d.report || (d.latest && d.latest.report) || null
  if (report && typeof report === 'object') {
    return {
      diffCount: report.diffCount ?? 0,
      zeroDiff: !!report.zeroDiff,
      usersTested: report.usersTested ?? 0,
      mode: report.mode || '—',
      totalChecks: report.totalChecks ?? null,
      generatedAt: report.generatedAt || (d.latest && d.latest.createdAt) || ''
    }
  }
  const latest = d.latest
  if (latest && typeof latest === 'object') {
    return {
      diffCount: latest.diffCount ?? 0,
      zeroDiff: !!latest.zeroDiff,
      usersTested: latest.totalUsers ?? 0,
      mode: latest.mode || '—',
      totalChecks: latest.totalChecks ?? null,
      generatedAt: latest.createdAt || ''
    }
  }
  return null
})

function govStatusLabel(status) {
  return (GOV_STATUS_META[status] && GOV_STATUS_META[status].label) || status || '未知状态'
}

function govTone(status) {
  return (GOV_STATUS_META[status] && GOV_STATUS_META[status].tone) || 'muted'
}

function ensureGovDraft(id) {
  if (!govDrafts[id]) govDrafts[id] = { note: '', busy: '', error: '' }
  return govDrafts[id]
}

async function loadQualifications() {
  if (!hasCap('access.admin')) return
  qualLoading.value = true
  qualError.value = ''
  try {
    const cid = qualFilterCid.value.trim()
    const r = await growthApi.adminQualifications(cid ? { cid } : undefined)
    quals.value = listOf(r, 'items', 'qualifications')
  } catch (e) {
    qualError.value = errText(e)
  } finally {
    qualLoading.value = false
  }
}

async function loadShadow() {
  if (!hasCap('access.admin')) return
  shadowLoading.value = true
  shadowError.value = ''
  try {
    const r = await growthApi.shadowReport()
    shadowData.value = dataOf(r) || {}
  } catch (e) {
    shadowError.value = errText(e)
  } finally {
    shadowLoading.value = false
  }
}

async function loadGovRequests() {
  govLoading.value = true
  govError.value = ''
  try {
    const params = govFilter.value ? { status: govFilter.value } : undefined
    const r = await growthApi.governanceRequests(params)
    const list = listOf(r, 'requests')
    for (const q of list) ensureGovDraft(q.id)
    govRequests.value = list
  } catch (e) {
    govError.value = errText(e)
  } finally {
    govLoading.value = false
  }
}

async function loadAccessTab(force = false) {
  if (loadedTabs.access && !force) return
  const jobs = [loadGovRequests()]
  if (hasCap('access.admin')) jobs.push(loadQualifications(), loadShadow())
  await Promise.allSettled(jobs)
  loadedTabs.access = true
}

async function submitGrant() {
  if (qualBusy.value) return
  qualActionError.value = ''
  const cid = qualGrant.cid.trim()
  if (!cid) {
    qualActionError.value = '请填写用户 CID'
    return
  }
  if (!qualGrant.qualification) {
    qualActionError.value = '请选择资格类型'
    return
  }
  const payload = {
    cid,
    qualification: qualGrant.qualification,
    scope: qualGrant.scope.trim(),
    evidence: qualGrant.evidence.trim()
  }
  if (qualGrant.expiresAt) {
    const iso = localInputToIso(qualGrant.expiresAt)
    if (iso) payload.expiresAt = iso
  }
  qualBusy.value = 'grant'
  try {
    const r = await growthApi.grantQualification(payload)
    notify((r && r.message) || '已授予资格')
    qualGrant.evidence = ''
    qualGrant.expiresAt = ''
    await loadQualifications()
  } catch (e) {
    qualActionError.value = errText(e)
  } finally {
    qualBusy.value = ''
  }
}

function fillRevoke(q) {
  Object.assign(qualRevoke, {
    cid: q.cid || '',
    qualification: q.qualification || 'pilot.basic',
    scope: q.scope || '',
    reason: ''
  })
  qualActionError.value = ''
  notify(`已填入 ${q.username || q.cid} 的「${qualificationLabel(q.qualification)}」，请填写撤销原因后提交`)
}

async function submitRevoke() {
  if (qualBusy.value) return
  qualActionError.value = ''
  const cid = qualRevoke.cid.trim()
  if (!cid) {
    qualActionError.value = '请填写用户 CID'
    return
  }
  if (!qualRevoke.qualification) {
    qualActionError.value = '请选择资格类型'
    return
  }
  const reason = qualRevoke.reason.trim()
  if (!reason) {
    qualActionError.value = '撤销资格必须填写原因'
    return
  }
  const payload = { cid, qualification: qualRevoke.qualification, reason }
  if (qualRevoke.scope.trim()) payload.scope = qualRevoke.scope.trim()
  qualBusy.value = 'revoke'
  try {
    const r = await growthApi.revokeQualification(payload)
    const d = dataOf(r) || {}
    notify(`已撤销 ${d.revoked ?? 1} 条有效资格`)
    qualRevoke.reason = ''
    await loadQualifications()
  } catch (e) {
    qualActionError.value = errText(e)
  } finally {
    qualBusy.value = ''
  }
}

async function decideGov(req, decision) {
  const draft = ensureGovDraft(req.id)
  if (draft.busy) return
  draft.error = ''
  const note = String(draft.note || '').trim()
  if (decision === 'reject' && !note) {
    draft.error = '拒绝时请填写理由'
    return
  }
  draft.busy = decision
  try {
    const r = decision === 'approve'
      ? await growthApi.approveGovernance(req.id, note)
      : await growthApi.rejectGovernance(req.id, note)
    notify((r && r.message) || (decision === 'approve' ? '已批准' : '已拒绝'))
    await loadGovRequests()
    if (hasCap('access.admin')) await loadQualifications()
  } catch (e) {
    draft.error = errText(e)
  } finally {
    draft.busy = ''
  }
}

/* ============================ 会话异常 ============================ */

const sessStatus = ref('anomaly')
const sessItems = ref([])
const sessLoading = ref(false)
const sessLoaded = ref(false)
const sessError = ref('')
const sessActionError = ref('')
const sessDrafts = reactive({})
const sessBusyId = ref(null)
const sessRecomputeBusy = ref(false)
const sessRecomputeResult = ref(null)

function ensureSessDraft(id) {
  if (!sessDrafts[id]) sessDrafts[id] = { reason: '', busy: false, error: '' }
  return sessDrafts[id]
}

function sessFlags(s) {
  return flagList(s && s.anomalyFlags).map(flagLabel)
}

function sessDuration(s) {
  if (!s) return '0 分钟'
  if (s.durationMinutes != null) return fmtDuration(s.durationMinutes)
  return fmtDuration(Math.round((Number(s.durationSeconds) || 0) / 60))
}

async function loadSessions(force = false) {
  if (sessLoading.value) return
  if (sessLoaded.value && !force) return
  sessLoading.value = true
  sessError.value = ''
  try {
    const r = await growthApi.sessionsAdminList({ status: sessStatus.value })
    const list = listOf(r, 'items')
    for (const s of list) ensureSessDraft(s.id)
    sessItems.value = list
    sessLoaded.value = true
    loadedTabs.sessions = true
  } catch (e) {
    sessError.value = errText(e)
  } finally {
    sessLoading.value = false
  }
}

async function invalidateSession(s) {
  const draft = ensureSessDraft(s.id)
  if (draft.busy) return
  draft.error = ''
  const reason = String(draft.reason || '').trim()
  if (!reason) {
    draft.error = '请填写作废原因'
    return
  }
  draft.busy = true
  try {
    const r = await growthApi.sessionInvalidate(s.id, reason)
    notify((r && r.message) || `会话 #${s.id} 已作废`)
    delete sessDrafts[s.id]
    await loadSessions(true)
  } catch (e) {
    draft.error = errText(e)
  } finally {
    draft.busy = false
  }
}

async function restoreSession(s) {
  if (sessBusyId.value) return
  sessActionError.value = ''
  sessBusyId.value = s.id
  try {
    const r = await growthApi.sessionRestore(s.id)
    notify((r && r.message) || `会话 #${s.id} 已恢复`)
    await loadSessions(true)
  } catch (e) {
    sessActionError.value = errText(e)
    notify(errText(e), 'error')
  } finally {
    sessBusyId.value = null
  }
}

async function recomputeSessions() {
  if (sessRecomputeBusy.value) return
  if (!window.confirm('确认重算全部会话异常标记与日聚合？数据量较大时可能需要数秒。')) return
  sessActionError.value = ''
  sessRecomputeBusy.value = true
  try {
    const r = await growthApi.sessionsRecompute()
    sessRecomputeResult.value = dataOf(r) || {}
    notify((r && r.message) || '已重算全部会话统计')
    await loadSessions(true)
  } catch (e) {
    sessActionError.value = errText(e)
    notify(errText(e), 'error')
  } finally {
    sessRecomputeBusy.value = false
  }
}

/* ============================ 文档与发布 ============================ */

const docsAdmin = ref([])
const docsAdminLoading = ref(false)
const docsAdminError = ref('')
const docForm = reactive({
  slug: '',
  title: '',
  category: '制度',
  version: '',
  effectiveAt: '',
  contentMd: '',
  changelog: '',
  publish: true
})
const docBusy = ref(false)
const docFormError = ref('')

const clForm = reactive({ version: '', title: '', body: '' })
const clBusy = ref(false)
const clError = ref('')

const stForm = reactive({ level: 'operational', summary: '', components: '' })
const stBusy = ref(false)
const stError = ref('')

const incList = ref([])
const incLoading = ref(false)
const incError = ref('')
const incFormError = ref('')
const incForm = reactive({ title: '', body: '', level: 'minor', status: 'investigating' })
const incBusy = ref('')

const taAdmin = ref([])
const taLoading = ref(false)
const taError = ref('')
const taFilter = ref('pending')
const taDrafts = reactive({})

const relList = ref([])
const relLoading = ref(false)
const relError = ref('')
const relFormError = ref('')
const relActionError = ref('')
const relBusy = ref('')
const relForm = reactive({
  channel: 'stable',
  platform: 'win',
  version: '',
  url: '',
  sha256: '',
  signature: '',
  notes: ''
})

function docStatusLabel(status) {
  return (DOC_STATUS_META[status] && DOC_STATUS_META[status].label) || status || '未知'
}

function docStatusTone(status) {
  return DOC_STATUS_META[status] && DOC_STATUS_META[status].tone === 'success' ? 'success' : 'muted'
}

function incidentStatusLabel(status) {
  return INCIDENT_STATUS_LABEL[status] || status || '未知'
}

function incidentLevelLabel(level) {
  return INCIDENT_LEVEL_LABEL[level] || level || '事件'
}

function ensureTaDraft(id) {
  if (!taDrafts[id]) taDrafts[id] = { resolution: '', busy: '', error: '' }
  return taDrafts[id]
}

async function loadDocsAdmin() {
  if (!hasCap('docs.publish')) return
  docsAdminLoading.value = true
  docsAdminError.value = ''
  try {
    const r = await growthApi.trustAdminDocs()
    docsAdmin.value = listOf(r, 'docs')
  } catch (e) {
    docsAdminError.value = errText(e)
  } finally {
    docsAdminLoading.value = false
  }
}

async function loadIncidents() {
  if (!hasCap('docs.publish')) return
  incLoading.value = true
  incError.value = ''
  try {
    const r = await growthApi.trustStatus()
    const d = dataOf(r) || {}
    incList.value = Array.isArray(d.incidents) ? d.incidents : []
  } catch (e) {
    incError.value = errText(e)
  } finally {
    incLoading.value = false
  }
}

async function loadTrustAppealsAdmin() {
  if (!hasCap('governance.review')) return
  if (taLoading.value) return
  taLoading.value = true
  taError.value = ''
  try {
    const params = taFilter.value ? { status: taFilter.value } : undefined
    const r = await growthApi.trustAdminAppeals(params)
    const list = listOf(r, 'appeals')
    for (const a of list) ensureTaDraft(a.id)
    taAdmin.value = list
  } catch (e) {
    taError.value = errText(e)
  } finally {
    taLoading.value = false
  }
}

async function loadReleases() {
  if (!hasCap('releases.publish')) return
  relLoading.value = true
  relError.value = ''
  try {
    const r = await growthApi.adminReleases()
    relList.value = listOf(r, 'items', 'releases')
  } catch (e) {
    relError.value = errText(e)
  } finally {
    relLoading.value = false
  }
}

async function loadDocsTab(force = false) {
  if (loadedTabs.docs && !force) return
  const jobs = []
  if (hasCap('docs.publish')) jobs.push(loadDocsAdmin(), loadIncidents())
  if (hasCap('governance.review')) jobs.push(loadTrustAppealsAdmin())
  if (hasCap('releases.publish')) jobs.push(loadReleases())
  await Promise.allSettled(jobs)
  loadedTabs.docs = true
}

async function submitDoc() {
  if (docBusy.value) return
  docFormError.value = ''
  const slug = docForm.slug.trim()
  const title = docForm.title.trim()
  const category = docForm.category.trim()
  const version = docForm.version.trim()
  if (!slug || !title || !category || !version) {
    docFormError.value = '请填写 slug、标题、分类与版本'
    return
  }
  if (docForm.publish && !docForm.contentMd.trim()) {
    docFormError.value = '发布制度前请填写正文'
    return
  }
  const payload = {
    slug,
    title,
    category,
    version,
    contentMd: docForm.contentMd,
    changelog: docForm.changelog.trim(),
    publish: !!docForm.publish
  }
  if (docForm.effectiveAt) {
    const iso = localInputToIso(docForm.effectiveAt)
    if (iso) payload.effectiveAt = iso
  }
  docBusy.value = true
  try {
    const r = await growthApi.trustCreateDoc(payload)
    notify((r && r.message) || '制度文档已保存')
    Object.assign(docForm, {
      slug: '',
      title: '',
      category: '制度',
      version: '',
      effectiveAt: '',
      contentMd: '',
      changelog: '',
      publish: true
    })
    await loadDocsAdmin()
  } catch (e) {
    docFormError.value = errText(e)
  } finally {
    docBusy.value = false
  }
}

async function submitChangelog() {
  if (clBusy.value) return
  clError.value = ''
  const version = clForm.version.trim()
  const title = clForm.title.trim()
  const body = clForm.body.trim()
  if (!version || !title || !body) {
    clError.value = '请填写版本、标题与正文'
    return
  }
  clBusy.value = true
  try {
    const r = await growthApi.trustCreateChangelog({ version, title, body })
    notify((r && r.message) || '更新日志已发布')
    Object.assign(clForm, { version: '', title: '', body: '' })
  } catch (e) {
    clError.value = errText(e)
  } finally {
    clBusy.value = false
  }
}

async function submitStatus() {
  if (stBusy.value) return
  stError.value = ''
  const payload = { level: stForm.level, summary: stForm.summary.trim() }
  if (stForm.components.trim()) {
    let components
    try {
      components = JSON.parse(stForm.components)
    } catch {
      stError.value = 'components 不是合法 JSON'
      return
    }
    if (!components || typeof components !== 'object') {
      stError.value = 'components 需为 JSON 数组或对象'
      return
    }
    payload.components = components
  }
  stBusy.value = true
  try {
    const r = await growthApi.trustUpdateStatus(payload)
    notify((r && r.message) || '系统状态已更新')
    stForm.components = ''
    stForm.summary = ''
  } catch (e) {
    stError.value = errText(e)
  } finally {
    stBusy.value = false
  }
}

async function submitIncident() {
  if (incBusy.value) return
  incFormError.value = ''
  if (!incForm.title.trim() || !incForm.body.trim()) {
    incFormError.value = '请填写事件标题与说明'
    return
  }
  incBusy.value = 'create'
  try {
    const r = await growthApi.trustCreateIncident({
      title: incForm.title.trim(),
      body: incForm.body.trim(),
      level: incForm.level,
      status: incForm.status
    })
    notify((r && r.message) || '状态事件已创建')
    incForm.title = ''
    incForm.body = ''
    await loadIncidents()
  } catch (e) {
    incFormError.value = errText(e)
  } finally {
    incBusy.value = ''
  }
}

async function resolveIncident(it) {
  if (incBusy.value) return
  incError.value = ''
  incBusy.value = `resolve:${it.id}`
  try {
    const r = await growthApi.trustResolveIncident(it.id)
    notify((r && r.message) || '状态事件已恢复')
    await loadIncidents()
  } catch (e) {
    incError.value = errText(e)
  } finally {
    incBusy.value = ''
  }
}

async function resolveTrustAppeal(a, decision) {
  const draft = ensureTaDraft(a.id)
  if (draft.busy) return
  draft.error = ''
  const resolution = String(draft.resolution || '').trim()
  if (!resolution) {
    draft.error = '请填写处理说明'
    return
  }
  draft.busy = decision
  try {
    const r = await growthApi.trustResolveAppeal(a.id, { decision, resolution })
    notify((r && r.message) || '申诉已处理')
    delete taDrafts[a.id]
    await loadTrustAppealsAdmin()
  } catch (e) {
    draft.error = errText(e)
  } finally {
    draft.busy = ''
  }
}

async function submitClientRelease() {
  if (relBusy.value) return
  relFormError.value = ''
  const version = relForm.version.trim()
  const url = relForm.url.trim()
  const sha256 = relForm.sha256.trim().toLowerCase()
  if (!version || !url || !sha256) {
    relFormError.value = '请填写版本、下载地址与 SHA-256'
    return
  }
  if (!/^https:\/\//i.test(url)) {
    relFormError.value = '下载地址必须为 https:// 开头'
    return
  }
  if (!/^[a-f0-9]{64}$/.test(sha256)) {
    relFormError.value = 'SHA-256 需为 64 位十六进制字符串'
    return
  }
  relBusy.value = 'create'
  try {
    const r = await growthApi.createRelease({
      channel: relForm.channel,
      platform: relForm.platform,
      version,
      url,
      sha256,
      signature: relForm.signature.trim(),
      notes: relForm.notes.trim()
    })
    notify((r && r.message) || '客户端版本已创建（未发布）')
    relForm.version = ''
    relForm.url = ''
    relForm.sha256 = ''
    relForm.signature = ''
    relForm.notes = ''
    await loadReleases()
  } catch (e) {
    relFormError.value = errText(e)
  } finally {
    relBusy.value = ''
  }
}

async function setReleasePublished(item, publish) {
  if (relBusy.value) return
  relActionError.value = ''
  relBusy.value = `${publish ? 'publish' : 'unpublish'}:${item.id}`
  try {
    const r = publish ? await growthApi.publishRelease(item.id) : await growthApi.unpublishRelease(item.id)
    notify((r && r.message) || (publish ? '已发布' : '已撤回'))
    await loadReleases()
  } catch (e) {
    relActionError.value = errText(e)
  } finally {
    relBusy.value = ''
  }
}

/* ============================ 生命周期 ============================ */

onMounted(() => {
  const user = readStoredUser()
  if (user) who.value = user.callsign || user.username || ''
  initAccess()
})

onBeforeUnmount(() => {
  if (flashTimer) clearTimeout(flashTimer)
})
</script>

<style scoped>
.admin-growth {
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
  --shadow-soft: 0 6px 22px rgba(20, 36, 60, 0.045);
  color: var(--ink);
}

.admin-growth h1,
.admin-growth h2,
.admin-growth h3,
.admin-growth h4,
.admin-growth p {
  margin: 0;
}

.eyebrow {
  margin: 0;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.18em;
  color: var(--blue);
}

/* ---------------------------- Head ---------------------------- */
.ag-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 28px;
  flex-wrap: wrap;
  margin-bottom: 28px;
}

.ag-head h1 {
  margin: 12px 0 12px;
  font-size: clamp(30px, 3.4vw, 44px);
  line-height: 1.16;
  letter-spacing: -0.035em;
  font-weight: 700;
}

.ag-lead {
  max-width: 680px;
  font-size: 14.5px;
  line-height: 1.85;
  color: var(--ink-2);
}

.ag-head__side {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding-top: 8px;
}

.ag-who {
  font-size: 12.5px;
  color: var(--ink-3);
}

.ag-who strong {
  color: var(--ink);
  font-weight: 600;
}

/* ---------------------------- Buttons / inputs ---------------------------- */
.g-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 38px;
  padding: 8px 18px;
  border-radius: 999px;
  border: 1px solid transparent;
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.4;
  letter-spacing: -0.005em;
  cursor: pointer;
  white-space: nowrap;
  text-decoration: none;
  transition: background-color 0.22s ease, border-color 0.22s ease, color 0.22s ease, box-shadow 0.22s ease;
}

.g-btn:hover {
  text-decoration: none;
}

.g-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.g-btn:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 2px;
}

.g-btn--sm {
  min-height: 32px;
  padding: 6px 14px;
  font-size: 12.5px;
}

.g-btn--primary {
  background: var(--blue);
  color: #fff;
  box-shadow: 0 6px 18px rgba(0, 113, 227, 0.2), inset 0 1px 0 rgba(255, 255, 255, 0.2);
}

.g-btn--primary:hover:not(:disabled) {
  background: var(--blue-dark);
}

.g-btn--ghost {
  background: rgba(255, 255, 255, 0.74);
  border-color: var(--line-strong);
  color: var(--ink);
}

.g-btn--ghost:hover:not(:disabled) {
  border-color: rgba(0, 113, 227, 0.34);
  color: var(--blue);
  background: #fff;
}

.g-btn--danger {
  background: var(--danger);
  color: #fff;
}

.g-btn--danger:hover:not(:disabled) {
  background: #9d211a;
}

.text-link {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--blue);
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  text-decoration: none;
}

.text-link:hover {
  text-decoration: underline;
}

.text-link:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 2px;
  border-radius: 4px;
}

.inp {
  width: 100%;
  box-sizing: border-box;
  padding: 9px 12px;
  border-radius: 12px;
  border: 1px solid var(--line-strong);
  background: #fff;
  color: var(--ink);
  font-family: inherit;
  font-size: 13px;
  line-height: 1.55;
  transition: border-color 0.2s ease, box-shadow 0.2s ease;
}

.inp:focus {
  outline: none;
  border-color: rgba(0, 113, 227, 0.45);
  box-shadow: 0 0 0 4px rgba(0, 113, 227, 0.08);
}

.inp::placeholder {
  color: #7a7f88;
}

select.inp {
  cursor: pointer;
}

textarea.inp {
  resize: vertical;
}

.inp--sm {
  width: auto;
  min-width: 138px;
  padding: 6px 10px;
  font-size: 12.5px;
  border-radius: 10px;
}

.inp--num {
  width: 120px;
  flex: none;
}

.mono-area {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 12px;
  line-height: 1.65;
}

.mono-input {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 12px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  margin-bottom: 12px;
}

.field > span,
.field-label {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--ink-2);
}

.field > span {
  display: block;
}

.field-label .muted-line {
  font-weight: 400;
  font-size: 11.5px;
}

.inline-control {
  display: flex;
  align-items: center;
  gap: 8px;
}

.inline-control select {
  flex: 1;
  min-width: 0;
}

.check {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 12px;
  font-size: 13px;
  color: var(--ink-2);
  cursor: pointer;
}

.check input {
  width: 16px;
  height: 16px;
  accent-color: var(--blue);
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 16px;
}

.form-grid--3 {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

.span-2 {
  grid-column: 1 / -1;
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
  line-height: 1.65;
  color: var(--ink-3);
}

.form-split {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 26px;
}

.form-split > form + form {
  padding-left: 26px;
  border-left: 1px solid var(--line);
}

.form-split h4,
.detail-block h4,
.release-form h4 {
  margin: 0 0 12px;
  font-size: 14.5px;
  font-weight: 650;
  letter-spacing: -0.01em;
  color: var(--ink);
}

/* ---------------------------- Tabs / panes ---------------------------- */
.ag-tabs {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 100%;
  margin-bottom: 28px;
  padding: 5px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.68);
  -webkit-backdrop-filter: blur(22px) saturate(150%);
  backdrop-filter: blur(22px) saturate(150%);
  box-shadow: 0 8px 28px rgba(20, 36, 60, 0.04);
  overflow-x: auto;
  scrollbar-width: none;
}

.ag-tabs::-webkit-scrollbar {
  display: none;
}

.ag-tab {
  min-height: 38px;
  padding: 8px 20px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--ink-2);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition: color 0.2s ease, background-color 0.2s ease, box-shadow 0.2s ease;
}

.ag-tab:hover {
  color: var(--ink);
  background: rgba(255, 255, 255, 0.72);
}

.ag-tab.is-active {
  color: var(--blue);
  font-weight: 600;
  background: #fff;
  box-shadow: 0 6px 18px rgba(20, 36, 60, 0.08);
}

.ag-tab:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 2px;
}

.ag-pane {
  padding-bottom: 20px;
}

.pane-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 22px;
  flex-wrap: wrap;
  margin-bottom: 18px;
}

.pane-head h2 {
  margin: 0 0 7px;
  font-size: clamp(22px, 2.4vw, 28px);
  font-weight: 650;
  letter-spacing: -0.025em;
}

.pane-head p:not(.eyebrow) {
  max-width: 680px;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--ink-3);
}

.head-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.ag-cols {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
  align-items: start;
  margin-bottom: 18px;
}

.ag-col {
  display: flex;
  flex-direction: column;
  gap: 18px;
  min-width: 0;
}

.ag-col > .panel,
.ag-col > form.panel {
  margin-bottom: 0;
}

/* ---------------------------- Panels / notices ---------------------------- */
.panel {
  padding: 24px 26px;
  margin-bottom: 18px;
  border-radius: 24px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.78);
  -webkit-backdrop-filter: blur(22px) saturate(140%);
  backdrop-filter: blur(22px) saturate(140%);
  box-shadow: var(--shadow-soft);
}

.ag-col > .panel:last-child {
  margin-bottom: 0;
}

.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}

.panel-head h3 {
  margin: 0 0 6px;
  font-size: 17.5px;
  font-weight: 650;
  letter-spacing: -0.015em;
}

.panel-head p:not(.eyebrow) {
  max-width: 620px;
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--ink-3);
}

.notice {
  position: relative;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
  padding: 12px 44px 12px 16px;
  margin-bottom: 16px;
  border-radius: 14px;
  font-size: 13px;
  line-height: 1.7;
}

.notice strong {
  display: block;
  font-weight: 600;
}

.notice p {
  flex: 1 1 320px;
  min-width: 0;
}

.notice--error {
  color: var(--danger);
  background: var(--danger-bg);
  border: 1px solid rgba(179, 38, 30, 0.16);
}

.notice--error p {
  color: var(--ink-2);
}

.notice--ok {
  color: var(--ok);
  background: var(--ok-bg);
  border: 1px solid rgba(28, 122, 69, 0.16);
}

.notice--info {
  color: #145da0;
  background: var(--blue-soft);
  border: 1px solid rgba(0, 113, 227, 0.14);
}

.notice--info p {
  color: var(--ink-2);
}

.notice-close {
  position: absolute;
  top: 8px;
  right: 10px;
  width: 26px;
  height: 26px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: inherit;
  font-size: 17px;
  line-height: 1;
  cursor: pointer;
  opacity: 0.7;
}

.notice-close:hover {
  opacity: 1;
  background: rgba(20, 28, 40, 0.05);
}

.inline-error {
  padding: 9px 12px;
  margin: 8px 0;
  border-radius: 11px;
  background: var(--danger-bg);
  color: var(--danger);
  font-size: 12.5px;
  line-height: 1.65;
}

.full-line {
  flex-basis: 100%;
  width: 100%;
  box-sizing: border-box;
}

.warn-line {
  padding: 10px 13px;
  margin: 8px 0 12px;
  border-radius: 11px;
  background: var(--warn-bg);
  color: var(--warn);
  font-size: 12.5px;
  line-height: 1.7;
}

.loading-row {
  padding: 24px 4px;
  font-size: 13px;
  color: var(--ink-3);
}

.muted-line {
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--ink-3);
}

.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  padding: 48px 20px 42px;
  border-radius: 24px;
  border: 1px dashed var(--line-strong);
  background: rgba(255, 255, 255, 0.62);
}

.empty-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 52px;
  height: 52px;
  margin-bottom: 14px;
  border-radius: 17px;
  color: var(--blue);
  background: var(--blue-soft);
}

.empty strong {
  font-size: 16px;
  font-weight: 600;
}

.empty p {
  max-width: 420px;
  margin: 8px 0 16px;
  font-size: 13px;
  line-height: 1.8;
  color: var(--ink-2);
}

.empty--small {
  padding: 30px 12px 26px;
  border-style: solid;
  border-color: var(--line);
}

.empty--small strong {
  font-size: 14px;
}

.empty--small p {
  margin: 6px 0 0;
  font-size: 12.5px;
}

/* ---------------------------- Tags / pills ---------------------------- */
.tag {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  background: rgba(20, 28, 40, 0.05);
  color: var(--ink-2);
  font-size: 11.5px;
  line-height: 1.6;
  white-space: nowrap;
}

.tag--warn {
  background: var(--warn-bg);
  color: var(--warn);
}

.pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 500;
  line-height: 1.6;
  white-space: nowrap;
}

.pill--success {
  color: var(--ok);
  background: var(--ok-bg);
}

.pill--warn {
  color: var(--warn);
  background: var(--warn-bg);
}

.pill--danger {
  color: var(--danger);
  background: var(--danger-bg);
}

.pill--info {
  color: #145da0;
  background: var(--blue-soft);
}

.pill--muted {
  color: var(--ink-2);
  background: rgba(20, 28, 40, 0.055);
}

.id-chip {
  display: inline-flex;
  padding: 2px 7px;
  border-radius: 7px;
  background: rgba(20, 28, 40, 0.045);
  color: var(--ink-3);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

/* ---------------------------- Stats ---------------------------- */
.stat-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 12px;
  margin-bottom: 18px;
}

.stat-card {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-height: 116px;
  padding: 18px 20px;
  border-radius: 20px;
  border: 1px solid var(--line);
  background: rgba(250, 251, 253, 0.86);
}

.stat-label {
  font-size: 12px;
  color: var(--ink-3);
}

.stat-value {
  font-size: clamp(26px, 2.6vw, 36px);
  font-weight: 650;
  letter-spacing: -0.03em;
  line-height: 1.15;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
  word-break: break-word;
}

.stat-value--text {
  font-size: 22px;
  letter-spacing: -0.01em;
}

.stat-card small {
  margin-top: auto;
  padding-top: 6px;
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--ink-3);
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(130px, 1fr));
  gap: 8px;
}

.stats-mini {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 11px 13px;
  border-radius: 13px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.78);
}

.stats-mini span {
  font-size: 11px;
  color: var(--ink-3);
}

.stats-mini strong {
  font-size: 16px;
  font-weight: 650;
  letter-spacing: -0.02em;
  font-variant-numeric: tabular-nums;
  word-break: break-word;
}

.stats-mini .small-value {
  font-size: 12.5px;
  letter-spacing: 0;
  font-weight: 600;
}

/* ---------------------------- Tables / lists ---------------------------- */
.table-wrap {
  overflow-x: auto;
  margin: 0 -4px;
  padding: 0 4px;
}

.mini-table {
  width: 100%;
  min-width: 480px;
  border-collapse: collapse;
  font-size: 12.5px;
}

.mini-table th {
  padding: 7px 8px;
  text-align: left;
  font-weight: 600;
  font-size: 11.5px;
  color: var(--ink-3);
  border-bottom: 1px solid var(--line);
  white-space: nowrap;
}

.mini-table td {
  padding: 10px 8px;
  vertical-align: top;
  color: var(--ink-2);
  border-bottom: 1px solid var(--line);
  line-height: 1.65;
}

.mini-table tr:last-child td {
  border-bottom: 0;
}

.mini-table td strong {
  color: var(--ink);
  font-weight: 600;
}

.table-sub {
  display: block;
  margin-top: 2px;
  font-size: 11px;
  color: var(--ink-3);
  word-break: break-word;
}

.wrap-cell {
  max-width: 240px;
  word-break: break-word;
}

.plain-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.plain-row {
  padding: 11px 0;
  border-top: 1px solid var(--line);
}

.plain-row:first-child {
  border-top: 0;
  padding-top: 0;
}

.plain-row strong {
  font-size: 13px;
  font-weight: 600;
}

.plain-row__sub {
  margin-left: 8px;
  font-size: 11.5px;
  color: var(--ink-3);
}

.plain-row p {
  margin-top: 5px;
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--ink-2);
  white-space: pre-wrap;
  word-break: break-word;
}

.json-box {
  margin: 0;
  padding: 10px 12px;
  max-height: 220px;
  overflow: auto;
  border-radius: 11px;
  border: 1px solid var(--line);
  background: rgba(20, 28, 40, 0.03);
  color: var(--ink-2);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 11.5px;
  line-height: 1.65;
  white-space: pre-wrap;
  word-break: break-word;
}

/* ---------------------------- Events ---------------------------- */
.event-admin-list,
.tpl-list,
.app-list,
.booking-list,
.incident-admin-list,
.doc-admin-list,
.release-list,
.sess-list,
.gov-list,
.release-pending,
.appeal-admin-list,
.q-list,
.approval-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.event-admin {
  padding: 16px 0;
  border-top: 1px solid var(--line);
}

.event-admin:first-child {
  border-top: 0;
  padding-top: 0;
}

.event-admin:last-child {
  padding-bottom: 0;
}

.event-admin__title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.event-admin__title strong {
  font-size: 14.5px;
  font-weight: 600;
}

.event-admin__meta {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--ink-3);
}

.action-row {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  margin-top: 10px;
}

.event-stats {
  margin-top: 12px;
  padding: 14px;
  border-radius: 16px;
  border: 1px solid var(--line);
  background: rgba(250, 251, 253, 0.82);
}

.tpl-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.tpl-card {
  padding: 14px 16px;
  border-radius: 16px;
  border: 1px solid var(--line);
  background: rgba(250, 251, 253, 0.72);
}

.tpl-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 5px;
}

.tpl-card__head strong {
  font-size: 13.5px;
  font-weight: 600;
}

.tpl-desc {
  margin-bottom: 8px;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--ink-2);
}

.appeal-admin-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.appeal-admin {
  padding: 15px 16px;
  border-radius: 16px;
  border: 1px solid var(--line);
  background: rgba(250, 251, 253, 0.72);
}

.appeal-admin__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.appeal-admin__head strong {
  font-size: 13.5px;
  font-weight: 600;
}

.appeal-admin__meta {
  margin-top: 5px;
  font-size: 11.5px;
  line-height: 1.65;
  color: var(--ink-3);
}

.appeal-admin__reason {
  margin-top: 8px;
  font-size: 13px;
  line-height: 1.75;
  color: var(--ink-2);
  white-space: pre-wrap;
  word-break: break-word;
}

.appeal-admin__resolution {
  margin-top: 9px;
  padding: 9px 12px;
  border-radius: 11px;
  background: rgba(20, 28, 40, 0.035);
}

.appeal-admin__resolution span {
  display: block;
  margin-bottom: 2px;
  font-size: 11px;
  font-weight: 600;
  color: var(--ink-3);
}

.appeal-admin__resolution p {
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--ink-2);
  white-space: pre-wrap;
  word-break: break-word;
}

.appeal-admin__form {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 11px;
}

.appeal-admin__form .inp:not(.inp--num) {
  flex: 1 1 240px;
}

/* ---------------------------- Academy ---------------------------- */
.gate {
  padding: 18px 20px;
  border-radius: 18px;
  border: 1px solid var(--line);
}

.gate--open {
  background: rgba(28, 122, 69, 0.055);
  border-color: rgba(28, 122, 69, 0.18);
}

.gate--closed {
  background: rgba(255, 159, 10, 0.055);
  border-color: rgba(255, 159, 10, 0.2);
}

.gate__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.gate__head strong {
  font-size: 15.5px;
  font-weight: 650;
  letter-spacing: -0.01em;
}

.gate--closed .gate__head strong {
  color: var(--warn);
}

.gate--open .gate__head strong {
  color: var(--ok);
}

.gate-reasons {
  margin: 10px 0 0;
  padding-left: 20px;
  font-size: 12.5px;
  line-height: 1.8;
  color: var(--ink-2);
}

.gate-counts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  margin-top: 12px;
  font-size: 12px;
  color: var(--ink-3);
}

.gate-counts strong {
  color: var(--ink);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.scroll-box {
  max-height: 360px;
  overflow: auto;
  padding-right: 4px;
}

.q-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.q-item {
  padding: 12px 14px;
  border-radius: 14px;
  border: 1px solid var(--line);
  background: rgba(250, 251, 253, 0.72);
}

.q-item__head {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  flex-wrap: wrap;
}

.q-item__head strong {
  flex: 1 1 200px;
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.65;
  word-break: break-word;
}

.q-options {
  margin: 8px 0 0;
  padding-left: 20px;
  font-size: 12px;
  line-height: 1.8;
  color: var(--ink-3);
}

.q-options li.is-correct {
  color: var(--ok);
  font-weight: 600;
}

.q-item .muted-line {
  margin-top: 5px;
}

.import-box {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}

.import-box .field-label {
  margin-bottom: 6px;
}

.import-box textarea {
  margin-bottom: 4px;
}

.release-pending {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.release-pending__item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  padding: 11px 14px;
  border-radius: 14px;
  border: 1px solid var(--line);
  background: rgba(250, 251, 253, 0.72);
}

.release-pending__main {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.release-pending__main strong {
  font-size: 13px;
  font-weight: 600;
}

.app-card {
  padding: 16px 0;
  border-top: 1px solid var(--line);
}

.app-card:first-child {
  border-top: 0;
  padding-top: 0;
}

.app-card:last-child {
  padding-bottom: 0;
}

.app-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.app-card__who {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.app-card__who strong {
  font-size: 14px;
  font-weight: 600;
}

.app-card__meta {
  margin-top: 7px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--ink-3);
}

.app-card__motivation {
  margin-top: 6px;
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--ink-2);
  white-space: pre-wrap;
  word-break: break-word;
}

.app-detail {
  margin-top: 12px;
  padding: 16px;
  border-radius: 16px;
  border: 1px solid var(--line);
  background: rgba(250, 251, 253, 0.82);
}

.detail-block {
  padding: 0 0 14px;
  margin-bottom: 14px;
  border-bottom: 1px solid var(--line);
}

.detail-block:last-child {
  padding-bottom: 0;
  margin-bottom: 0;
  border-bottom: 0;
}

.approval-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 12px;
}

.approval-list li {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  padding: 8px 10px;
  border-radius: 11px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.78);
  font-size: 12px;
}

.booking-item {
  padding: 11px 13px;
  margin-top: 8px;
  border-radius: 13px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.72);
}

.booking-item__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 4px;
}

.booking-item__head strong {
  font-size: 12.5px;
  font-weight: 600;
}

.booking-form {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 7px;
  margin-top: 9px;
}

.booking-form .inp--sm {
  min-width: 100px;
}

/* ---------------------------- Access / governance ---------------------------- */
.gov-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.gov-card {
  padding: 16px 18px;
  border-radius: 17px;
  border: 1px solid var(--line);
  background: rgba(250, 251, 253, 0.72);
}

.gov-card__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.gov-card__title {
  display: flex;
  flex-direction: column;
  gap: 5px;
  align-items: flex-start;
  min-width: 0;
}

.gov-card__title strong {
  font-size: 14.5px;
  font-weight: 600;
  line-height: 1.55;
  word-break: break-word;
}

.gov-detail {
  margin-top: 8px;
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--ink-2);
  white-space: pre-wrap;
  word-break: break-word;
}

.gov-meta {
  margin-top: 7px;
  font-size: 11.5px;
  line-height: 1.7;
  color: var(--ink-3);
  word-break: break-word;
}

.approval-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 9px;
}

.approval-chip {
  padding: 3px 9px;
  border-radius: 9px;
  background: var(--blue-soft);
  color: #145da0;
  font-size: 11.5px;
  line-height: 1.6;
  word-break: break-word;
}

.fold {
  margin-top: 8px;
}

.fold summary {
  font-size: 12px;
  font-weight: 500;
  color: var(--blue);
  cursor: pointer;
  outline: none;
}

.fold summary:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 2px;
  border-radius: 4px;
}

.fold .json-box {
  margin-top: 7px;
}

.gov-note {
  margin-top: 8px;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--ink-2);
  white-space: pre-wrap;
  word-break: break-word;
}

.gov-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 11px;
  padding-top: 11px;
  border-top: 1px dashed var(--line);
}

.gov-actions .inp:not(.inp--sm) {
  flex: 1 1 240px;
}

.gov-actions .muted-line {
  flex: 1 1 auto;
}

/* ---------------------------- Sessions ---------------------------- */
.sess-card {
  padding: 15px 0;
  border-top: 1px solid var(--line);
}

.sess-card:first-child {
  border-top: 0;
  padding-top: 0;
}

.sess-card:last-child {
  padding-bottom: 0;
}

.sess-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.sess-card__who {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.sess-card__who strong {
  font-size: 14px;
  font-weight: 600;
}

.sess-card__meta {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--ink-3);
  word-break: break-word;
}

.sess-card__flags {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 7px;
  font-size: 12px;
}

.flag-reason {
  color: var(--danger);
  line-height: 1.6;
  word-break: break-word;
}

.sess-action {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 9px;
}

.sess-action .inp {
  flex: 1 1 240px;
}

/* ---------------------------- Docs & releases ---------------------------- */
.doc-admin {
  padding: 12px 0;
  border-top: 1px solid var(--line);
}

.doc-admin:first-child {
  border-top: 0;
  padding-top: 0;
}

.doc-admin:last-child {
  padding-bottom: 0;
}

.doc-admin__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 4px;
}

.doc-admin__head strong {
  font-size: 13.5px;
  font-weight: 600;
}

.doc-admin__changelog {
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--ink-2);
}

.incident-admin {
  padding: 12px 0;
  border-top: 1px solid var(--line);
}

.incident-admin:first-child {
  border-top: 0;
  padding-top: 0;
}

.incident-admin__head {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  margin-bottom: 4px;
}

.incident-admin__head strong {
  font-size: 13px;
  font-weight: 600;
}

.incident-admin .g-btn {
  margin-top: 8px;
}

.release-form {
  padding-bottom: 16px;
  margin-bottom: 14px;
  border-bottom: 1px solid var(--line);
}

.release-card {
  padding: 14px 0;
  border-top: 1px solid var(--line);
}

.release-card:first-child {
  border-top: 0;
  padding-top: 0;
}

.release-card:last-child {
  padding-bottom: 0;
}

.release-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.release-card__head .action-row {
  margin-top: 0;
}

.release-card__title {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.release-card__title strong {
  font-size: 14.5px;
  font-weight: 650;
}

.release-card__meta {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.7;
  word-break: break-all;
}

.release-card__meta a {
  color: var(--blue);
  text-decoration: none;
}

.release-card__meta a:hover {
  text-decoration: underline;
}

.release-card__sha {
  margin-top: 4px;
  font-size: 11.5px;
  line-height: 1.7;
  color: var(--ink-3);
  word-break: break-all;
}

.release-card__sha code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 11px;
  color: var(--ink-2);
}

.release-card__notes {
  margin-top: 6px;
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--ink-2);
  white-space: pre-wrap;
  word-break: break-word;
}

/* ---------------------------- Responsive ---------------------------- */
@media (max-width: 980px) {
  .ag-cols,
  .form-split,
  .form-grid--3 {
    grid-template-columns: 1fr;
  }

  .form-split > form + form {
    padding-left: 0;
    border-left: 0;
    padding-top: 20px;
    border-top: 1px solid var(--line);
  }
}

@media (max-width: 680px) {
  .form-grid {
    grid-template-columns: 1fr;
  }

  .panel {
    padding: 20px 18px;
    border-radius: 20px;
  }

  .ag-tabs {
    display: flex;
    width: 100%;
    box-sizing: border-box;
  }

  .ag-tab {
    padding: 8px 15px;
    font-size: 13px;
  }

  .pane-head {
    gap: 10px;
  }

  .inline-control {
    flex-wrap: wrap;
  }

  .inline-control select {
    flex-basis: 100%;
  }

  .stat-value {
    font-size: 28px;
  }
}
</style>
