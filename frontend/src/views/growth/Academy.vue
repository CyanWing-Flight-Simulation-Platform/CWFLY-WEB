<template>
  <GrowthShell>
    <div class="academy">
      <header class="ac-head">
        <div>
          <p class="eyebrow">ATC ACADEMY</p>
          <h1>ATC 培养学院</h1>
          <p class="ac-lead">
            从学员到席位管制员：申请、面试、理论、模拟机、实习与双人放行，一条清晰、可追踪的成长路径。
          </p>
        </div>
        <span v-if="gate" class="head-state" :class="gateOpen ? 'is-open' : 'is-closed'">
          {{ gateOpen ? 'R3 已开放' : 'R3 尚未开放' }}
        </span>
      </header>

      <!-- ============ 公开 gate 状态 ============ -->
      <section class="gate-card" :class="{ 'gate-card--closed': gate && !gateOpen }" aria-labelledby="gate-title">
        <div v-if="gateLoading && !gate" class="gate-loading" aria-live="polite">
          <span class="spinner" aria-hidden="true"></span>正在确认学院开放状态…
        </div>
        <div v-else-if="gateError && !gate" class="gate-error">
          <h2 id="gate-title">暂时无法读取学院状态</h2>
          <p role="alert">{{ gateError }}</p>
          <button type="button" class="g-btn g-btn--primary g-btn--sm" :disabled="gateLoading" @click="loadGate">重新加载</button>
        </div>
        <template v-else-if="gate">
          <div class="gate-top">
            <span class="gate-mark" :class="gateOpen ? 'gate-mark--ok' : 'gate-mark--warn'" aria-hidden="true">
              <svg v-if="gateOpen" viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="m5 12.5 4.2 4.2L19 7" />
              </svg>
              <template v-else>!</template>
            </span>
            <div class="gate-copy">
              <p class="eyebrow">R3 GO / NO-GO</p>
              <h2 id="gate-title">{{ gateOpen ? 'ATC 培养学院已开放' : 'R3 尚未开放' }}</h2>
              <p v-if="gateOpen">
                申请、理论考试与模拟机预约均已开放。完成全部阶段并通过双人放行复核后，将获得对应席位资格。
              </p>
              <p v-else>
                缺少教员 / 考官 / 题库等必要条件，学院暂时无法开放申请。我们不会展示无法使用的假流程；条件满足后本页会自动开放。
              </p>
            </div>
          </div>

          <div v-if="!gateOpen && gateReasons.length" class="gate-reasons">
            <span>尚未满足的开放条件</span>
            <ul>
              <li v-for="(reason, i) in gateReasons" :key="i">{{ reason }}</li>
            </ul>
          </div>

          <div class="gate-grid">
            <div v-for="check in gateChecks" :key="check.label" class="gate-check" :class="{ 'is-ok': check.ok }">
              <span class="gate-check__label">{{ check.label }}</span>
              <strong>{{ check.detail }}</strong>
              <span class="gate-check__state">{{ check.ok ? '已满足' : '待满足' }}</span>
            </div>
          </div>
          <p class="gate-foot">
            学院采用 R3 硬门禁：学院启用、有效教员、有效考官与达到最低题量的理论题库全部满足后才开放申请。
          </p>
        </template>
      </section>

      <!-- ============ 培养路径 ============ -->
      <section class="path" aria-labelledby="path-title">
        <header class="sec-head">
          <p class="eyebrow">THE PATH</p>
          <h2 id="path-title">从学员到席位管制员</h2>
          <p>六个阶段，每一步都有清晰的产出与审核人。</p>
        </header>
        <ol class="path-grid">
          <li v-for="(step, i) in ACADEMY_STEPS" :key="step.key" class="path-item">
            <span class="path-no" aria-hidden="true">{{ String(i + 1).padStart(2, '0') }}</span>
            <h3>{{ step.label }}</h3>
            <p>{{ step.desc }}</p>
          </li>
        </ol>
      </section>

      <!-- ============ 申请与进度 ============ -->
      <section id="apply" class="main-sec" aria-labelledby="my-title">
        <h2 id="my-title" class="sr-only">我的申请</h2>

        <div v-if="flash" class="notice notice--ok" role="status">
          <div><strong>操作成功</strong><p>{{ flash }}</p></div>
          <button type="button" class="notice-close" aria-label="关闭提示" @click="flash = ''">×</button>
        </div>

        <!-- 未登录 -->
        <div v-if="!loggedIn" class="login-card">
          <div>
            <h3>登录后查看申请资格与进度</h3>
            <p>
              使用 CWFLY 账号登录，系统会展示你的资格参考、申请阶段、理论考试与模拟机预约。
              {{ gateOpen ? '学院当前已开放，登录后即可提交申请。' : '学院当前尚未开放，开放后即可提交申请。' }}
            </p>
          </div>
          <div class="login-ops">
            <router-link :to="loginTo" class="g-btn g-btn--primary">{{ gateOpen ? '登录并开始申请' : '登录查看我的申请' }}</router-link>
            <router-link :to="registerTo" class="g-btn g-btn--ghost">注册账号</router-link>
          </div>
        </div>

        <template v-else>
          <div v-if="meLoading && !me" class="loading-card" aria-live="polite">
            <span class="spinner" aria-hidden="true"></span>正在读取你的学院档案…
          </div>
          <div v-else-if="meError && !me" class="state-card">
            <h3>暂时无法读取学院档案</h3>
            <p role="alert">{{ meError }}</p>
            <div class="state-ops">
              <button type="button" class="g-btn g-btn--primary g-btn--sm" :disabled="meLoading" @click="loadMe">重新加载</button>
            </div>
          </div>

          <template v-else-if="me">
            <div v-if="actionError" class="notice notice--error" role="alert">
              <div><strong>操作未完成</strong><p>{{ actionError }}</p></div>
              <button type="button" class="notice-close" aria-label="关闭提示" @click="actionError = ''">×</button>
            </div>

            <div v-if="!gateOpen && !application" class="closed-note">
              学院尚未开放申请。你可以先阅读上方培养路径，开放后本页会自动显示申请表单。
            </div>

            <!-- 已有申请 -->
            <template v-if="application">
              <article class="app-card">
                <header class="app-head">
                  <div>
                    <p class="eyebrow">MY APPLICATION</p>
                    <h3>{{ POSITION_LABELS[application.targetPosition] || application.targetPosition || 'ATC 学员申请' }}</h3>
                    <p class="app-sub">申请编号 #{{ application.id }} · 提交于 {{ fmtDateTime(application.createdAt) }}</p>
                  </div>
                  <span class="app-status" :class="`tone--${academyStatusMeta(application.status).tone}`">
                    {{ academyStatusMeta(application.status).label }}
                  </span>
                </header>

                <ol class="steps" aria-label="申请进度">
                  <li
                    v-for="(step, i) in ACADEMY_STEPS"
                    :key="step.key"
                    class="step"
                    :class="`is-${stepState(i)}`"
                  >
                    <span class="step-dot" aria-hidden="true">{{ stepState(i) === 'done' ? '✓' : i + 1 }}</span>
                    <span class="step-label">{{ step.label }}</span>
                  </li>
                </ol>

                <p v-if="application.status === 'rejected' || application.status === 'withdrawn'" class="app-closed-note">
                  {{ application.status === 'rejected'
                    ? '本次申请未通过。你可以查看下方记录后重新发起申请。'
                    : '本次申请已撤回。如仍有意愿，可重新提交申请。' }}
                </p>

                <dl v-if="appFacts.length" class="facts">
                  <div v-for="fact in appFacts" :key="fact.label" class="fact">
                    <dt>{{ fact.label }}</dt>
                    <dd>{{ fact.value }}</dd>
                  </div>
                </dl>

                <div v-if="application.motivation" class="app-text">
                  <span>申请动机</span>
                  <p>{{ application.motivation }}</p>
                </div>
                <div v-if="application.experience" class="app-text">
                  <span>相关经历</span>
                  <p>{{ application.experience }}</p>
                </div>

                <!-- 撤回 -->
                <div
                  v-if="gateOpen && isActiveStatus(application.status)"
                  class="withdraw-row"
                >
                  <template v-if="withdrawConfirm">
                    <span class="confirm-label">确认撤回本次申请？撤回后可在开放期间重新申请。</span>
                    <button type="button" class="g-btn g-btn--danger g-btn--sm" :disabled="withdrawing" @click="withdrawApplication">
                      {{ withdrawing ? '撤回中…' : '确认撤回' }}
                    </button>
                    <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="withdrawing" @click="withdrawConfirm = false">暂不</button>
                  </template>
                  <button v-else type="button" class="text-btn" @click="withdrawConfirm = true">撤回申请</button>
                </div>
              </article>

              <!-- 阶段操作：等待面试 -->
              <div
                v-if="application.status === 'applied' || application.status === 'interview_scheduled'"
                class="stage-card"
              >
                <h3>{{ application.status === 'interview_scheduled' ? '面试已安排' : '申请已提交，等待安排面试' }}</h3>
                <p v-if="application.status === 'interview_scheduled'">
                  面试时间：{{ fmtDateTime(application.interviewAt) }}。请提前准备并准时参加；面试结果会同步到本页。
                </p>
                <p v-else>
                  管理员会尽快查看你的申请并安排面试。面试安排后本页会显示时间与备注，你也可以留意站内通知。
                </p>
                <p v-if="application.interviewNote" class="stage-quote">面试备注：{{ application.interviewNote }}</p>
              </div>

              <!-- 阶段操作：理论考试 -->
              <div v-if="application.status === 'interview_passed'" id="theory" class="stage-card">
                <template v-if="!theoryOpen">
                  <h3>面试通过，下一关：理论考试</h3>
                  <p>
                    理论考试检验你对管制规则、席位职责与运行安全的掌握。提交后只显示分数与是否通过，不下发正确答案。
                  </p>
                  <div class="stage-meta">
                    <span>通过分数：{{ gate?.settings?.passScore ?? 80 }} 分</span>
                    <span v-if="theoryRemaining != null">剩余尝试：{{ theoryRemaining }} 次</span>
                    <span>题目从有效题库中抽取</span>
                  </div>
                  <div class="stage-ops">
                    <button type="button" class="g-btn g-btn--primary" :disabled="theoryLoading" @click="startTheory">
                      {{ theoryLoading ? '正在准备试卷…' : '开始理论考试' }}
                    </button>
                  </div>
                  <div v-if="theoryError" class="notice notice--error" role="alert">
                    <div><strong>暂时无法开始理论考试</strong><p>{{ theoryError }}</p></div>
                  </div>
                </template>

                <template v-else>
                  <div class="exam-head">
                    <div>
                      <p class="eyebrow">THEORY EXAM</p>
                      <h3>理论考试 · 第 {{ theory?.attemptNo ?? 1 }} 次尝试</h3>
                    </div>
                    <button type="button" class="close-x" aria-label="收起理论考试" @click="closeTheory">×</button>
                  </div>

                  <template v-if="theoryResult && !theoryResult.passed">
                    <div class="theory-fail">
                      <div class="score-box">
                        <strong>{{ theoryResult.score }}</strong>
                        <span>分</span>
                      </div>
                      <div>
                        <h4>本次未达到通过分数</h4>
                        <p>
                          答对 {{ theoryResult.correctCount ?? 0 }} / {{ theoryResult.total ?? theoryQuestions.length }} 题，
                          本次得分 {{ theoryResult.score }} 分（{{ theoryResult.passScore ?? theory?.passScore ?? 80 }} 分通过）。
                          题目不提供答案回顾；请复习后重新作答。
                        </p>
                        <p v-if="(theoryResult.attemptsRemaining ?? theory?.remainingAttempts ?? 0) <= 0" class="theory-limit">
                          本阶段尝试次数已用完，请联系管理员或等待下一次安排。
                        </p>
                      </div>
                    </div>
                    <div class="form-actions">
                      <button
                        v-if="(theoryResult.attemptsRemaining ?? theory?.remainingAttempts ?? 0) > 0"
                        type="button"
                        class="g-btn g-btn--primary"
                        :disabled="theoryLoading"
                        @click="startTheory"
                      >
                        {{ theoryLoading ? '正在准备试卷…' : '重新答题' }}
                      </button>
                      <button type="button" class="g-btn g-btn--ghost" @click="closeTheory">关闭</button>
                    </div>
                    <div v-if="theoryError" class="notice notice--error" role="alert">{{ theoryError }}</div>
                  </template>

                  <template v-else>
                    <p class="exam-lead">
                      共 {{ theoryQuestions.length }} 题，通过分数 {{ theory?.passScore ?? 80 }} 分。
                      请全部作答后提交；提交后不再显示正确答案。
                    </p>
                    <ol class="theory-list">
                      <li v-for="(q, qi) in theoryQuestions" :key="q.id ?? qi" class="theory-q">
                        <p class="theory-prompt"><span aria-hidden="true">{{ qi + 1 }}.</span>{{ q.prompt }}</p>
                        <div class="options" role="radiogroup" :aria-label="`第 ${qi + 1} 题选项`">
                          <button
                            v-for="(opt, oi) in q.options"
                            :key="oi"
                            type="button"
                            role="radio"
                            class="option"
                            :class="{ 'is-selected': theoryAnswers[qi] === oi }"
                            :aria-checked="theoryAnswers[qi] === oi ? 'true' : 'false'"
                            @click="chooseTheory(qi, oi)"
                          >
                            <span class="option-letter" aria-hidden="true">{{ letterOf(oi) }}</span>
                            <span class="option-text">{{ opt }}</span>
                          </button>
                        </div>
                      </li>
                    </ol>
                    <div v-if="theoryError" class="notice notice--error" role="alert">
                      <div><strong>提交未成功</strong><p>{{ theoryError }}</p></div>
                    </div>
                    <div class="form-actions">
                      <button
                        type="button"
                        class="g-btn g-btn--primary"
                        :disabled="theorySubmitting || !allTheoryAnswered"
                        @click="submitTheory"
                      >
                        {{ theorySubmitting ? '正在提交试卷…' : '提交理论试卷' }}
                      </button>
                      <button type="button" class="g-btn g-btn--ghost" :disabled="theorySubmitting" @click="closeTheory">暂不提交</button>
                      <span v-if="!allTheoryAnswered" class="form-note">
                        还有 {{ theoryQuestions.length - theoryAnsweredCount }} 题未作答
                      </span>
                    </div>
                  </template>
                </template>
              </div>

              <!-- 阶段操作：模拟机预约 -->
              <div
                v-if="application.status === 'exam_passed' || application.status === 'sim_training'"
                id="booking"
                class="stage-card"
              >
                <h3>{{ application.status === 'exam_passed' ? '理论通过，预约模拟机训练' : '模拟机阶段：预约训练或考核' }}</h3>
                <p>
                  选择时段并填写具备有效资格的教员或考官 CID。提交后由对方确认；考核通过并完成实习后，进入双人放行复核。
                </p>

                <template v-if="gateOpen">
                  <div class="kind-tabs" role="tablist" aria-label="预约类型">
                    <button
                      v-if="canBookTraining"
                      type="button"
                      role="tab"
                      class="kind-tab"
                      :class="{ 'is-active': bookingKind === 'training' }"
                      :aria-selected="bookingKind === 'training' ? 'true' : 'false'"
                      @click="setBookingKind('training')"
                    >
                      培训预约
                    </button>
                    <button
                      v-if="canBookExam"
                      type="button"
                      role="tab"
                      class="kind-tab"
                      :class="{ 'is-active': bookingKind === 'exam' }"
                      :aria-selected="bookingKind === 'exam' ? 'true' : 'false'"
                      @click="setBookingKind('exam')"
                    >
                      考核预约
                    </button>
                  </div>

                  <div class="form-grid">
                    <label v-if="bookingKind === 'training'" class="field">
                      <span class="field-label">教员 CID <em>*</em></span>
                      <input v-model.trim="bookingForm.trainerCid" class="g-input" type="text" inputmode="numeric" autocomplete="off" placeholder="具备有效 atc.instructor 资格的 CID">
                    </label>
                    <label v-else class="field">
                      <span class="field-label">考官 CID <em>*</em></span>
                      <input v-model.trim="bookingForm.examinerCid" class="g-input" type="text" inputmode="numeric" autocomplete="off" placeholder="具备有效 atc.examiner 资格的 CID">
                    </label>
                    <label class="field">
                      <span class="field-label">开始时间 <em>*</em></span>
                      <input v-model="bookingForm.slotStart" class="g-input" type="datetime-local">
                    </label>
                    <label class="field">
                      <span class="field-label">结束时间 <em>*</em></span>
                      <input v-model="bookingForm.slotEnd" class="g-input" type="datetime-local">
                    </label>
                    <label class="field field--full">
                      <span class="field-label">备注</span>
                      <input v-model.trim="bookingForm.note" class="g-input" type="text" maxlength="200" autocomplete="off" placeholder="选填：希望训练的科目或时段说明">
                    </label>
                  </div>
                  <p class="form-hint">
                    时段按你的本地时间填写。考核考官不得与该申请的培训教员为同一人；资格与回避规则由后端校验。
                  </p>
                  <div v-if="bookingError" class="notice notice--error" role="alert">
                    <div><strong>预约未成功</strong><p>{{ bookingError }}</p></div>
                  </div>
                  <div class="form-actions">
                    <button type="button" class="g-btn g-btn--primary" :disabled="bookingSubmitting" @click="submitBooking">
                      {{ bookingSubmitting ? '正在提交预约…' : bookingKind === 'training' ? '提交培训预约' : '提交考核预约' }}
                    </button>
                  </div>
                </template>
                <p v-else class="form-hint">学院当前未开放，暂停新的预约。已有预约仍会在下方展示。</p>
              </div>

              <!-- 模拟机考核通过 -->
              <div v-if="application.status === 'sim_exam_passed'" class="stage-card">
                <h3>模拟机考核通过，等待实习带教</h3>
                <p>
                  你的模拟机考核已经通过。实习时长由管理员记录并确认，达到最低要求后会进入双人放行复核。
                </p>
                <div class="stage-meta">
                  <span>最低实习时长：{{ gate?.settings?.minInternshipMinutes ?? '—' }} 分钟</span>
                  <span v-if="application.internshipMinutes != null">当前已记录：{{ application.internshipMinutes }} 分钟</span>
                </div>
              </div>

              <!-- 放行复核 -->
              <div v-if="application.status === 'final_review'" class="stage-card">
                <h3>实习已完成，进入双人放行复核</h3>
                <p>
                  放行需要两名不同的有效教员或考官分别签批，且审核人不能是申请人本人。
                  当前进度以管理员审核记录为准，签批完成前无需重复提交。
                </p>
              </div>

              <!-- 已放行 -->
              <div v-if="application.status === 'released'" class="stage-card stage-card--ok">
                <span class="stage-ok-mark" aria-hidden="true">
                  <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                    <path d="m5 12.5 4.2 4.2L19 7" />
                  </svg>
                </span>
                <h3>已通过放行复核</h3>
                <p>
                  恭喜！你已获得对应席位资格，可在活动或排班中按资格使用席位。放行时间：{{ fmtDateTime(application.releasedAt) }}。
                </p>
                <div class="stage-ops">
                  <router-link to="/events-v2" class="g-btn g-btn--primary g-btn--sm">前往活动中心</router-link>
                  <router-link to="/trust" class="g-btn g-btn--ghost g-btn--sm">查看公开名录</router-link>
                </div>
              </div>

              <!-- 未通过 / 撤回后重新申请 -->
              <div
                v-if="(application.status === 'rejected' || application.status === 'withdrawn') && gateOpen && !showApplyForm"
                class="stage-card"
              >
                <h3>{{ application.status === 'rejected' ? '本次申请未通过' : '本次申请已撤回' }}</h3>
                <p>如仍希望加入 ATC 培养计划，可以在学院开放期间重新提交申请；新的申请会重新走完整流程。</p>
                <div class="stage-ops">
                  <button type="button" class="g-btn g-btn--primary g-btn--sm" @click="openApplyForm">重新申请</button>
                </div>
              </div>

              <!-- 历史申请 -->
              <details v-if="applications.length > 1" class="history">
                <summary>历史申请（{{ applications.length }} 条）</summary>
                <ul>
                  <li v-for="(item, i) in applications" :key="item.id ?? i">
                    <span>#{{ item.id }} · {{ POSITION_LABELS[item.targetPosition] || item.targetPosition }} · {{ fmtDateTime(item.createdAt) }}</span>
                    <span class="history-status">{{ academyStatusMeta(item.status).label }}</span>
                  </li>
                </ul>
              </details>
            </template>

            <!-- 申请表单 -->
            <div v-if="gateOpen && (showApplyForm || !application)" class="apply-card">
              <header class="apply-head">
                <p class="eyebrow">{{ application ? 'RE-APPLY' : 'APPLICATION' }}</p>
                <h3>{{ application ? '重新提交 ATC 学员申请' : '提交 ATC 学员申请' }}</h3>
                <p>
                  请选择希望成长的目标席位，并说明你的申请动机与相关经历。提交后管理员会安排面试；
                  面试通过后依次进入理论考试、模拟机与放行流程。
                </p>
              </header>

              <div v-if="eligibility" class="eligibility">
                <span class="elig-title">资格参考（提示，不强制）</span>
                <div class="elig-row">
                  <span>累计飞行 {{ eligibility.pilotMinutes ?? 0 }} 分钟</span>
                  <span>账号已注册 {{ eligibility.accountAgeHours ?? 0 }} 小时</span>
                  <span :class="eligibility.eligible ? 'elig-ok' : ''">
                    {{ eligibility.eligible ? '当前满足参考条件' : '可先提交申请，由管理员综合评估' }}
                  </span>
                </div>
                <p v-if="eligibility.hints && eligibility.hints.length">{{ eligibility.hints.join('；') }}</p>
                <p v-if="eligibility.missing && eligibility.missing.length">待补充：{{ eligibility.missing.join('；') }}</p>
              </div>

              <div class="field-block">
                <span class="field-label">目标席位 <em>*</em></span>
                <div class="pos-grid" role="radiogroup" aria-label="目标席位">
                  <button
                    v-for="p in POSITIONS"
                    :key="p.value"
                    type="button"
                    role="radio"
                    class="pos-card"
                    :class="{ 'is-active': applyForm.targetPosition === p.value }"
                    :aria-checked="applyForm.targetPosition === p.value ? 'true' : 'false'"
                    @click="applyForm.targetPosition = p.value"
                  >
                    <strong>{{ p.value }}</strong>
                    <span>{{ p.desc }}</span>
                  </button>
                </div>
              </div>

              <label class="field field--full">
                <span class="field-label">申请动机 <em>*</em></span>
                <textarea
                  v-model="applyForm.motivation"
                  class="g-input"
                  rows="4"
                  maxlength="2000"
                  placeholder="为什么想成为 ATC 管制员？你希望在哪个席位上成长？"
                ></textarea>
                <span class="counter">{{ applyForm.motivation.length }} / 2000</span>
              </label>

              <label class="field field--full">
                <span class="field-label">相关经历与学习计划 <em>*</em></span>
                <textarea
                  v-model="applyForm.experience"
                  class="g-input"
                  rows="4"
                  maxlength="2000"
                  placeholder="飞行 / 管制相关经历、学习过的规则或对训练时间的安排"
                ></textarea>
                <span class="counter">{{ applyForm.experience.length }} / 2000</span>
              </label>

              <div v-if="applyError" class="notice notice--error" role="alert">
                <div><strong>申请未提交成功</strong><p>{{ applyError }}</p></div>
              </div>

              <div class="form-actions">
                <button type="button" class="g-btn g-btn--primary" :disabled="applySubmitting" @click="submitApply">
                  {{ applySubmitting ? '正在提交申请…' : '提交申请' }}
                </button>
                <button v-if="application" type="button" class="g-btn g-btn--ghost" :disabled="applySubmitting" @click="showApplyForm = false">
                  取消
                </button>
              </div>
            </div>

            <!-- 我的预约 -->
            <section v-if="bookings.length" class="bookings-card" aria-labelledby="bookings-title">
              <header class="bookings-head">
                <h3 id="bookings-title">我的预约</h3>
                <span class="count">{{ bookings.length }} 条</span>
              </header>
              <ul class="booking-list">
                <li v-for="b in bookings" :key="b.id" class="booking-row">
                  <div class="booking-main">
                    <div class="booking-title">
                      <span class="booking-kind" :class="{ 'is-exam': b.kind === 'exam' }">{{ b.kind === 'exam' ? '模拟机考核' : '模拟机培训' }}</span>
                      <span class="booking-status" :class="`tone--${bookingStatusMeta(b.status).tone}`">{{ bookingStatusMeta(b.status).label }}</span>
                    </div>
                    <p class="booking-time">{{ fmtDateTime(b.slotStart) }} – {{ fmtDateTime(b.slotEnd) }}</p>
                    <p class="booking-meta">
                      <template v-if="b.trainerCid">教员 CID {{ b.trainerCid }}</template>
                      <template v-if="b.trainerCid && b.examinerCid"> · </template>
                      <template v-if="b.examinerCid">考官 CID {{ b.examinerCid }}</template>
                      <template v-if="b.resultScore != null"> · 成绩 {{ b.resultScore }} 分</template>
                    </p>
                    <p v-if="b.note" class="booking-note">备注：{{ b.note }}</p>
                  </div>
                  <div class="booking-ops">
                    <template v-if="cancelBookingId === b.id">
                      <button
                        type="button"
                        class="g-btn g-btn--danger g-btn--sm"
                        :disabled="cancellingBookingId === b.id"
                        @click="cancelBooking(b)"
                      >
                        {{ cancellingBookingId === b.id ? '取消中…' : '确认取消' }}
                      </button>
                      <button type="button" class="g-btn g-btn--ghost g-btn--sm" :disabled="cancellingBookingId === b.id" @click="cancelBookingId = null">
                        暂不
                      </button>
                    </template>
                    <button
                      v-else-if="canCancelBooking(b) && gateOpen"
                      type="button"
                      class="text-btn"
                      @click="cancelBookingId = b.id"
                    >
                      取消预约
                    </button>
                  </div>
                </li>
              </ul>
            </section>
          </template>
        </template>
      </section>
    </div>
  </GrowthShell>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import GrowthShell from '@/components/growth/GrowthShell.vue'
