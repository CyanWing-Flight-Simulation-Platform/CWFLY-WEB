<template>
  <section
    class="bind-code-card"
    :class="{ 'bind-code-card--expired': !active }"
    aria-label="QQ 绑定验证码"
  >
    <div class="bind-code-card__head">
      <div>
        <p class="bind-code-card__eyebrow">QQ 绑定验证码</p>
        <h2 class="bind-code-card__title">
          {{ active ? '在 QQ 群内发送此验证码' : (code ? '验证码已过期' : '验证码仅显示一次') }}
        </h2>
      </div>
      <span class="bind-code-card__pill" :class="active ? 'is-active' : 'is-expired'">
        {{ active ? '有效' : '已失效' }}
      </span>
    </div>

    <div class="bind-code-card__code" :class="{ 'is-expired': !active }">
      <span class="bind-code-card__digits" aria-label="8 位绑定验证码">
        {{ code ? formatted : '•••• ••••' }}
      </span>
      <span class="bind-code-card__timer" aria-label="验证码剩余有效时间">
        {{ active ? countdown : '--:--' }}
      </span>
    </div>

    <div class="bind-code-card__actions">
      <button
        type="button"
        class="bind-code-card__copy"
        :disabled="!active"
        :aria-label="copied === 'code' ? '验证码已复制' : '复制验证码'"
        @click="copy(code, 'code')"
      >
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <rect x="9" y="9" width="11" height="11" rx="2" />
          <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
        </svg>
        {{ copied === 'code' ? '已复制' : '复制验证码' }}
      </button>
      <button
        type="button"
        class="bind-code-card__copy"
        :disabled="!active"
        :aria-label="copied === 'command' ? '绑定指令已复制' : '复制绑定指令'"
        @click="copy(commandText, 'command')"
      >
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M10 13a5 5 0 0 0 7.5.5l2-2a5 5 0 0 0-7-7l-1.2 1.2" />
          <path d="M14 11a5 5 0 0 0-7.5-.5l-2 2a5 5 0 0 0 7 7l1.2-1.2" />
        </svg>
        {{ copied === 'command' ? '已复制' : '复制绑定指令' }}
      </button>
    </div>
    <p class="bind-code-card__sr" aria-live="polite">{{ copied ? '已复制到剪贴板' : '' }}</p>

    <ol class="bind-code-card__steps">
      <li>
        <span class="bind-code-card__num">1</span>
        <span>
          打开 QQ 群
          <a :href="QQ_GROUP_URL" target="_blank" rel="noopener">868785291</a>
          <span class="bind-code-card__muted">（点击群号可直接加入）</span>
        </span>
      </li>
      <li>
        <span class="bind-code-card__num">2</span>
        <span>
          在群内 <strong>@机器人</strong> 发送整句：
          <code class="bind-code-card__command">{{ commandText }}</code>
        </span>
      </li>
    </ol>

    <p class="bind-code-card__hint">
      {{ active
        ? '验证码 10 分钟内有效，仅可使用一次；请勿转发给他人。'
        : '验证码不会通过 QQ、邮件或短信单独发送；请重新生成新的验证码。' }}
    </p>
  </section>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { QQ_GROUP_URL } from '@/utils/links'

const props = defineProps({
  code: { type: String, default: '' },
  expiresAt: { type: String, default: '' }
})
const emit = defineEmits(['expired'])

const now = ref(Date.now())
const copied = ref('')
let clockTimer = null
let copiedTimer = null
let expiredEmitted = false

const remaining = computed(() => {
  if (!props.expiresAt) return 0
  const target = new Date(props.expiresAt).getTime()
  if (!Number.isFinite(target)) return 0
  return Math.max(0, Math.floor((target - now.value) / 1000))
})
const active = computed(() => !!props.code && remaining.value > 0)
const countdown = computed(() => {
  const m = Math.floor(remaining.value / 60)
  const s = remaining.value % 60
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
})
const formatted = computed(() => {
  const c = String(props.code || '').trim()
  return c.length === 8 ? `${c.slice(0, 4)} ${c.slice(4)}` : c
})
const commandText = computed(() => (active.value ? `绑定 ${props.code}` : '绑定 XXXXXXXX'))

function emitExpiredOnce() {
  if (expiredEmitted) return
  expiredEmitted = true
  emit('expired')
}

watch(
  () => [props.code, props.expiresAt],
  () => {
    expiredEmitted = false
    now.value = Date.now()
  }
)
watch(remaining, (value) => {
  if (props.code && value <= 0) emitExpiredOnce()
})

onMounted(() => {
  now.value = Date.now()
  if (props.code && remaining.value <= 0) emitExpiredOnce()
  clockTimer = setInterval(() => { now.value = Date.now() }, 500)
})
onUnmounted(() => {
  if (clockTimer) clearInterval(clockTimer)
  if (copiedTimer) clearTimeout(copiedTimer)
})

function fallbackCopy(text) {
  try {
    const area = document.createElement('textarea')
    area.value = text
    area.setAttribute('readonly', '')
    area.style.position = 'fixed'
    area.style.left = '-9999px'
    area.style.opacity = '0'
    document.body.appendChild(area)
    area.select()
    const ok = document.execCommand('copy')
    area.remove()
    return ok
  } catch {
    return false
  }
}

