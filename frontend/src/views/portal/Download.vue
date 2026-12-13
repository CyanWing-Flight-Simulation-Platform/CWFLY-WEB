<template>
  <div class="download-page">
    <section class="download-hero">
      <div class="download-hero__inner">
        <span class="download-eyebrow">CW-link · Windows 客户端</span>
        <h1>下载 CW-link</h1>
        <p class="download-lead">
          连接 MSFS 与 X-Plane 的中文连飞客户端。安装后使用 CWFLY 账号登录，
          即可接入 FSD 网络、语音通信与飞行计划服务。
        </p>
        <div class="download-actions">
          <a class="btn btn-primary download-main" :href="installerUrl" download>
            下载安装包 · 8.77 MB
          </a>
          <router-link to="/register" class="btn btn-outline">先注册账号</router-link>
        </div>
        <p class="download-meta">
          当前版本 <strong>v{{ version }}</strong>
          <span>·</span>
          Windows 10 / 11 64 位
          <span>·</span>
          更新于 2026-12-13
        </p>
      </div>
    </section>

    <section class="download-content">
      <div class="download-grid">
        <article class="download-card">
          <h2>安装包信息</h2>
          <dl class="download-facts">
            <div>
              <dt>客户端</dt>
              <dd>CW-link</dd>
            </div>
            <div>
              <dt>版本</dt>
              <dd>v{{ version }}</dd>
            </div>
            <div>
              <dt>体积</dt>
              <dd>8.77 MB（9,198,276 字节）</dd>
            </div>
            <div>
              <dt>文件名</dt>
              <dd><code>CW-link-Setup-1.0.3.1.exe</code></dd>
            </div>
            <div>
              <dt>系统</dt>
              <dd>Windows 10 / Windows 11 64 位</dd>
            </div>
          </dl>
          <a class="download-text-link" :href="installerUrl" download>直接下载安装包 →</a>
        </article>

        <article class="download-card">
          <h2>校验安装包</h2>
          <p class="download-note">
            下载后建议先校验 SHA256，确认文件完整且未被篡改。
          </p>
          <div class="sha-box">
            <code>{{ sha256 }}</code>
            <button type="button" class="sha-copy" @click="copySha">
              {{ copied ? '已复制' : '复制' }}
            </button>
          </div>
          <p class="download-note">
            在 Windows 命令提示符中运行：
          </p>
          <pre class="sha-command">certutil -hashfile CW-link-Setup-1.0.3.1.exe SHA256</pre>
        </article>
      </div>

      <article class="download-card download-changelog">
        <div class="changelog-head">
          <div>
            <h2>更新日志</h2>
            <p class="download-note">当前版本 v{{ version }} 的主要变化。</p>
          </div>
          <span class="version-badge">Latest</span>
        </div>
        <ul class="changelog-list">
          <li v-for="item in changelog" :key="item">{{ item }}</li>
        </ul>
      </article>

      <p class="download-footnote">
        需要帮助？请先阅读
        <router-link to="/knowledge">知识库</router-link>
        ，或在
        <router-link to="/feedback">投诉与反馈</router-link>
        中提交问题。
      </p>
    </section>
  </div>
</template>

<script setup>
import { ref } from 'vue'

const version = '1.0.3.1'
const installerUrl = '/update/CW-link-Setup-1.0.3.1.exe'
const sha256 = '686c9b85e93a27188b31baa0918b0ac65fae48423474880a569e8fbd66cbb4cb'
const copied = ref(false)

const changelog = [
  '新增 MSFS AI 交通注入：独立 SimConnect 连接、Community 机型匹配、150 NM/30 架上限与创建限速。',
  '修复 MSFS COM1 频率读取，支持 MHz / Frequency BCD16 双定义，并支持 COM_RADIO_SET_HZ 写回。',
  '完善 X-Plane COM1/应答机同步、COM1 自动换频与语音抖动缓冲。',
  '版本系统支持四段版本号，设置页新增 MSFS 交通选项。',
]

async function copySha() {
  try {
    await navigator.clipboard.writeText(sha256)
    copied.value = true
    setTimeout(() => { copied.value = false }, 1800)
  } catch {
    copied.value = false
  }
}
</script>

<style scoped>
.download-page {
  max-width: 1100px;
  margin: 0 auto;
  padding: 0 24px 72px;
  color: var(--c-text);
}

.download-hero {
  padding: 54px 0 36px;
  border-bottom: 1px solid var(--panel-border);
}

.download-hero__inner {
  max-width: 760px;
}

.download-eyebrow {
  display: inline-flex;
  align-items: center;
  min-height: 28px;
  padding: 0 10px;
  margin-bottom: 16px;
  border: 1px solid var(--panel-border);
  border-radius: 999px;
  color: var(--c-primary);
  background: var(--c-primary-light);
  font-size: 14px;
  font-weight: 600;
}