import { growthApi } from '@/api'
import {
  ACADEMY_STEPS,
  POSITION_LABELS,
  academyStatusMeta,
  dataOf,
  errText,
  fmtDateTime,
  isLoggedIn,
  localInputToIso,
  normalizeOptions
} from './_shared'

const route = useRoute()

const loggedIn = ref(false)
const gate = ref(null)
const gateLoading = ref(true)
const gateError = ref('')

const me = ref(null)
const meLoading = ref(false)
const meError = ref('')

const flash = ref('')
let flashTimer = null
const actionError = ref('')
const withdrawConfirm = ref(false)
const withdrawing = ref(false)

const showApplyForm = ref(false)
const applyForm = ref({ targetPosition: '', motivation: '', experience: '' })
const applySubmitting = ref(false)
const applyError = ref('')

const theoryOpen = ref(false)
const theoryLoading = ref(false)
const theorySubmitting = ref(false)
const theoryError = ref('')
const theory = ref(null)
const theoryAnswers = ref([])
const theoryResult = ref(null)

const bookingKind = ref('training')
const bookingForm = ref({ trainerCid: '', examinerCid: '', slotStart: '', slotEnd: '', note: '' })
const bookingSubmitting = ref(false)
const bookingError = ref('')
const cancelBookingId = ref(null)
const cancellingBookingId = ref(null)