async function copy(text, kind) {
  if (!active.value || !text) return
  let ok = false
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      ok = true
    }
  } catch {
    ok = false
  }
  if (!ok) ok = fallbackCopy(text)
  if (!ok) return
  copied.value = kind
  if (copiedTimer) clearTimeout(copiedTimer)
  copiedTimer = setTimeout(() => { copied.value = '' }, 1800)
}
</script>

<style scoped>
.bind-code-card {
  width: 100%;
  padding: 24px;
  border: 1px solid rgba(15, 23, 42, .08);
  border-radius: 22px;
  background: rgba(255, 255, 255, .86);
  box-shadow: 0 16px 40px rgba(15, 23, 42, .07), inset 0 1px 0 rgba(255, 255, 255, .9);
  backdrop-filter: blur(20px) saturate(140%);
  -webkit-backdrop-filter: blur(20px) saturate(140%);
  color: #1d1d1f;
}
.bind-code-card__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}
.bind-code-card__eyebrow {
  margin: 0 0 6px;
  color: #0071e3;
  font-size: 12px;
  font-weight: 650;
  letter-spacing: .06em;
  text-transform: uppercase;
}
.bind-code-card__title {
  margin: 0;
  color: #1d1d1f;
  font-size: 19px;
  font-weight: 650;
  line-height: 1.35;
}
.bind-code-card__pill {
  flex: 0 0 auto;
  padding: 4px 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}
.bind-code-card__pill.is-active {
  color: #1a7f37;
  background: rgba(52, 199, 89, .12);
  border: 1px solid rgba(52, 199, 89, .22);
}
.bind-code-card__pill.is-expired {
  color: #6b7280;
  background: rgba(107, 114, 128, .1);
  border: 1px solid rgba(107, 114, 128, .18);
}
.bind-code-card__code {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16px;
  margin: 22px 0 16px;
  padding: 18px 20px;
  border: 1px solid rgba(0, 113, 227, .14);
  border-radius: 16px;
  background: rgba(247, 250, 255, .92);
}
.bind-code-card__digits {
  color: #0b3a66;
  font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace;
  font-size: clamp(28px, 5vw, 38px);
  font-weight: 700;
  letter-spacing: .12em;
  line-height: 1.1;
  user-select: all;
}
.bind-code-card__timer {
  flex: 0 0 auto;
  color: #0071e3;
  font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace;
  font-size: 17px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}
.bind-code-card__code.is-expired {
  border-color: rgba(15, 23, 42, .08);
  background: rgba(248, 249, 251, .9);
}
.bind-code-card__code.is-expired .bind-code-card__digits,
.bind-code-card__code.is-expired .bind-code-card__timer {
  color: #a1a1a6;
  text-decoration: line-through;
}
.bind-code-card__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}
.bind-code-card__copy {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 40px;
  padding: 0 15px;
  border: 1px solid rgba(15, 23, 42, .1);
  border-radius: 11px;
  background: rgba(255, 255, 255, .72);
  color: #1d1d1f;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: background .16s ease, border-color .16s ease, transform .16s ease;
}
.bind-code-card__copy:hover:not(:disabled) {
  border-color: rgba(0, 113, 227, .32);
  background: rgba(0, 113, 227, .06);
  transform: translateY(-1px);
}
.bind-code-card__copy:disabled {
  opacity: .48;
  cursor: not-allowed;
}
.bind-code-card__sr {
  position: absolute;
  width: 1px;
  height: 1px;
  margin: -1px;
  padding: 0;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}
.bind-code-card__steps {
  display: grid;
  gap: 10px;
  margin: 20px 0 0;
  padding: 0;
  list-style: none;
}
.bind-code-card__steps li {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  color: #424245;
  font-size: 14px;
  line-height: 1.65;
}
.bind-code-card__num {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  width: 21px;
  height: 21px;
  margin-top: 1px;
  border-radius: 50%;
  background: rgba(0, 113, 227, .1);
  color: #0071e3;
  font-size: 12px;
  font-weight: 700;
}
.bind-code-card__steps a {
  color: #0071e3;
  font-weight: 650;
  text-decoration: none;
}
.bind-code-card__steps a:hover { text-decoration: underline; }
.bind-code-card__muted {
  color: #6b7280;
  font-size: 12px;
}
.bind-code-card__command {
  display: inline-block;
  margin-left: 3px;
  padding: 1px 7px;
  border-radius: 6px;
  background: rgba(0, 113, 227, .07);
  color: #0b3a66;
  font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace;
  font-size: 13px;
  font-weight: 650;
  word-break: break-all;
}
.bind-code-card__hint {
  margin: 16px 0 0;
  color: #6b7280;
  font-size: 12.5px;
  line-height: 1.6;
}
@media (max-width: 560px) {
  .bind-code-card { padding: 20px 16px; border-radius: 18px; }
  .bind-code-card__code { flex-direction: column; gap: 8px; padding: 16px; }
  .bind-code-card__digits { font-size: 30px; letter-spacing: .08em; }
}
</style>