.download-hero h1 {
  margin: 0;
  font-size: clamp(34px, 5vw, 54px);
  line-height: 1.08;
  letter-spacing: -.035em;
}

.download-lead {
  max-width: 640px;
  margin: 18px 0 0;
  color: var(--c-text-secondary);
  font-size: 17px;
  line-height: 1.8;
}

.download-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 26px;
}

.download-main {
  min-height: 48px;
  font-size: 16px;
}

.download-meta {
  margin: 18px 0 0;
  color: var(--c-text-secondary);
  font-size: 14px;
}

.download-meta span {
  margin: 0 8px;
  color: var(--c-text-muted);
}

.download-content {
  padding-top: 28px;
}

.download-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
  gap: 16px;
}

.download-grid > * {
  min-width: 0;
}

.download-card {
  min-width: 0;
  overflow: hidden;
  padding: 24px;
  border: 1px solid var(--panel-border);
  border-radius: 20px;
  background: var(--event-bg, rgba(15, 20, 28, .78));
  backdrop-filter: blur(18px) saturate(120%);
  -webkit-backdrop-filter: blur(18px) saturate(120%);
}

html[data-theme='light'] .download-card {
  background: rgba(255, 255, 255, .92);
}

.download-card h2 {
  margin: 0 0 16px;
  font-size: 20px;
  letter-spacing: -.02em;
}

.download-facts {
  display: grid;
  gap: 0;
  margin: 0;
}

.download-facts > div {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px 16px;
  min-width: 0;
  padding: 11px 0;
  border-bottom: 1px solid var(--panel-border);
}

.download-facts > div:last-child {
  border-bottom: 0;
}

.download-facts dt {
  color: var(--c-text-secondary);
  font-size: 14px;
}

.download-facts dd {
  min-width: 0;
  margin: 0;
  overflow-wrap: anywhere;
  text-align: right;
  font-size: 14px;
  font-weight: 600;
}

.download-facts code {
  overflow-wrap: anywhere;
  word-break: break-all;
}

.download-facts code,
.sha-box code {
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
}

.download-text-link {
  display: inline-block;
  margin-top: 14px;
  font-size: 14px;
  font-weight: 600;
}

.download-note {
  margin: 0;
  color: var(--c-text-secondary);
  font-size: 14px;
  line-height: 1.7;
}

.sha-box {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px;
  margin: 12px 0 16px;
  border: 1px solid var(--panel-border);
  border-radius: 12px;
  background: rgba(0, 0, 0, .2);
}

html[data-theme='light'] .sha-box {
  background: rgba(15, 23, 42, .05);
}

.sha-box code {
  flex: 1;
  min-width: 0;
  word-break: break-all;
  font-size: 12px;
  line-height: 1.6;
}

.sha-copy {
  flex-shrink: 0;
  min-height: 36px;
  padding: 0 12px;
  border: 1px solid var(--panel-border);
  border-radius: 9px;
  color: var(--c-text);
  background: transparent;
  font: inherit;
  font-size: 14px;
  cursor: pointer;
}

.sha-copy:hover {
  border-color: var(--c-primary);
  color: var(--c-primary);
}

.sha-command {
  margin: 10px 0 0;
  padding: 12px;
  overflow-x: auto;
  border-radius: 10px;
  background: rgba(0, 0, 0, .28);
  color: #fff;
  font-size: 13px;
  line-height: 1.5;
}

.download-changelog {
  margin-top: 16px;
}

.changelog-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.version-badge {
  flex-shrink: 0;
  padding: 4px 9px;
  border-radius: 999px;
  color: var(--c-primary);
  background: var(--c-primary-light);
  font-size: 12px;
  font-weight: 700;
}

.changelog-list {
  display: grid;
  gap: 10px;
  margin: 18px 0 0;
  padding: 0;
  list-style: none;
}

.changelog-list li {
  position: relative;
  padding-left: 18px;
  color: var(--c-text-secondary);
  font-size: 15px;
  line-height: 1.75;
}

.changelog-list li::before {
  content: "";
  position: absolute;
  top: .62em;
  left: 0;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--c-primary);
}

.download-footnote {
  margin: 22px 0 0;
  color: var(--c-text-secondary);
  font-size: 14px;
  line-height: 1.7;
}

@media (max-width: 760px) {
  .download-page {
    padding: 0 16px 56px;
  }

  .download-hero {
    padding: 32px 0 28px;
  }

  .download-lead {
    font-size: 16px;
  }

  .download-actions .btn {
    width: 100%;
  }

  .download-grid {
    grid-template-columns: 1fr;
  }

  .download-card {
    padding: 20px;
  }

  .download-facts > div {
    align-items: flex-start;
  }

  .download-facts dd {
    max-width: 62%;
  }
}
</style>