const POSITIONS = [
  { value: 'GND', desc: '地面席 · 滑行与地面运行' },
  { value: 'DEL', desc: '放行席 · 离港放行与协调' },
  { value: 'TWR', desc: '塔台席 · 跑道与起落运行' },
  { value: 'APP', desc: '进近席 · 进离场排序与引导' },
  { value: 'CTR', desc: '区域席 · 航路与扇区管制' }
]

const ACTIVE_STATUSES = ['applied', 'interview_scheduled', 'interview_passed', 'exam_passed', 'sim_training', 'sim_exam_passed', 'final_review']

const loginTo = computed(() => ({ path: '/login', query: { redirect: '/academy' } }))
const registerTo = computed(() => ({ path: '/register', query: { redirect: '/academy' } }))

const gateOpen = computed(() => !!gate.value?.open)
const gateReasons = computed(() => (Array.isArray(gate.value?.reasons) ? gate.value.reasons.filter(Boolean).map(String) : []))
const gateChecks = computed(() => {
  const g = gate.value || {}
  const s = g.settings || {}
  const enabled = s.enabled === 1 || s.enabled === true || s.enabled === '1'
  const minQ = Number(s.minTheoryQuestions ?? g.minTheoryQuestions ?? 5)
  const qCount = Number(g.theoryQuestionCount ?? 0)
  const inst = Number(g.instructorCount ?? 0)
  const exam = Number(g.examinerCount ?? 0)
  return [
    { label: '学院总开关', ok: enabled, detail: enabled ? '已启用' : '未启用' },
    { label: '有效教员', ok: inst >= 1, detail: `${inst} 名` },
    { label: '有效考官', ok: exam >= 1, detail: `${exam} 名` },
    { label: '理论题库', ok: minQ > 0 && qCount >= minQ, detail: `${qCount} / ${minQ} 题` }
  ]
})

