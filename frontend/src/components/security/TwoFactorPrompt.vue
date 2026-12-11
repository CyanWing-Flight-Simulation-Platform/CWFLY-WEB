<template>
  <Teleport to="body">
    <Transition name="tfa-fade">
      <div v-if="open" class="tfa-overlay" @click.self="requestClose">
        <section class="tfa-dialog" role="dialog" aria-modal="true" aria-labelledby="tfa-title">
          <div class="tfa-dialog__head">
            <span class="tfa-dialog__icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                <rect x="4" y="10" width="16" height="11" rx="3" />
                <path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3" />
              </svg>
            </span>
            <div>
              <h2 id="tfa-title">{{ title }}</h2>
              <p>{{ description }}</p>
            </div>
          </div>

          <form class="tfa-form" @submit.prevent="submit">
            <label class="tfa-label" for="tfa-code">6 位动态验证码</label>
            <input
              id="tfa-code"
              ref="inputEl"
              v-model="code"
              class="tfa-input"
              inputmode="numeric"
              autocomplete="one-time-code"
              maxlength="6"
              placeholder="000000"
              aria-describedby="tfa-hint"
              @input="code = code.replace(/\D/g, '').slice(0, 6)"
            />
            <p id="tfa-hint" class="tfa-hint">打开身份验证器 App，输入当前 6 位动态码</p>
            <p v-if="error" class="tfa-error" role="alert">{{ error }}</p>
            <div class="tfa-actions">
              <button type="button" class="btn btn-outline" :disabled="loading" @click="requestClose">取消</button>
              <button type="submit" class="btn btn-primary" :disabled="loading || code.length !== 6">
                {{ loading ? '验证中…' : '确认验证' }}
              </button>
            </div>
          </form>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { ref, watch, nextTick } from 'vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  title: { type: String, default: '二级验证' },
  description: { type: String, default: '该操作需要验证身份，请输入身份验证器中的动态验证码。' },
  loading: { type: Boolean, default: false },
  error: { type: String, default: '' },
})

const emit = defineEmits(['update:open', 'submit', 'close'])
const code = ref('')
const inputEl = ref(null)

watch(
  () => props.open,
  async (visible) => {
    if (!visible) {
      code.value = ''
      return
    }
    await nextTick()
    inputEl.value?.focus()
  },
)

function requestClose() {
  if (props.loading) return
  emit('update:open', false)
  emit('close')
}

function submit() {
  const value = code.value.trim()
  if (value.length !== 6 || props.loading) return
  emit('submit', value)
}
</script>

<style scoped>
.tfa-overlay {
  position: fixed;
  inset: 0;
  z-index: 3000;
  display: grid;
  place-items: center;
  padding: 20px;
  background: rgba(8, 12, 22, .36);
  backdrop-filter: blur(14px) saturate(120%);
  -webkit-backdrop-filter: blur(14px) saturate(120%);
}
.tfa-dialog {
  width: min(420px, 100%);
  padding: 24px;
  border: 1px solid rgba(255, 255, 255, .55);
  border-radius: 24px;
  background: rgba(255, 255, 255, .82);
  box-shadow: 0 24px 80px rgba(15, 23, 42, .24), inset 0 1px 0 rgba(255, 255, 255, .75);
}
.tfa-dialog__head { display: flex; gap: 13px; align-items: flex-start; }
.tfa-dialog__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  width: 40px;
  height: 40px;
  border-radius: 13px;
  color: #fff;
  background: linear-gradient(145deg, #0a84ff, #5e5ce6);
  box-shadow: 0 8px 20px rgba(10, 132, 255, .28);
}
.tfa-dialog h2 { margin: 2px 0 5px; color: #0f172a; font-size: 17px; line-height: 1.3; }
.tfa-dialog__head p { margin: 0; color: #64748b; font-size: 13px; line-height: 1.6; }
.tfa-form { margin-top: 20px; }
.tfa-label { display: block; margin-bottom: 8px; color: #334155; font-size: 13px; font-weight: 600; }
.tfa-input {
  width: 100%;
  height: 54px;
  padding: 0 14px;
  border: 1px solid rgba(15, 23, 42, .12);
  border-radius: 14px;
  outline: none;
  color: #0f172a;
  background: rgba(255, 255, 255, .72);
  font-size: 26px;
  font-weight: 650;
  letter-spacing: .35em;
  text-align: center;
  font-variant-numeric: tabular-nums;
  transition: border-color .16s, box-shadow .16s;
}
.tfa-input:focus { border-color: #0a84ff; box-shadow: 0 0 0 4px rgba(10, 132, 255, .13); }
.tfa-hint { margin: 8px 0 0; color: #94a3b8; font-size: 12px; }
.tfa-error { margin: 10px 0 0; color: #b42318; font-size: 13px; }
.tfa-actions { display: flex; justify-content: flex-end; gap: 10px; margin-top: 20px; }
@media (max-width: 480px) {
  .tfa-dialog { padding: 20px; border-radius: 20px; }
  .tfa-input { height: 50px; font-size: 23px; }
}
@media (prefers-reduced-motion: no-preference) {
  .tfa-fade-enter-active, .tfa-fade-leave-active { transition: opacity .18s ease; }
  .tfa-fade-enter-from, .tfa-fade-leave-to { opacity: 0; }
}
:global(html[data-theme='dark']) .tfa-dialog {
  border-color: rgba(255, 255, 255, .13);
  background: rgba(24, 28, 38, .9);
}
:global(html[data-theme='dark']) .tfa-dialog h2 { color: #f5f7fb; }
:global(html[data-theme='dark']) .tfa-dialog__head p { color: #a7b0c0; }
:global(html[data-theme='dark']) .tfa-label { color: #d7deea; }
:global(html[data-theme='dark']) .tfa-input {
  border-color: rgba(255, 255, 255, .12);
  color: #fff;
  background: rgba(255, 255, 255, .07);
}
</style>