const applications = computed(() => {
  const list = Array.isArray(me.value?.applications) ? me.value.applications.slice() : []
  if (me.value?.application && !list.some((a) => a && a.id === me.value.application.id)) {
    list.unshift(me.value.application)
  }
  return list
})
const application = computed(() => me.value?.application || applications.value[0] || null)
const bookings = computed(() => (Array.isArray(me.value?.bookings) ? me.value.bookings : []))
const eligibility = computed(() => (me.value?.eligibility && typeof me.value.eligibility === 'object' ? me.value.eligibility : null))

const theoryQuestions = computed(() => (Array.isArray(theory.value?.questions) ? theory.value.questions : []))
const theoryAnsweredCount = computed(() => theoryAnswers.value.filter((a) => Number.isInteger(a) && a >= 0).length)
const allTheoryAnswered = computed(() => theoryQuestions.value.length > 0 && theoryAnsweredCount.value === theoryQuestions.value.length)
const theoryRemaining = computed(() => {
  if (theoryResult.value && theoryResult.value.attemptsRemaining != null) return Number(theoryResult.value.attemptsRemaining)
  if (theory.value && theory.value.remainingAttempts != null) return Number(theory.value.remainingAttempts)
  return null
})

const canBookTraining = computed(() => ['exam_passed', 'sim_training'].includes(application.value?.status))
const canBookExam = computed(() => application.value?.status === 'sim_training')

const appFacts = computed(() => {
  const app = application.value
  if (!app) return []
  const rows = []
  const add = (label, value) => {
    if (value == null || value === '') return
    rows.push({ label, value: String(value) })
  }
  add('目标席位', POSITION_LABELS[app.targetPosition] || app.targetPosition)
  add('最近更新', app.updatedAt ? fmtDateTime(app.updatedAt) : '')
  add('面试安排', app.interviewAt ? fmtDateTime(app.interviewAt) : '')
  add('面试备注', app.interviewNote)
  add('理论尝试', app.theoryAttempts != null ? `${app.theoryAttempts} 次` : '')
  add('模拟机考核成绩', app.simExamScore != null ? `${app.simExamScore} 分` : '')
  add('模拟机考核时间', app.simExamAt ? fmtDateTime(app.simExamAt) : '')
  add('实习时长', app.internshipMinutes != null ? `${app.internshipMinutes} 分钟` : '')
  add('实习备注', app.internshipNote)
  add('放行时间', app.releasedAt ? fmtDateTime(app.releasedAt) : '')
  return rows
})

function isActiveStatus(status) {
  return ACTIVE_STATUSES.includes(status)
}

function stepState(i) {
  const status = application.value?.status
  if (!status) return 'todo'
  if (status === 'released') return 'done'
  if (status === 'rejected' || status === 'withdrawn') return 'todo'
  const idx = { applied: 1, interview_scheduled: 1, interview_passed: 2, exam_passed: 3, sim_training: 3, sim_exam_passed: 4, final_review: 5 }[status] ?? 0
  if (i < idx) return 'done'
  if (i === idx) return 'active'
  return 'todo'
}

function bookingStatusMeta(status) {
  switch (status) {
    case 'requested': return { label: '待确认', tone: 'warn' }
    case 'approved': return { label: '已确认', tone: 'info' }
    case 'completed': return { label: '已完成', tone: 'success' }
    case 'failed': return { label: '未通过', tone: 'danger' }
    case 'cancelled': return { label: '已取消', tone: 'muted' }
    default: return { label: status || '未知状态', tone: 'muted' }
  }
}

function canCancelBooking(b) {
  return b && ['requested', 'approved'].includes(String(b.status || '').toLowerCase())
}

function letterOf(i) {
  return String.fromCharCode(65 + i)
}

function setFlash(text) {
  flash.value = text
  if (flashTimer) clearTimeout(flashTimer)
  flashTimer = setTimeout(() => { flash.value = '' }, 6000)
}

function scrollToId(id) {
  nextTick(() => {
    const el = document.getElementById(id)
    if (el && typeof el.scrollIntoView === 'function') el.scrollIntoView({ behavior: 'smooth', block: 'start' })
  })
}

/* ---------- 数据加载 ---------- */
async function loadGate() {
  gateLoading.value = true
  gateError.value = ''
  try {
    const r = await growthApi.academyStatus()
    const data = dataOf(r)
    if (data && typeof data === 'object') gate.value = data
  } catch (e) {
    gateError.value = errText(e, '暂时无法读取学院状态，请稍后重试')
  } finally {
    gateLoading.value = false
  }
}

function trainingDone() {
  const app = application.value
  if (!app) return false
  if (app.simTrainingDone === 1 || app.simTrainingDone === true) return true
  return bookings.value.some((b) => b && b.kind === 'training' && String(b.status || '').toLowerCase() === 'completed')
}

function syncBookingKind() {
  const status = application.value?.status
  if (status === 'exam_passed') {
    bookingKind.value = 'training'
  } else if (status === 'sim_training') {
    bookingKind.value = trainingDone() ? 'exam' : 'training'
  }
}

async function loadMe() {
  if (!loggedIn.value) return
  meLoading.value = true
  meError.value = ''
  try {
    const r = await growthApi.academyMe()
    const data = dataOf(r)
    me.value = data && typeof data === 'object' ? data : null
    if (me.value?.gate && typeof me.value.gate === 'object') gate.value = me.value.gate
    if (me.value && !me.value.application && applications.value.length === 0) {
      showApplyForm.value = gateOpen.value
    }
    if (me.value?.application) {
      const status = me.value.application.status
      if (status !== 'rejected' && status !== 'withdrawn') showApplyForm.value = false
    }
    syncBookingKind()
  } catch (e) {
    meError.value = errText(e, '暂时无法读取学院档案，请稍后重试')
  } finally {
    meLoading.value = false
  }
}

/* ---------- 申请 ---------- */
function openApplyForm() {
  applyError.value = ''
  showApplyForm.value = true
  scrollToId('apply')
}

async function submitApply() {
  if (applySubmitting.value) return
  applyError.value = ''
  const f = applyForm.value
  const targetPosition = String(f.targetPosition || '')
  const motivation = String(f.motivation || '').trim()
  const experience = String(f.experience || '').trim()
  if (!targetPosition) {
    applyError.value = '请选择目标席位（GND / DEL / TWR / APP / CTR）。'
    return
  }
  if (motivation.length < 10) {
    applyError.value = '请用至少 10 个字说明你的申请动机。'
    return
  }
  if (!experience) {
    applyError.value = '请填写相关经历或学习计划。'
    return
  }
  applySubmitting.value = true
  try {
    await growthApi.academyApply({ targetPosition, motivation, experience })
    applyForm.value = { targetPosition: '', motivation: '', experience: '' }
    showApplyForm.value = false
    setFlash('申请已提交。管理员安排面试后，本页会显示面试时间与进度。')
    await loadMe()
  } catch (e) {
    applyError.value = errText(e, '提交申请失败，请稍后重试')
    if (/尚未开放|NOT_OPEN/i.test(applyError.value)) loadGate()
  } finally {
    applySubmitting.value = false
  }
}

async function withdrawApplication() {
  if (!application.value || withdrawing.value) return
  withdrawing.value = true
  actionError.value = ''
  try {
    await growthApi.academyWithdraw(application.value.id)
    withdrawConfirm.value = false
    setFlash('申请已撤回。如仍有意愿，可在学院开放期间重新提交申请。')
    await loadMe()
  } catch (e) {
    withdrawConfirm.value = false
    actionError.value = errText(e, '撤回申请失败，请稍后重试')
    if (/尚未开放|NOT_OPEN/i.test(actionError.value)) loadGate()
  } finally {
    withdrawing.value = false
  }
}

/* ---------- 理论考试 ---------- */
async function startTheory() {
  if (!application.value || theoryLoading.value) return
  theoryLoading.value = true
  theoryError.value = ''
  try {
    const r = await growthApi.academyTheoryStart(application.value.id)
    const data = dataOf(r) || {}
    const qs = (Array.isArray(data.questions) ? data.questions : []).map((q) => ({
      ...q,
      options: normalizeOptions(q.options)
    }))
    if (!qs.length) throw new Error('题库暂时没有可用题目，请稍后再试')
    theory.value = {
      questions: qs,
      passScore: data.passScore ?? gate.value?.settings?.passScore ?? 80,
      total: data.total ?? qs.length,
      attemptNo: data.attemptNo ?? 1,
      remainingAttempts: data.remainingAttempts,
      maxAttempts: data.maxAttempts
    }
    theoryAnswers.value = new Array(qs.length).fill(-1)
    theoryResult.value = null
    theoryOpen.value = true
    scrollToId('theory')
  } catch (e) {
    theoryError.value = errText(e, '暂时无法开始理论考试，请稍后重试')
    if (/尚未开放|NOT_OPEN/i.test(theoryError.value)) loadGate()
  } finally {
    theoryLoading.value = false
  }
}

function chooseTheory(qi, oi) {
  if (theorySubmitting.value) return
  const next = theoryAnswers.value.slice()
  next[qi] = oi
  theoryAnswers.value = next
  theoryError.value = ''
}

async function submitTheory() {
  if (!application.value || theorySubmitting.value || !allTheoryAnswered.value) return
  theorySubmitting.value = true
  theoryError.value = ''
  try {
    const r = await growthApi.academyTheorySubmit(application.value.id, theoryAnswers.value.slice())
    const data = dataOf(r) || {}
    if (data.passed) {
      theoryOpen.value = false
      theory.value = null
      theoryResult.value = null
      setFlash(`理论考试通过（${data.score ?? '—'} 分）。下一步：预约模拟机训练。`)
      await loadMe()
      scrollToId('booking')
    } else {
      theoryResult.value = data
      if (theory.value && data.attemptsRemaining != null) theory.value.remainingAttempts = data.attemptsRemaining
      scrollToId('theory')
    }
  } catch (e) {
    theoryError.value = errText(e, '提交试卷失败，请稍后重试')
    if (/尚未开放|NOT_OPEN/i.test(theoryError.value)) loadGate()
  } finally {
    theorySubmitting.value = false
  }
}

function closeTheory() {
  if (theorySubmitting.value) return
  theoryOpen.value = false
  theory.value = null
  theoryResult.value = null
  theoryError.value = ''
}

/* ---------- 预约 ---------- */
function setBookingKind(kind) {
  if (kind === 'exam' && !canBookExam.value) return
  if (kind === 'training' && !canBookTraining.value) return
  bookingKind.value = kind
  bookingError.value = ''
}

async function submitBooking() {
  if (!application.value || bookingSubmitting.value) return
  bookingError.value = ''
  const kind = bookingKind.value
  const f = bookingForm.value
  const cid = kind === 'training' ? String(f.trainerCid || '').trim() : String(f.examinerCid || '').trim()
  if (!cid) {
    bookingError.value = kind === 'training' ? '请填写教员 CID。' : '请填写考官 CID。'
    return
  }
  if (!f.slotStart || !f.slotEnd) {
    bookingError.value = '请选择预约的开始时间与结束时间。'
    return
  }
  const slotStart = localInputToIso(f.slotStart)
  const slotEnd = localInputToIso(f.slotEnd)
  if (!slotStart || !slotEnd) {
    bookingError.value = '预约时间格式不正确，请重新选择。'
    return
  }
  if (new Date(slotEnd).getTime() <= new Date(slotStart).getTime()) {
    bookingError.value = '结束时间必须晚于开始时间。'
    return
  }
  bookingSubmitting.value = true
  try {
    const payload = {
      kind,
      slotStart,
      slotEnd,
      note: f.note ? f.note.trim() : undefined
    }
    if (kind === 'training') payload.trainerCid = cid
    else payload.examinerCid = cid
    await growthApi.academyBook(application.value.id, payload)
    bookingForm.value = { trainerCid: '', examinerCid: '', slotStart: '', slotEnd: '', note: '' }
    setFlash(kind === 'training' ? '培训预约已提交，等待教员确认。' : '考核预约已提交，等待考官确认。')
    await loadMe()
  } catch (e) {
    bookingError.value = errText(e, '提交预约失败，请稍后重试')
    if (/尚未开放|NOT_OPEN/i.test(bookingError.value)) loadGate()
  } finally {
    bookingSubmitting.value = false
  }
}

async function cancelBooking(b) {
  if (!b || cancellingBookingId.value) return
  cancellingBookingId.value = b.id
  actionError.value = ''
  try {
    await growthApi.academyCancelBooking(b.id)
    cancelBookingId.value = null
    setFlash('预约已取消。')
    await loadMe()
  } catch (e) {
    cancelBookingId.value = null
    actionError.value = errText(e, '取消预约失败，请稍后重试')
    if (/尚未开放|NOT_OPEN/i.test(actionError.value)) loadGate()
  } finally {
    cancellingBookingId.value = null
  }
}

onMounted(async () => {
  loggedIn.value = isLoggedIn()
  await loadGate()
  if (loggedIn.value) await loadMe()
  if (route.hash === '#apply') scrollToId('apply')
})

onBeforeUnmount(() => {
  if (flashTimer) clearTimeout(flashTimer)
})
</script>

<style scoped>
.academy {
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
  padding-top: 44px;
}
h1, h2, h3, h4, p { margin: 0; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }
.eyebrow { font-size: 11.5px; font-weight: 600; letter-spacing: 0.18em; color: var(--blue); margin: 0; }

/* ---------- buttons & inputs ---------- */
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
.g-btn--primary { background: var(--blue); color: #fff; box-shadow: 0 8px 22px rgba(0, 113, 227, 0.22), inset 0 1px 0 rgba(255, 255, 255, 0.22); }
.g-btn--primary:hover:not(:disabled) { background: var(--blue-dark); }
.g-btn--ghost { background: rgba(255, 255, 255, 0.72); border-color: var(--line-strong); color: var(--ink); }
.g-btn--ghost:hover:not(:disabled) { border-color: rgba(0, 113, 227, 0.34); color: var(--blue); background: #fff; }
.g-btn--danger { background: var(--danger); color: #fff; }
.g-btn--danger:hover:not(:disabled) { background: #9d211b; }
.g-btn--sm { min-height: 38px; padding: 7px 16px; font-size: 13px; }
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
textarea.g-input { resize: vertical; line-height: 1.65; min-height: 100px; }
.g-input::placeholder { color: var(--ink-3); opacity: 0.75; }
.g-input:focus { border-color: var(--blue); box-shadow: 0 0 0 3px rgba(0, 113, 227, 0.14); }

/* ---------- header ---------- */
.ac-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 24px; flex-wrap: wrap; margin-bottom: 30px; }
.ac-head h1 { font-size: clamp(34px, 4.2vw, 52px); line-height: 1.12; letter-spacing: -0.032em; font-weight: 700; margin: 14px 0 16px; }
.ac-lead { font-size: 16px; line-height: 1.85; color: var(--ink-2); max-width: 620px; }
.head-state {
  flex: none;
  font-size: 12.5px;
  font-weight: 500;
  padding: 6px 14px;
  border-radius: 999px;
  margin-top: 8px;
  white-space: nowrap;
}
.head-state.is-open { color: var(--ok); background: var(--ok-bg); }
.head-state.is-closed { color: var(--warn); background: var(--warn-bg); }

/* ---------- gate card ---------- */
.gate-card {
  border-radius: 28px;
  padding: 32px 34px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.82);
  box-shadow: var(--shadow);
  -webkit-backdrop-filter: blur(22px) saturate(140%);
  backdrop-filter: blur(22px) saturate(140%);
  outline: 1px solid rgba(255, 255, 255, 0.8);
  outline-offset: -1px;
}
.gate-card--closed { background: linear-gradient(180deg, rgba(255, 251, 245, 0.95), rgba(255, 255, 255, 0.88) 55%); }
.gate-loading, .gate-error { display: flex; align-items: center; gap: 10px; font-size: 14px; color: var(--ink-3); padding: 8px 0; flex-wrap: wrap; }
.gate-error { flex-direction: column; align-items: flex-start; }
.gate-error h2 { font-size: 21px; font-weight: 650; color: var(--ink); }
.gate-error p { font-size: 13.5px; line-height: 1.7; color: var(--ink-2); }
.gate-top { display: flex; align-items: flex-start; gap: 20px; }
.gate-mark { flex: none; width: 52px; height: 52px; border-radius: 17px; display: inline-flex; align-items: center; justify-content: center; font-size: 20px; font-weight: 600; }
.gate-mark--ok { color: var(--ok); background: var(--ok-bg); }
.gate-mark--warn { color: var(--warn); background: var(--warn-bg); }
.gate-copy h2 { font-size: clamp(23px, 2.4vw, 30px); font-weight: 650; letter-spacing: -0.025em; margin: 9px 0 10px; }
.gate-copy p:not(.eyebrow) { font-size: 14px; line-height: 1.85; color: var(--ink-2); max-width: 680px; }

.gate-reasons { margin-top: 20px; padding: 14px 18px; border-radius: 16px; background: var(--warn-bg); border: 1px solid rgba(146, 88, 0, 0.14); }
.gate-reasons > span { font-size: 12px; font-weight: 600; color: var(--warn); letter-spacing: 0.02em; }
.gate-reasons ul { margin: 7px 0 0; padding-left: 18px; color: var(--ink-2); font-size: 13.5px; line-height: 1.85; }

.gate-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 1px; background: var(--line); border: 1px solid var(--line); border-radius: 18px; overflow: hidden; margin-top: 24px; }
.gate-check { background: rgba(250, 251, 253, 0.9); padding: 14px 18px; display: flex; flex-direction: column; gap: 3px; }
.gate-check__label { font-size: 11.5px; color: var(--ink-3); }
.gate-check strong { font-size: 17px; font-weight: 600; letter-spacing: -0.01em; color: var(--ink); line-height: 1.35; }
.gate-check__state { font-size: 11.5px; color: var(--warn); }
.gate-check.is-ok .gate-check__state { color: var(--ok); }
.gate-foot { font-size: 12px; line-height: 1.75; color: var(--ink-3); margin-top: 16px; }

/* ---------- path ---------- */
.path { padding: 66px 0 58px; }
.sec-head { max-width: 560px; margin-bottom: 26px; }
.sec-head h2 { font-size: clamp(25px, 2.8vw, 34px); font-weight: 700; letter-spacing: -0.028em; line-height: 1.25; margin: 10px 0 9px; }
.sec-head p:not(.eyebrow) { font-size: 14px; line-height: 1.8; color: var(--ink-2); }
.path-grid { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0 36px; }
.path-item { padding: 22px 0 24px; border-top: 1px solid var(--line); }
.path-no { font-size: 11.5px; letter-spacing: 0.08em; color: var(--ink-3); font-variant-numeric: tabular-nums; }
.path-item h3 { font-size: 17px; font-weight: 600; letter-spacing: -0.012em; margin: 8px 0 6px; }
.path-item p { font-size: 13.5px; line-height: 1.8; color: var(--ink-2); }

/* ---------- notices ---------- */
.notice { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 13px 16px; border-radius: 14px; font-size: 13px; line-height: 1.7; margin-bottom: 14px; }
.notice strong { display: block; font-weight: 600; }
.notice p { margin-top: 2px; }
.notice--ok { background: var(--ok-bg); border: 1px solid rgba(28, 122, 69, 0.16); color: var(--ok); }
.notice--ok p { color: var(--ink-2); }
.notice--error { background: var(--danger-bg); border: 1px solid rgba(179, 38, 30, 0.16); color: var(--danger); }
.notice--error p { color: var(--ink-2); }
.notice--info { background: rgba(0, 113, 227, 0.045); border: 1px solid rgba(0, 113, 227, 0.1); color: var(--ink-2); }
.notice-close { flex: none; border: none; background: none; color: inherit; font-size: 18px; line-height: 1.2; cursor: pointer; padding: 0 4px; }

.main-sec { padding-top: 8px; }
.closed-note { font-size: 13px; line-height: 1.8; color: var(--ink-2); background: rgba(20, 28, 40, 0.03); border: 1px solid var(--line); border-radius: 14px; padding: 13px 17px; margin-bottom: 16px; }
.login-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  flex-wrap: wrap;
  padding: 28px 30px;
  border: 1px solid var(--line);
  border-radius: 24px;
  background: rgba(255, 255, 255, 0.82);
  box-shadow: var(--shadow-soft);
}
.login-card h3 { font-size: 20px; font-weight: 650; letter-spacing: -0.02em; margin-bottom: 7px; }
.login-card p { font-size: 13.5px; line-height: 1.8; color: var(--ink-2); max-width: 560px; }
.login-ops { display: flex; gap: 10px; flex-wrap: wrap; }
.loading-card { display: flex; align-items: center; gap: 10px; font-size: 14px; color: var(--ink-3); padding: 30px 4px; }
.state-card { text-align: center; padding: 40px 20px; border: 1px dashed var(--line-strong); border-radius: 22px; background: rgba(250, 251, 253, 0.6); }
.state-card h3 { font-size: 19px; font-weight: 650; }
.state-card p { font-size: 13px; line-height: 1.75; color: var(--ink-2); margin: 8px 0 16px; }
.state-ops { display: flex; justify-content: center; gap: 10px; flex-wrap: wrap; }
.spinner { width: 16px; height: 16px; border-radius: 50%; border: 2px solid rgba(0, 113, 227, 0.16); border-top-color: var(--blue); animation: spin 0.8s linear infinite; flex: none; display: inline-block; }
@keyframes spin { to { transform: rotate(360deg); } }

/* ---------- application card ---------- */
.app-card {
  border: 1px solid var(--line);
  border-radius: 24px;
  background: rgba(255, 255, 255, 0.84);
  box-shadow: var(--shadow-soft);
  padding: 28px 30px;
  margin-bottom: 16px;
}
.app-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 18px; flex-wrap: wrap; }
.app-head h3 { font-size: 24px; font-weight: 650; letter-spacing: -0.022em; margin: 9px 0 6px; }
.app-sub { font-size: 12.5px; color: var(--ink-3); }
.app-status { flex: none; font-size: 12.5px; font-weight: 500; padding: 5px 12px; border-radius: 999px; white-space: nowrap; }
.tone--success { color: var(--ok); background: var(--ok-bg); }
.tone--info { color: #145da0; background: rgba(0, 113, 227, 0.08); }
.tone--warn { color: var(--warn); background: var(--warn-bg); }
.tone--danger { color: var(--danger); background: var(--danger-bg); }
.tone--muted { color: var(--ink-3); background: rgba(20, 28, 40, 0.05); }

.steps { list-style: none; display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 8px; margin: 26px 0 22px; padding: 0; }
.step { position: relative; display: flex; flex-direction: column; gap: 7px; padding-top: 2px; }
.step::before { content: ''; position: absolute; top: 12px; left: 26px; right: -8px; height: 2px; background: rgba(20, 28, 40, 0.07); }
.step:last-child::before { display: none; }
.step.is-done::before { background: rgba(0, 113, 227, 0.35); }
.step-dot {
  position: relative;
  z-index: 1;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--ink-3);
  background: #fff;
  border: 1px solid var(--line-strong);
  font-variant-numeric: tabular-nums;
}
.step.is-done .step-dot { background: var(--blue); border-color: var(--blue); color: #fff; }
.step.is-active .step-dot { border-color: var(--blue); color: var(--blue); box-shadow: 0 0 0 4px rgba(0, 113, 227, 0.08); }
.step-label { font-size: 12px; line-height: 1.45; color: var(--ink-3); }
.step.is-active .step-label { color: var(--ink); font-weight: 600; }
.step.is-done .step-label { color: var(--ink-2); }

.app-closed-note { font-size: 13px; line-height: 1.75; color: var(--ink-2); background: rgba(20, 28, 40, 0.03); border-radius: 12px; padding: 11px 15px; margin-bottom: 14px; }
.facts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1px; background: var(--line); border: 1px solid var(--line); border-radius: 16px; overflow: hidden; margin: 16px 0; }
.fact { background: rgba(250, 251, 253, 0.88); padding: 11px 15px; min-width: 0; }
.fact dt { font-size: 11.5px; color: var(--ink-3); margin-bottom: 3px; }
.fact dd { margin: 0; font-size: 13px; font-weight: 500; color: var(--ink); line-height: 1.6; overflow-wrap: anywhere; }
.app-text { margin-top: 14px; }
.app-text > span { display: block; font-size: 11.5px; color: var(--ink-3); margin-bottom: 4px; }
.app-text p { font-size: 13.5px; line-height: 1.85; color: var(--ink-2); white-space: pre-wrap; overflow-wrap: anywhere; }
.withdraw-row { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 10px; margin-top: 18px; padding-top: 14px; border-top: 1px solid var(--line); }
.confirm-label { font-size: 12.5px; color: var(--ink-3); }

/* ---------- stage cards ---------- */
.stage-card {
  border: 1px solid var(--line);
  border-radius: 22px;
  background: rgba(255, 255, 255, 0.78);
  box-shadow: var(--shadow-soft);
  padding: 24px 28px;
  margin-bottom: 16px;
  scroll-margin-top: 100px;
}
.stage-card h3 { font-size: 20px; font-weight: 650; letter-spacing: -0.02em; margin-bottom: 8px; }
.stage-card > p { font-size: 13.5px; line-height: 1.85; color: var(--ink-2); max-width: 700px; }
.stage-meta { display: flex; flex-wrap: wrap; gap: 7px 20px; margin-top: 13px; font-size: 12.5px; color: var(--ink-3); }
.stage-quote { margin-top: 12px; padding: 10px 14px; border-radius: 12px; background: rgba(250, 251, 253, 0.9); border: 1px solid var(--line); font-size: 13px !important; }
.stage-ops { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 18px; }
.stage-card--ok { background: linear-gradient(180deg, rgba(247, 253, 249, 0.92), rgba(255, 255, 255, 0.86) 70%); }
.stage-ok-mark { width: 44px; height: 44px; border-radius: 15px; display: inline-flex; align-items: center; justify-content: center; background: var(--ok-bg); color: var(--ok); margin-bottom: 12px; }

/* ---------- theory exam ---------- */
.exam-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; margin-bottom: 8px; }
.exam-head h3 { margin: 8px 0 0; }
.exam-lead { font-size: 13.5px; line-height: 1.8; color: var(--ink-2); margin: 6px 0 16px; }
.theory-list { list-style: none; margin: 0 0 6px; padding: 0; display: flex; flex-direction: column; gap: 20px; }
.theory-q { padding-top: 20px; border-top: 1px solid var(--line); }
.theory-q:first-child { border-top: none; padding-top: 4px; }
.theory-prompt { font-size: 15.5px; font-weight: 600; line-height: 1.65; color: var(--ink); margin-bottom: 10px; }
.theory-prompt span { color: var(--ink-3); margin-right: 6px; font-weight: 500; }
.options { display: flex; flex-direction: column; gap: 8px; }
.option {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  width: 100%;
  text-align: left;
  padding: 12px 14px;
  border-radius: 13px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.8);
  color: var(--ink);
  font-family: inherit;
  font-size: 14px;
  line-height: 1.6;
  cursor: pointer;
  transition: border-color 0.18s ease, background-color 0.18s ease, box-shadow 0.18s ease;
}
.option:hover { border-color: rgba(0, 113, 227, 0.32); background: #fff; }
.option:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }
.option.is-selected { border-color: rgba(0, 113, 227, 0.55); background: rgba(0, 113, 227, 0.055); box-shadow: inset 0 0 0 1px rgba(0, 113, 227, 0.22); }
.option-letter { flex: none; width: 25px; height: 25px; border-radius: 50%; border: 1px solid var(--line-strong); display: inline-flex; align-items: center; justify-content: center; font-size: 11.5px; font-weight: 600; color: var(--ink-3); }
.option.is-selected .option-letter { background: var(--blue); border-color: var(--blue); color: #fff; }
.option-text { flex: 1; min-width: 0; }
.theory-fail { display: flex; align-items: flex-start; gap: 20px; padding: 8px 0 6px; }
.score-box { flex: none; width: 88px; height: 88px; border-radius: 22px; background: var(--warn-bg); color: var(--warn); display: flex; flex-direction: column; align-items: center; justify-content: center; line-height: 1.1; }
.score-box strong { font-size: 32px; font-weight: 700; letter-spacing: -0.03em; }
.score-box span { font-size: 11.5px; margin-top: 3px; }
.theory-fail h4 { font-size: 18px; font-weight: 650; letter-spacing: -0.015em; margin-bottom: 6px; }
.theory-fail p { font-size: 13.5px; line-height: 1.8; color: var(--ink-2); }
.theory-limit { color: var(--warn) !important; margin-top: 8px; }

.kind-tabs { display: inline-flex; gap: 3px; padding: 3px; border-radius: 999px; background: rgba(20, 28, 40, 0.045); margin: 16px 0 16px; }
.kind-tab { border: none; background: transparent; border-radius: 999px; padding: 7px 16px; font-family: inherit; font-size: 13px; color: var(--ink-2); cursor: pointer; }
.kind-tab.is-active { background: #fff; color: var(--ink); font-weight: 600; box-shadow: 0 2px 6px rgba(20, 36, 60, 0.08); }
.kind-tab:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }

.form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 14px; }
.field, .field-block { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.field--full { grid-column: 1 / -1; }
.field-label { font-size: 12.5px; color: var(--ink-2); font-weight: 500; }
.field-label em { color: var(--danger); font-style: normal; margin-left: 2px; }
.field-block { margin-bottom: 16px; }
.form-hint { font-size: 12px; line-height: 1.7; color: var(--ink-3); margin-top: 10px; }
.form-note { font-size: 12.5px; color: var(--ink-3); align-self: center; }
.form-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 16px; }
.counter { align-self: flex-end; font-size: 11.5px; color: var(--ink-3); }

/* ---------- apply form ---------- */
.apply-card {
  border: 1px solid var(--line);
  border-radius: 24px;
  background: rgba(255, 255, 255, 0.84);
  box-shadow: var(--shadow-soft);
  padding: 28px 30px;
  margin-bottom: 16px;
  scroll-margin-top: 100px;
}
.apply-head { margin-bottom: 18px; }
.apply-head h3 { font-size: 23px; font-weight: 650; letter-spacing: -0.022em; margin: 9px 0 9px; }
.apply-head p:not(.eyebrow) { font-size: 13.5px; line-height: 1.85; color: var(--ink-2); max-width: 680px; }
.eligibility { background: rgba(250, 251, 253, 0.88); border: 1px solid var(--line); border-radius: 16px; padding: 14px 18px; margin-bottom: 18px; }
.elig-title { display: block; font-size: 12px; font-weight: 600; color: var(--ink-2); margin-bottom: 7px; }
.elig-row { display: flex; flex-wrap: wrap; gap: 6px 18px; font-size: 12.5px; color: var(--ink-2); line-height: 1.7; }
.elig-ok { color: var(--ok); font-weight: 500; }
.eligibility p { font-size: 12px; line-height: 1.7; color: var(--ink-3); margin-top: 5px; }
.pos-grid { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; }
.pos-card { display: flex; flex-direction: column; gap: 3px; text-align: left; padding: 11px 12px; border: 1px solid var(--line); border-radius: 13px; background: #fff; font-family: inherit; cursor: pointer; transition: border-color 0.18s ease, background-color 0.18s ease, box-shadow 0.18s ease; }
.pos-card strong { font-size: 14px; font-weight: 600; color: var(--ink); letter-spacing: 0.01em; }
.pos-card span { font-size: 11px; line-height: 1.5; color: var(--ink-3); }
.pos-card:hover { border-color: rgba(0, 113, 227, 0.3); }
.pos-card.is-active { border-color: rgba(0, 113, 227, 0.5); background: rgba(0, 113, 227, 0.045); box-shadow: inset 0 0 0 1px rgba(0, 113, 227, 0.2); }
.pos-card:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }
.apply-card > .field { margin-bottom: 16px; }

/* ---------- bookings ---------- */
.bookings-card { border: 1px solid var(--line); border-radius: 22px; background: rgba(255, 255, 255, 0.78); box-shadow: var(--shadow-soft); padding: 22px 28px; margin-bottom: 16px; }
.bookings-head { display: flex; align-items: baseline; gap: 9px; margin-bottom: 4px; }
.bookings-head h3 { font-size: 19px; font-weight: 650; letter-spacing: -0.02em; }
.count { font-size: 12px; color: var(--ink-3); }
.booking-list { list-style: none; margin: 0; padding: 0; }
.booking-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; flex-wrap: wrap; padding: 14px 0; border-top: 1px solid var(--line); }
.booking-row:first-child { border-top: none; }
.booking-main { min-width: 0; }
.booking-title { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; margin-bottom: 5px; }
.booking-kind { font-size: 12px; font-weight: 500; padding: 2px 9px; border-radius: 7px; color: #145da0; background: rgba(0, 113, 227, 0.08); }
.booking-kind.is-exam { color: #8a5200; background: rgba(255, 159, 10, 0.12); }
.booking-status { font-size: 11.5px; padding: 2px 8px; border-radius: 7px; }
.booking-time { font-size: 13px; color: var(--ink); font-weight: 500; line-height: 1.65; font-variant-numeric: tabular-nums; }
.booking-meta { font-size: 12px; color: var(--ink-3); line-height: 1.65; margin-top: 2px; }
.booking-note { font-size: 12px; color: var(--ink-2); line-height: 1.65; margin-top: 3px; }
.booking-ops { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }

.history { border-top: 1px solid var(--line); padding-top: 14px; margin-top: 4px; }
.history summary { font-size: 12.5px; color: var(--ink-3); cursor: pointer; }
.history ul { list-style: none; margin: 10px 0 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.history li { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; font-size: 12.5px; color: var(--ink-2); }
.history-status { color: var(--ink-3); }

@media (max-width: 900px) {
  .academy { padding-top: 26px; }
  .gate-card { padding: 24px 22px; border-radius: 24px; }
  .gate-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .path { padding: 46px 0 40px; }
  .path-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 26px; }
  .steps { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px 8px; }
  .step:nth-child(3)::before { display: none; }
  .facts { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .pos-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
@media (max-width: 620px) {
  .gate-card { padding: 20px 16px; }
  .gate-top { gap: 14px; }
  .gate-mark { width: 42px; height: 42px; border-radius: 14px; }
  .gate-grid { grid-template-columns: 1fr 1fr; }
  .path-grid { grid-template-columns: 1fr; gap: 0; }
  .login-card, .app-card, .stage-card, .apply-card, .bookings-card { padding: 20px 18px; border-radius: 20px; }
  .steps { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .step:nth-child(3)::before { display: block; }
  .step:nth-child(2n)::before { display: none; }
  .facts { grid-template-columns: 1fr; }
  .pos-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .form-grid { grid-template-columns: 1fr; }
  .theory-fail { flex-direction: column; gap: 14px; }
  .ac-head h1 { margin: 10px 0 12px; }
}
@media (prefers-reduced-motion: reduce) {
  .g-btn, .option, .pos-card, .kind-tab { transition: none; }
  .spinner { animation-duration: 1.6s; }
}
</style>
