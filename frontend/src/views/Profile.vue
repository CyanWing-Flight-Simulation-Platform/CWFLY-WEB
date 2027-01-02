<template>
  <div class="profile fade-in">
    <div class="page-header">
      <h1>个人中心</h1>
      <p>管理您的账号信息</p>
    </div>

    <!-- 头像：本地选择后上传到站内 uploads/avatars，刷新后仍使用服务端地址 -->
    <div class="card p-lg mb-lg">
      <h3 class="mb-md">头像</h3>
      <div class="flex items-center gap-md profile-avatar-row">
        <UserAvatar
          v-if="avatarUrl"
          class="profile-avatar"
          :src="avatarUrl"
          :name="user.username"
          :size="80"
        />
        <span v-else class="profile-avatar-placeholder" role="img" aria-label="默认头像">
          <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <circle cx="12" cy="8" r="4" />
            <path d="M12 14c-4 0-6 2-6 4v2h12v-2c0-2-2-4-6-4z" />
          </svg>
        </span>
        <div class="profile-avatar-copy">
          <p class="text-sm text-muted">支持 JPG / PNG，单张不超过 2MB；上传后显示为账号头像。</p>
          <input
            ref="avatarFileInput"
            type="file"
            class="avatar-file-input"
            accept=".jpg,.jpeg,.png,image/jpeg,image/png"
            @change="onAvatarFile"
          />
          <button
            type="button"
            class="avatar-upload-btn"
            :disabled="avatarUploading"
            @click="avatarFileInput?.click()"
          >
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M12 16V4M7 9l5-5 5 5" />
              <path d="M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3" />
            </svg>
            {{ avatarUploading ? '上传中…' : '上传 / 更换头像' }}
          </button>
          <p v-if="avatarMsg" class="text-xs mt-sm" :style="{ color: avatarMsgType === 'ok' ? 'var(--c-success)' : 'var(--c-danger)' }">{{ avatarMsg }}</p>
        </div>
      </div>
    </div>

    <!-- 安全设置：TOTP 二级验证 -->
    <div class="card p-lg mb-lg profile-card security-card">
      <div class="security-card__head">
        <div>
          <h3 class="mb-sm">安全设置</h3>
          <p class="text-sm text-muted">修改密码、绑定邮箱等敏感操作可要求二次验证。</p>
        </div>
        <span class="security-badge" :class="{ 'security-badge--on': twoFactorEnabled }">
          {{ twoFactorEnabled ? '已开启' : '未开启' }}
        </span>
      </div>
      <div class="security-row">
        <div class="security-row__icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <rect x="4" y="10" width="16" height="11" rx="3" />
            <path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3" />
          </svg>
        </div>
        <div class="security-row__copy">
          <strong>二级验证（2FA）</strong>
          <p>使用 Microsoft / Google Authenticator 等身份验证器生成的 6 位动态码。</p>
        </div>
        <button type="button" class="btn btn-outline btn-sm" @click="openTwoFactorSettings">
          {{ twoFactorEnabled ? '关闭 2FA' : '开启 2FA' }}
        </button>
      </div>
    </div>

    <!-- 基本信息 -->
    <div class="card p-lg mb-lg profile-card" :aria-busy="loading">
      <h3 class="mb-md">基本信息</h3>
      <div class="profile-hours">
        <div class="profile-hours__item">
          <span class="profile-hours__label">连飞总时长</span>
          <strong class="profile-hours__value">{{ totalFlightHours }}<small>h</small></strong>
        </div>
        <div class="profile-hours__item">
          <span class="profile-hours__label">管制总时长</span>
          <strong class="profile-hours__value">{{ totalControllerHours }}<small>h</small></strong>
        </div>
      </div>
      <div v-if="loading" aria-busy="true" aria-label="正在加载个人信息">
        <Skeleton :lines="4" :height="16" />
      </div>
      <div v-else class="profile-info-grid">
        <div class="profile-cell"><span class="profile-label">CID</span><span class="profile-value profile-value--strong">{{ user.cid }}</span></div>
        <div class="profile-cell"><span class="profile-label">用户名</span><span class="profile-value">{{ user.username }}</span></div>
        <div class="profile-cell"><span class="profile-label">注册时间</span><span class="profile-value">{{ formatDate(profileData?.createdAt || user.profile?.createdAt) }}</span></div>
        <div class="profile-cell"><span class="profile-label">权限等级</span><span class="profile-value"><UserTag :rating="profileData?.rating ?? 0" /></span></div>
        <div class="profile-cell"><span class="profile-label">FSD 权限</span><span class="profile-value fsd-level-badge">{{ fsdLevelName(profileData?.fsdLevel ?? 1) }}</span></div>
        <div class="profile-cell"><span class="profile-label">邮箱</span><span class="profile-value">{{ profileData?.email || '未绑定' }}</span></div>
      </div>
    </div>

    <!-- 标准 WebAuthn / Passkey -->
    <div class="card p-lg mb-lg profile-card">
      <h3 class="mb-md">Passkey / 生物识别登录</h3>
      <p class="text-sm text-muted mb-md">
        使用设备自带的指纹、面容或系统 PIN 登录，无需输入密码。生物特征仅在您的设备本地完成验证，平台不会收集、上传或保存任何生物特征数据。
      </p>
      <div v-for="item in passkeys" :key="item.id" class="passkey-row">
        <div>
          <strong>{{ item.name || 'Passkey' }}</strong>
          <span>绑定于 {{ formatDate(item.createdAt) }}<template v-if="item.lastUsedAt"> · 最近使用 {{ formatDate(item.lastUsedAt) }}</template></span>
        </div>
        <button type="button" class="btn btn-outline btn-sm" :disabled="passkeyLoading" @click="removePasskey(item)">移除</button>
      </div>
      <p v-if="!passkeys.length" class="text-sm text-muted">还没有绑定 Passkey。</p>

      <div v-if="passkeySupported" class="passkey-form">
        <input v-model="passkeyPassword" class="input" type="password" autocomplete="current-password" placeholder="当前密码（用于确认身份）" />
        <button type="button" class="btn btn-primary btn-sm" :disabled="passkeyLoading" @click="registerPasskey">
          {{ passkeyLoading ? '正在唤起设备验证…' : '绑定 Passkey' }}
        </button>
      </div>
      <p v-else class="text-sm text-muted">
        当前浏览器不支持 Passkey，请改用 Chrome / Edge 后再绑定。
      </p>
      <p v-if="passkeyMsg" class="text-sm mt-sm" :style="{ color: passkeyMsgType === 'ok' ? 'var(--c-success)' : 'var(--c-danger)' }">{{ passkeyMsg }}</p>
    </div>
    <!-- 邮箱绑定 -->
    <div class="card p-lg mb-lg profile-card">
      <h3 class="mb-md">邮箱绑定</h3>
      <div class="profile-bind">
        <div class="bind-field">
          <label class="profile-label">邮箱</label>
          <div class="bind-row">
            <input v-model="bind.email" class="input bind-input" placeholder="绑定邮箱" />
            <button class="btn btn-primary btn-sm bind-btn" @click="sendVerifyCode" :disabled="codeSending">{{ codeSending ? '发送中' : '发送验证码' }}</button>
          </div>
          <div v-if="showVerifyInput" class="bind-row mt-sm">
            <input v-model="bind.verifyCode" class="input bind-input" placeholder="输入验证码" />
            <button class="btn btn-primary btn-sm bind-btn" @click="verifyEmail" :disabled="verifyLoading">{{ verifyLoading ? '验证中' : '验证' }}</button>
          </div>
        </div>
        <p v-if="bindMsg" class="text-sm mt-sm bind-message" :style="{ color: bindMsgType === 'ok' ? 'var(--c-success)' : 'var(--c-danger)' }">{{ bindMsg }}</p>
      </div>
    </div>

    <!-- QQ 绑定 -->
    <div class="card p-lg mb-lg profile-card qq-bind-card">
      <div class="qq-bind-head">
        <div>
          <h3>QQ 绑定</h3>
          <p class="text-sm text-muted">绑定后可在 QQ 群内通过机器人验证账号，用于身份确认与后续通知。</p>
        </div>
        <span class="qq-bind-state" :class="qqBound ? 'is-bound' : 'is-unbound'">{{ qqBound ? '已绑定' : '未绑定' }}</span>
      </div>

      <div v-if="qqBound" class="qq-bind-bound">
        <div class="qq-bind-row"><span>QQ</span><strong>{{ user.bindStatus?.qqMasked || user.profile?.qqMasked || '已绑定' }}</strong></div>
        <div class="qq-bind-row"><span>绑定时间</span><strong>{{ formatBindTime(user.bindStatus?.boundAt) }}</strong></div>
        <div class="qq-bind-row"><span>来源群</span><strong>{{ user.bindStatus?.boundGroupId || '—' }}</strong></div>
        <p class="text-sm text-muted qq-bind-note">如需更换或解绑 QQ，请联系管理员处理。</p>
      </div>

      <template v-else>
        <p v-if="user.profile?.qq" class="text-sm text-muted qq-bind-legacy">
          历史填写：{{ user.profile.qq }}（未验证，完成绑定后将替换为已验证 QQ）
        </p>
        <BindCodeCard
          v-if="user.bindCode && user.bindCodeExpiresAt"
          :code="user.bindCode"
          :expires-at="user.bindCodeExpiresAt"
        />
        <div v-else class="qq-bind-empty">
          <p class="text-sm text-muted">尚未绑定 QQ。获取一次性验证码后，请在 QQ 群内 <strong>@机器人</strong> 发送“绑定 验证码”。</p>
          <button
            type="button"
            class="btn btn-primary bind-btn qq-bind-cta"
            :disabled="!!user.bindLoading"
            @click="requestBindCode"
          >
            {{ user.bindLoading ? '生成中…' : '获取验证码' }}
          </button>
        </div>
        <p v-if="user.bindError" class="text-sm mt-sm bind-message qq-bind-error">{{ user.bindError }}</p>
        <p v-if="qqBindNotice" class="text-sm mt-sm qq-bind-notice">{{ qqBindNotice }}</p>
        <div v-if="user.bindCode" class="qq-bind-actions">
          <button type="button" class="btn btn-primary btn-sm bind-btn" :disabled="!!user.bindLoading" @click="requestBindCode">{{ user.bindLoading ? '生成中…' : '重新生成验证码' }}</button>
          <button type="button" class="btn btn-sm" :disabled="!!user.bindLoading" @click="refreshBindStatus">我已绑定，刷新状态</button>
        </div>
      </template>
    </div>

    <!-- 已授权应用 -->
    <div class="card p-lg mb-lg profile-card">
      <h3 class="mb-md">已授权应用</h3>
      <p class="text-sm text-muted mb-md">
        以下第三方应用已获准读取您的 CWFLY 账号信息。取消授权后，该应用将无法再通过第三方快捷登录您的账号。
      </p>
      <p v-if="oauthAppsLoading" class="oauth-apps__empty">正在加载…</p>
      <p v-else-if="!oauthApps.length" class="oauth-apps__empty">暂无已授权应用</p>
      <ul v-else class="oauth-apps">
        <li v-for="app in oauthApps" :key="app.id" class="oauth-app">
          <span class="oauth-app__icon" aria-hidden="true">
            <img
              v-if="app.icon && !brokenIcons[app.id]"
              :src="app.icon"
              alt=""
              loading="lazy"
              referrerpolicy="no-referrer"
              @error="markIconBroken(app.id)"
            />
            <span v-else class="oauth-app__icon-fallback">{{ (app.name || '?').slice(0, 1).toUpperCase() }}</span>
          </span>
          <div class="oauth-app__body">
            <strong class="oauth-app__name">{{ app.name }}</strong>
            <span class="oauth-app__meta">
              授权时间 {{ formatDate(app.authorizedAt) }}
              <template v-if="app.scopeLabels && app.scopeLabels.length"> · {{ app.scopeLabels.join('、') }}</template>
            </span>
          </div>
          <button
            type="button"
            class="oauth-app__revoke"
            :disabled="revokingAppId === app.id"
            @click="revokeOauthApp(app)"
          >{{ revokingAppId === app.id ? '取消中…' : '取消授权' }}</button>
        </li>
      </ul>
    </div>

    <!-- 外观 / 背景 -->
    <div class="card p-lg mb-lg bg-settings">
      <div class="bg-settings__head">
        <div>
          <h3 class="mb-sm">外观 / 背景</h3>
          <p class="text-sm text-muted">选择背景显示方式，设置保存在当前浏览器；所有背景都会叠加可读性遮罩。</p>
        </div>
        <button type="button" class="btn btn-outline btn-sm bg-settings__reset" @click="resetBgSettings" :disabled="bgUploading">恢复默认</button>
      </div>

      <div class="bg-mode-switch" role="group" aria-label="背景模式">
        <button
          v-for="mode in backgroundModes"
          :key="mode.id"
          type="button"
          class="bg-mode-btn"
          :class="{ active: bgSettings.mode === mode.id }"
          :aria-pressed="bgSettings.mode === mode.id"
          @click="setBgMode(mode.id)"
        >{{ mode.label }}</button>
      </div>
      <p class="bg-mode-hint">{{ activeModeInfo.hint }}</p>

      <!-- 固定 / 轮播：预设缩略图网格 -->
      <div v-if="bgSettings.mode !== 'time'" class="bg-preset-section">
        <p class="bg-preset-caption">
          <template v-if="bgSettings.mode === 'fixed'">固定背景 · 点击选择一张</template>
          <template v-else>轮播背景 · 点击选择参与轮播的图片（至少 2 张，每 {{ carouselSeconds }} 秒切换）</template>
        </p>
        <div class="bg-presets" role="group" :aria-label="bgSettings.mode === 'fixed' ? '选择固定背景' : '选择轮播背景'">
          <button
            v-if="bgSettings.mode === 'fixed' && localBg"
            type="button"
            class="bg-preset bg-preset--custom"
            :class="{ active: bgSettings.fixedId === 'custom' }"
            :aria-pressed="bgSettings.fixedId === 'custom'"
            aria-label="我的图片"
            @click="selectCustomBg"
          >
            <span class="bg-preset__thumb"><img :src="localBg" alt="我的图片" /></span>
            <span class="bg-preset__label">我的图片</span>
            <span v-if="bgSettings.fixedId === 'custom'" class="bg-preset__check" aria-hidden="true">✓</span>
          </button>
          <button
            v-for="preset in backgroundPresets"
            :key="preset.id"
            type="button"
            class="bg-preset"
            :class="{ active: isPresetSelected(preset.id) }"
            :aria-pressed="isPresetSelected(preset.id)"
            :aria-label="preset.name"
            @click="selectPreset(preset.id)"
          >
            <span class="bg-preset__thumb"><img :src="preset.src" :alt="preset.name" loading="lazy" decoding="async" /></span>
            <span class="bg-preset__label">{{ preset.name }}</span>
            <span v-if="isPresetSelected(preset.id)" class="bg-preset__check" aria-hidden="true">✓</span>
          </button>
        </div>
        <p v-if="bgSettings.mode === 'carousel' && bgReducedMotion" class="bg-preset-note">系统已开启“减少动态效果”，轮播将停用，只显示所选第一张。</p>
        <div v-if="bgSettings.mode === 'fixed'" class="bg-custom-row">
          <input type="file" accept="image/*" ref="bgFileInput" style="display:none;" @change="uploadBgImage" />
          <button type="button" class="btn btn-outline btn-sm" @click="chooseBgFile" :disabled="bgUploading">{{ bgUploading ? '处理中…' : '上传自定义图片' }}</button>
          <button v-if="localBg" type="button" class="btn btn-outline btn-sm" @click="removeCustomBg" :disabled="bgUploading">移除自定义图片</button>
          <span class="text-xs text-muted">仅保存在当前浏览器；最长边 1920px。</span>
        </div>
      </div>

      <!-- 随时间变化：北京时间时段预览 -->
      <div v-else class="bg-time-section">
        <p class="bg-preset-caption">按北京时间（UTC+8）自动切换 · 当前时段：<strong>{{ currentTimePeriodInfo.label }}（{{ currentTimePeriodInfo.range }}）</strong></p>
        <div class="bg-presets bg-presets--time" role="list" aria-label="北京时间背景时段">
          <div
            v-for="period in timeBgPeriods"
            :key="period.id"
            class="bg-preset bg-preset--time"
            :class="{ active: currentTimePeriod === period.id }"
            role="listitem"
          >
            <span class="bg-preset__thumb"><img :src="period.sample" :alt="period.label" loading="lazy" decoding="async" /></span>
            <span class="bg-preset__label">{{ period.label }}</span>
            <span class="bg-preset__time">{{ period.range }}</span>
            <span v-if="currentTimePeriod === period.id" class="bg-preset__check" aria-hidden="true">✓</span>
          </div>
        </div>
        <p class="text-xs text-muted bg-preset-note">时段与图片表位于前端配置；切换按北京时间自动进行。</p>
      </div>

      <p v-if="bgMsg" class="text-sm mt-sm" :style="{ color: bgMsgType === 'ok' ? 'var(--c-success)' : 'var(--c-danger)' }">{{ bgMsg }}</p>
    </div>

    <!-- 界面布局 -->
    <div class="card p-lg mb-lg">
      <h3 class="mb-md">界面布局</h3>
      <p class="text-sm text-muted mb-md">
        选择导航菜单位置，偏好会保存在本机；窗口宽度小于 860px 时自动回退为侧边栏抽屉。
      </p>
      <div class="layout-options">
        <button
          type="button"
          class="layout-option"
          data-layout="sidebar"
          :class="{ active: navLayout === 'sidebar' }"
          @click="setNavLayout('sidebar')"
        >
          <span class="layout-option__preview layout-option__preview--sidebar" aria-hidden="true"><i></i><i></i></span>
          <span class="layout-option__label">侧边栏布局</span>
          <span class="layout-option__hint">菜单固定在左侧，适合宽屏浏览</span>
        </button>
        <button
          type="button"
          class="layout-option"
          data-layout="topbar"
          :class="{ active: navLayout === 'topbar' }"
          @click="setNavLayout('topbar')"
        >
          <span class="layout-option__preview layout-option__preview--topbar" aria-hidden="true"><i></i><i></i></span>
          <span class="layout-option__label">顶部栏布局</span>
          <span class="layout-option__hint">菜单横向排列，内容区域更宽</span>
        </button>
      </div>
      <p v-if="narrowScreen" class="text-xs mt-sm text-muted">当前窗口较窄，已自动使用侧边栏抽屉模式。</p>
    </div>

    <!-- 修改密码 -->
    <div class="card p-lg">
      <h3 class="mb-md">修改密码</h3>
      <div style="max-width:360px;">
        <div class="mb-md"><input v-model="pwd.old" class="input" type="password" placeholder="当前密码" /></div>
        <div class="mb-md"><input v-model="pwd.newP" class="input" type="password" placeholder="新密码" /></div>
        <div class="mb-md"><input v-model="pwd.confirm" class="input" type="password" placeholder="确认新密码" /></div>
        <button class="btn btn-primary" @click="changePwd" :disabled="pwdLoading">{{ pwdLoading ? '修改中...' : '修改密码' }}</button>
        <p v-if="pwdMsg" class="text-sm mt-sm" :style="{ color: pwdMsgType === 'ok' ? 'var(--c-success)' : 'var(--c-danger)' }">{{ pwdMsg }}</p>
      </div>
    </div>

    <AppModal v-model:open="twoFactorSetupOpen" title="开启二级验证" width="460px">
      <div v-if="twoFactorSetupLoading" class="twofa-setup-loading" aria-busy="true">
        <Skeleton :lines="3" :height="16" />
      </div>
      <div v-else class="twofa-setup">
        <p class="text-sm text-muted">使用身份验证器 App（Microsoft / Google Authenticator 等）扫描二维码，然后输入生成的 6 位动态码。</p>
        <div class="twofa-qr-box">
          <img v-if="twoFactorQr" :src="twoFactorQr" alt="二级验证二维码" width="188" height="188" />
          <Skeleton v-else :lines="4" :height="24" />
        </div>
        <p v-if="twoFactorManualKey" class="twofa-manual">
          无法扫码？手动密钥：<code>{{ twoFactorManualKey }}</code>
        </p>
        <label class="text-sm font-bold mb-sm" for="twofa-setup-code" style="display:block;">动态验证码</label>
        <input
          id="twofa-setup-code"
          v-model="twoFactorSetupCode"
          class="input twofa-code-input"
          inputmode="numeric"
          maxlength="6"
          autocomplete="one-time-code"
          placeholder="输入 6 位动态码"
          @input="twoFactorSetupCode = twoFactorSetupCode.replace(/\D/g, '').slice(0, 6)"
        />
        <p v-if="twoFactorSetupErr" class="text-sm mt-sm" style="color:var(--c-danger);">{{ twoFactorSetupErr }}</p>
        <div class="flex gap-sm mt-md">
          <button type="button" class="btn btn-outline" @click="closeTwoFactorSetup">取消</button>
          <button type="button" class="btn btn-primary" :disabled="twoFactorSetupConfirming || twoFactorSetupCode.length !== 6" @click="confirmTwoFactorSetup">
            {{ twoFactorSetupConfirming ? '确认中…' : '确认开启' }}
          </button>
        </div>
      </div>
    </AppModal>

    <TwoFactorPrompt
      v-model:open="twoFactorPromptOpen"
      :title="twoFactorPromptPurpose === 'disable' ? '关闭二级验证' : '二级验证'"
      :description="twoFactorPromptPurpose === 'disable' ? '关闭后，登录与敏感操作将不再要求动态验证码。请输入当前动态码确认。' : '该操作属于敏感操作，请输入身份验证器中的 6 位动态验证码。'"
      :loading="twoFactorPromptLoading"
      :error="twoFactorPromptError"
      @submit="submitTwoFactorPrompt"
      @close="resetTwoFactorPrompt"
    />
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, onUnmounted, computed } from 'vue'
import { useUserStore } from '@/store/user'
import { navLayout, narrowScreen, setNavLayout } from '@/utils/navLayout'
import api, { authApi, profileApi, twoFactorApi, userOauthApi } from '@/api'
import { createPasskey, isPlatformPasskeyAvailable, isPasskeyUnsupportedBrowser } from '@/utils/passkey'
import { confirmDialog } from '@/utils/confirm'
import { showToast } from '@/utils/banner'
import {
  BACKGROUND_MODES,
  BACKGROUND_PRESETS,
  TIME_BG_PERIODS,
  BG_SETTINGS_KEY,
  BG_CUSTOM_KEY,
  BG_SETTINGS_EVENT,
  CAROUSEL_INTERVAL_MS,
  DEFAULT_BACKGROUND_SETTINGS,
  defaultBackgroundSettings,
  loadBackgroundSettings,
  saveBackgroundSettings,
  getTimePeriodId,
} from '@/utils/background'
import AppModal from '@/components/base/AppModal.vue'
import TwoFactorPrompt from '@/components/security/TwoFactorPrompt.vue'
import Skeleton from '@/components/base/Skeleton.vue'
import UserAvatar from '@/components/base/UserAvatar.vue'
import UserTag from '@/components/base/UserTag.vue'
import BindCodeCard from '@/components/qq/BindCodeCard.vue'

const user = useUserStore()
const loading = ref(false)
const profileData = ref(null)

const avatarUrl = computed(() => profileData.value?.avatar || '')
const totalFlightHours = computed(() => formatHours(profileData.value?.totalFlightHours))
const totalControllerHours = computed(() => formatHours(profileData.value?.totalControllerHours))
const avatarFileInput = ref(null)
const avatarUploading = ref(false)
const avatarMsg = ref('')
const avatarMsgType = ref('ok')

const twoFactorEnabled = computed(() => !!profileData.value?.twoFactorEnabled)
const twoFactorSetupOpen = ref(false)
const twoFactorSetupLoading = ref(false)
const twoFactorSetupConfirming = ref(false)
const twoFactorQr = ref('')
const twoFactorManualKey = ref('')
const twoFactorSetupCode = ref('')
const twoFactorSetupErr = ref('')
const twoFactorPromptOpen = ref(false)
const twoFactorPromptLoading = ref(false)
const twoFactorPromptError = ref('')
const twoFactorPromptPurpose = ref('password')

const bind = reactive({ email: '', verifyCode: '' })
const bindMsg = ref('')
const bindMsgType = ref('ok')
const showVerifyInput = ref(false)
const codeSending = ref(false)
const verifyLoading = ref(false)

const pwd = ref({ old: '', newP: '', confirm: '' })
const pwdLoading = ref(false)
const pwdMsg = ref('')
const pwdMsgType = ref('ok')

// 外观 / 背景：设置存 localStorage（cw_bg_settings_v1）；自定义图片沿用 cw_bg_image
const BG_MAX_EDGE = 1920          // 压缩后最长边
const BG_MAX_CHARS = 2_600_000    // base64 字符上限，避免撑爆 localStorage 5MB 配额
const bgFileInput = ref(null)
const bgUploading = ref(false)
const bgMsg = ref('')
const bgMsgType = ref('ok')
const localBg = ref(readLocalBg())
const bgSettings = ref(loadBackgroundSettings())
const backgroundModes = BACKGROUND_MODES
const backgroundPresets = BACKGROUND_PRESETS
const timeBgPeriods = TIME_BG_PERIODS
const carouselSeconds = Math.round(CAROUSEL_INTERVAL_MS / 1000)
const bgReducedMotion = ref(false)
const activeModeInfo = computed(() => BACKGROUND_MODES.find((m) => m.id === bgSettings.value.mode) || BACKGROUND_MODES[0])
const currentTimePeriod = computed(() => getTimePeriodId())
const currentTimePeriodInfo = computed(
  () => TIME_BG_PERIODS.find((p) => p.id === currentTimePeriod.value) || TIME_BG_PERIODS[0]
)

// 标准 WebAuthn / Passkey
const passkeys = ref([])
const passkeyPassword = ref('')
const passkeySupported = ref(!isPasskeyUnsupportedBrowser())
const passkeyLoading = ref(false)
const passkeyMsg = ref('')
const passkeyMsgType = ref('ok')

// 已授权应用（第三方 OAuth2 授权）
const oauthApps = ref([])
const oauthAppsLoading = ref(false)
const revokingAppId = ref('')
const brokenIcons = reactive({})

function markIconBroken(appId) {
  brokenIcons[appId] = true
}

// FSD 等级映射与用户管理页一致（以用户管理页为准）：
// 0=飞行员 1=观察员 2=地面/放行S1 3=塔台S2 4=终端S3 5=区域C1 6=区域C2 7=区域C3
// 8=塔台教员I1 9=进近教员I2 10=区域教员I3 11=SUP 12=ADM
const FSD_LEVEL_NAMES = {
  0: '飞行员', 1: '观察员', 2: '地面/放行 S1', 3: '塔台 S2',
  4: '终端 S3', 5: '区域 C1', 6: '区域 C2', 7: '区域 C3',
  8: '塔台教员 I1', 9: '进近教员 I2', 10: '区域教员 I3',
  11: 'SUP', 12: 'ADM'
}
function fsdLevelName(level) { return FSD_LEVEL_NAMES[level] || `未知(${level})` }

// 权限等级标签统一由 UserTag 渲染（语义色映射在组件内维护，避免页面重复实现）

// 日期格式化：只显示 YYYY-MM-DD（本地时区）
function formatDate(v) {
  if (!v) return '未知'
  const d = new Date(v)
  if (isNaN(d.getTime())) return String(v)
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

/** 时长统一由后端返回小时数，保留两位小数展示。 */
function formatHours(value) {
  const hours = Number(value)
  return Number.isFinite(hours) ? hours.toFixed(2) : '0.00'
}

onMounted(async () => {
  loading.value = true
  try {
    const res = await profileApi.get()
    profileData.value = res.data
    bind.email = res.data.email || ''
  } catch { /* ignore */ } finally {
    loading.value = false
  }
  // 外观 / 背景设置只在本机：初始化本地状态，并通过事件通知 App.vue 即时应用
  bgSettings.value = loadBackgroundSettings()
  localBg.value = readLocalBg()
  if (typeof window.matchMedia === 'function') {
    bgMotionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
    bgReducedMotion.value = !!bgMotionQuery.matches
    if (bgMotionQuery.addEventListener) bgMotionQuery.addEventListener('change', onBgMotionChange)
    else if (bgMotionQuery.addListener) bgMotionQuery.addListener(onBgMotionChange)
  }
  loadPasskeys()
  loadOauthApps()
  await user.refreshBindStatus?.()
})

onUnmounted(() => {
  if (bgMotionQuery) {
    if (bgMotionQuery.removeEventListener) bgMotionQuery.removeEventListener('change', onBgMotionChange)
    else if (bgMotionQuery.removeListener) bgMotionQuery.removeListener(onBgMotionChange)
  }
})

// ==================== 头像上传 ====================
async function onAvatarFile(e) {
  const file = e.target.files?.[0]
  if (e.target) e.target.value = ''
  if (!file) return
  avatarMsg.value = ''
  const isJpg = file.type === 'image/jpeg' || /\.jpe?g$/i.test(file.name)
  const isPng = file.type === 'image/png' || /\.png$/i.test(file.name)
  if (!isJpg && !isPng) {
    avatarMsg.value = '仅支持 JPG / PNG 图片'
    avatarMsgType.value = 'err'
    return
  }
  if (file.size > 2 * 1024 * 1024) {
    avatarMsg.value = '头像不能超过 2MB'
    avatarMsgType.value = 'err'
    return
  }
  avatarUploading.value = true
  try {
    const formData = new FormData()
    formData.append('avatar', file)
    const res = await profileApi.uploadAvatar(formData)
    profileData.value = { ...profileData.value, avatar: res.data.avatar }
    user.setProfile({ ...user.profile, avatar: res.data.avatar })
    avatarMsg.value = '头像已更新'
    avatarMsgType.value = 'ok'
  } catch (err) {
    avatarMsg.value = err?.response?.data?.message || err?.message || '上传失败'
    avatarMsgType.value = 'err'
  } finally {
    avatarUploading.value = false
  }
}

// ==================== 二级验证 ====================
function openTwoFactorSettings() {
  twoFactorSetupErr.value = ''
  if (twoFactorEnabled.value) {
    twoFactorPromptPurpose.value = 'disable'
    twoFactorPromptError.value = ''
    twoFactorPromptOpen.value = true
    return
  }
  twoFactorSetupOpen.value = true
  loadTwoFactorSetup()
}

async function loadTwoFactorSetup() {
  twoFactorSetupLoading.value = true
  twoFactorQr.value = ''
  twoFactorManualKey.value = ''
  twoFactorSetupCode.value = ''
  try {
    const res = await twoFactorApi.setup()
    twoFactorQr.value = res.data?.qrCodeUrl || ''
    twoFactorManualKey.value = res.data?.manualKey || ''
  } catch (e) {
    twoFactorSetupErr.value = e?.response?.data?.message || e?.message || '生成二维码失败'
  } finally {
    twoFactorSetupLoading.value = false
  }
}

function closeTwoFactorSetup() {
  twoFactorSetupOpen.value = false
  twoFactorSetupCode.value = ''
  twoFactorSetupErr.value = ''
}

async function confirmTwoFactorSetup() {
  if (twoFactorSetupCode.value.length !== 6) return
  twoFactorSetupConfirming.value = true
  twoFactorSetupErr.value = ''
  try {
    await twoFactorApi.enable(twoFactorSetupCode.value)
    profileData.value = { ...profileData.value, twoFactorEnabled: true }
    user.setProfile({ ...user.profile, twoFactorEnabled: true })
    closeTwoFactorSetup()
    showToast('二级验证已开启', { type: 'success' })
  } catch (e) {
    twoFactorSetupErr.value = e?.response?.data?.message || e?.message || '验证码错误'
  } finally {
    twoFactorSetupConfirming.value = false
  }
}

function resetTwoFactorPrompt() {
  twoFactorPromptError.value = ''
  twoFactorPromptLoading.value = false
}

async function submitTwoFactorPrompt(code) {
  twoFactorPromptLoading.value = true
  twoFactorPromptError.value = ''
  try {
    let ok = false
    if (twoFactorPromptPurpose.value === 'disable') ok = await performDisableTwoFactor(code)
    else if (twoFactorPromptPurpose.value === 'email') ok = await performVerifyEmail(code)
    else ok = await performChangePwd(code)
    if (ok) twoFactorPromptOpen.value = false
    else if (!twoFactorPromptError.value) twoFactorPromptError.value = '验证失败，请确认动态验证码与操作条件'
  } finally {
    twoFactorPromptLoading.value = false
  }
}

async function performDisableTwoFactor(code) {
  try {
    await twoFactorApi.disable(code)
    profileData.value = { ...profileData.value, twoFactorEnabled: false }
    user.setProfile({ ...user.profile, twoFactorEnabled: false })
    showToast('二级验证已关闭', { type: 'success' })
    return true
  } catch (e) {
    twoFactorPromptError.value = e?.response?.data?.message || e?.message || '动态验证码错误'
    return false
  }
}

// ==================== 已授权应用 ====================
async function loadOauthApps() {
  oauthAppsLoading.value = true
  try {
    const res = await userOauthApi.apps()
    // 响应拦截器返回 body，授权列表在 body.data
    oauthApps.value = Array.isArray(res.data) ? res.data : []
  } catch {
    // 静默失败：不打扰用户，列表保持上次结果
    oauthApps.value = oauthApps.value || []
  } finally {
    oauthAppsLoading.value = false
  }
}

async function revokeOauthApp(app) {
  const ok = await confirmDialog({
    title: '取消授权',
    message: '确定要取消该应用的授权吗？取消后该应用将无法通过第三方快捷登录您的账号。',
    confirmText: '取消授权',
    cancelText: '保留授权'
  })
  if (!ok) return
  revokingAppId.value = app.id
  try {
    await userOauthApi.revokeApp(app.id)
    showToast('已取消授权', { type: 'success' })
    await loadOauthApps()
  } catch (e) {
    showToast(e?.response?.data?.message || '取消授权失败，请稍后重试', { type: 'error' })
  } finally {
    revokingAppId.value = ''
  }
}

// ==================== 外观 / 背景设置 ====================
let bgMotionQuery = null
function onBgMotionChange(e) {
  bgReducedMotion.value = !!e.matches
}

function readLocalBg() {
  try {
    return (localStorage.getItem(BG_CUSTOM_KEY) || '').trim()
  } catch {
    return ''
  }
}

/** 将设置写入 localStorage 并通知 App.vue 立即应用（同页即时生效，无需刷新）。 */
function writeBgSettings(next) {
  bgSettings.value = saveBackgroundSettings(next)
  window.dispatchEvent(new CustomEvent(BG_SETTINGS_EVENT, { detail: bgSettings.value }))
}

function setBgMode(mode) {
  if (!BACKGROUND_MODES.some((m) => m.id === mode) || bgSettings.value.mode === mode) return
  bgMsg.value = ''
  writeBgSettings({ ...bgSettings.value, mode })
}

function isPresetSelected(id) {
  if (bgSettings.value.mode === 'carousel') return bgSettings.value.carouselIds.includes(id)
  return bgSettings.value.fixedId === id
}

function selectPreset(id) {
  bgMsg.value = ''
  if (bgSettings.value.mode === 'carousel') {
    const ids = bgSettings.value.carouselIds
    if (ids.includes(id) && ids.length <= 2) {
      bgMsg.value = '轮播至少保留 2 张背景；想只显示一张可切换到“固定背景”。'
      bgMsgType.value = 'err'
      return
    }
    const wanted = new Set(ids)
    if (wanted.has(id)) wanted.delete(id)
    else wanted.add(id)
    const ordered = BACKGROUND_PRESETS.map((p) => p.id).filter((pid) => wanted.has(pid))
    writeBgSettings({ ...bgSettings.value, carouselIds: ordered })
  } else if (bgSettings.value.mode === 'fixed') {
    writeBgSettings({ ...bgSettings.value, fixedId: id })
  }
}

function selectCustomBg() {
  if (!localBg.value) return
  bgMsg.value = ''
  writeBgSettings({ ...bgSettings.value, mode: 'fixed', fixedId: 'custom' })
}

function chooseBgFile() {
  bgFileInput.value?.click()
}

/** 浏览器端压缩：限制最长边 + 二分下调 JPEG 质量，直到能放进 localStorage */
async function compressBg(file) {
  const bitmap = await createImageBitmap(file)
  const scale = Math.min(1, BG_MAX_EDGE / Math.max(bitmap.width, bitmap.height))
  const width = Math.max(1, Math.round(bitmap.width * scale))
  const height = Math.max(1, Math.round(bitmap.height * scale))
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('当前浏览器不支持图片处理')
  ctx.drawImage(bitmap, 0, 0, width, height)
  bitmap.close?.()

  let quality = 0.86
  let dataUrl = canvas.toDataURL('image/jpeg', quality)
  while (dataUrl.length > BG_MAX_CHARS && quality > 0.42) {
    quality -= 0.1
    dataUrl = canvas.toDataURL('image/jpeg', quality)
  }
  if (dataUrl.length > BG_MAX_CHARS) {
    throw new Error('图片过于复杂，请换一张更小的图片')
  }
  return dataUrl
}

async function uploadBgImage(e) {
  const file = e.target.files?.[0]
  if (e.target) e.target.value = '' // 允许重复选择同一张图
  if (!file) return
  if (!file.type.startsWith('image/')) {
    bgMsg.value = '请选择图片文件'
    bgMsgType.value = 'err'
    return
  }
  bgUploading.value = true
  bgMsg.value = ''
  try {
    const dataUrl = await compressBg(file)
    try {
      localStorage.setItem(BG_CUSTOM_KEY, dataUrl)
    } catch {
      throw new Error('本机存储空间不足，请换一张更小的图片')
    }
    localBg.value = dataUrl
    writeBgSettings({ ...bgSettings.value, mode: 'fixed', fixedId: 'custom' })
    bgMsg.value = '自定义背景已保存并应用'
    bgMsgType.value = 'ok'
  } catch (err) {
    bgMsg.value = '设置失败：' + (err?.message || err)
    bgMsgType.value = 'err'
  } finally {
    bgUploading.value = false
  }
}

function removeCustomBg() {
  try {
    localStorage.removeItem(BG_CUSTOM_KEY)
  } catch {
    /* 忽略隐私模式下的写入异常 */
  }
  localBg.value = ''
  const next = { ...bgSettings.value }
  if (next.fixedId === 'custom') next.fixedId = DEFAULT_BACKGROUND_SETTINGS.fixedId
  writeBgSettings(next)
  bgMsg.value = '已移除自定义图片'
  bgMsgType.value = 'ok'
}

async function resetBgSettings() {
  if (localBg.value) {
    const ok = await confirmDialog({
      title: '恢复默认背景',
      message: '将恢复默认轮播背景，并移除本机保存的自定义图片。',
      confirmText: '恢复默认',
      cancelText: '取消',
    })
    if (!ok) return
  }
  try {
    localStorage.removeItem(BG_SETTINGS_KEY)
    localStorage.removeItem(BG_CUSTOM_KEY)
  } catch {
    /* 忽略隐私模式下的写入异常 */
  }
  localBg.value = ''
  bgSettings.value = defaultBackgroundSettings()
  window.dispatchEvent(new CustomEvent(BG_SETTINGS_EVENT, { detail: bgSettings.value }))
  bgMsg.value = '已恢复默认背景设置'
  bgMsgType.value = 'ok'
}

async function sendVerifyCode() {
  if (!bind.email) return alert('请先输入邮箱')
  codeSending.value = true
  bindMsg.value = ''
  try {
    await api.post('/profile/send-verify', { email: bind.email })
    bindMsg.value = '验证码已发送'
    bindMsgType.value = 'ok'
    showVerifyInput.value = true
  } catch (e) {
    bindMsg.value = '发送失败: ' + e.message
    bindMsgType.value = 'err'
  } finally { codeSending.value = false }
}

async function verifyEmail() {
  if (!bind.verifyCode) return alert('请输入验证码')
  if (twoFactorEnabled.value) {
    twoFactorPromptPurpose.value = 'email'
    twoFactorPromptError.value = ''
    twoFactorPromptOpen.value = true
    return
  }
  await performVerifyEmail('')
}

async function performVerifyEmail(twoFactorCode) {
  verifyLoading.value = true
  try {
    await api.post('/profile/verify-email', {
      email: bind.email,
      code: bind.verifyCode,
      ...(twoFactorCode ? { twoFactorCode } : {})
    })
    bindMsg.value = '邮箱验证成功'
    bindMsgType.value = 'ok'
    showVerifyInput.value = false
    bind.verifyCode = ''
    profileData.value.email = bind.email
    return true
  } catch (e) {
    bindMsg.value = '验证失败: ' + (e?.response?.data?.message || e.message)
    bindMsgType.value = 'err'
    return false
  } finally { verifyLoading.value = false }
}

const qqBound = computed(() => {
  const status = user.bindStatus
  if (status && typeof status.bound === 'boolean') return status.bound
  return !!user.profile?.qqBound
})
const qqBindNotice = ref('')

function formatBindTime(value) {
  if (!value) return '—'
  const d = new Date(value)
  if (!Number.isFinite(d.getTime())) return String(value)
  return d.toLocaleString('zh-CN', { hour12: false })
}

async function requestBindCode() {
  qqBindNotice.value = ''
  if (!user.issueBindCode) {
    qqBindNotice.value = '当前页面暂不可用，请刷新后重试。'
    return
  }
  await user.issueBindCode()
  if (user.bindError) showToast(user.bindError)
}

async function refreshBindStatus() {
  qqBindNotice.value = ''
  if (!user.refreshBindStatus) return
  await user.refreshBindStatus()
  if (qqBound.value) {
    qqBindNotice.value = '绑定成功，已同步绑定信息。'
    showToast('QQ 绑定成功')
  } else {
    qqBindNotice.value = '尚未检测到绑定。请确认已在 QQ 群内 @机器人 发送“绑定 验证码”。'
  }
}

async function loadPasskeys() {
  try {
    const res = await authApi.passkeyCredentials()
    passkeys.value = res.data?.credentials || []
  } catch { /* ignore */ }
}

async function registerPasskey() {
  passkeyMsg.value = ''
  if (!passkeyPassword.value) { passkeyMsg.value = '请输入当前密码'; passkeyMsgType.value = 'err'; return }
  passkeyLoading.value = true
  try {
    if (!(await isPlatformPasskeyAvailable())) {
      passkeyMsg.value = '当前设备没有可用的平台 Passkey 认证器（指纹/面容/PIN）'
      passkeyMsgType.value = 'err'
      return
    }
    const optionsRes = await authApi.passkeyRegisterOptions({ password: passkeyPassword.value })
    const credential = await createPasskey(optionsRes.data?.options || {})
    const res = await authApi.passkeyRegisterVerify({
      credential,
      name: '我的 Passkey',
      transports: credential.response.transports
    })
    passkeys.value = res.data?.credentials || []
    passkeyPassword.value = ''
    passkeyMsg.value = 'Passkey 绑定成功'
    passkeyMsgType.value = 'ok'
  } catch (e) {
    if (/credential manager/i.test(String(e?.message || ''))) {
      passkeyMsg.value = '系统凭据管理器不可用：请先在本机启用 Windows Hello（PIN/指纹），或在手机上完成绑定'
    } else if (e?.name === 'NotAllowedError') passkeyMsg.value = 'Passkey 绑定已取消或验证超时'
    else passkeyMsg.value = e?.response?.data?.message || e.message || 'Passkey 绑定失败'
    passkeyMsgType.value = 'err'
  } finally {
    passkeyLoading.value = false
  }
}

async function removePasskey(item) {
  passkeyMsg.value = ''
  if (!passkeyPassword.value) { passkeyMsg.value = '请输入当前密码后再移除'; passkeyMsgType.value = 'err'; return }
  if (!window.confirm(`确认移除「${item.name || 'Passkey'}」？`)) return
  passkeyLoading.value = true
  try {
    const res = await authApi.passkeyDeleteCredential(item.id, { password: passkeyPassword.value })
    passkeys.value = res.data?.credentials || []
    passkeyPassword.value = ''
    passkeyMsg.value = 'Passkey 已移除'
    passkeyMsgType.value = 'ok'
  } catch (e) {
    passkeyMsg.value = e?.response?.data?.message || e.message || '移除失败'
    passkeyMsgType.value = 'err'
  } finally {
    passkeyLoading.value = false
  }
}

async function changePwd() {
  if (pwd.value.newP !== pwd.value.confirm) { pwdMsg.value = '两次密码不一致'; pwdMsgType.value = 'err'; return }
  if (twoFactorEnabled.value) {
    twoFactorPromptPurpose.value = 'password'
    twoFactorPromptError.value = ''
    twoFactorPromptOpen.value = true
    return
  }
  await performChangePwd('')
}

async function performChangePwd(twoFactorCode) {
  pwdLoading.value = true
  try {
    await profileApi.update({
      oldPassword: pwd.value.old,
      newPassword: pwd.value.newP,
      ...(twoFactorCode ? { twoFactorCode } : {})
    })
    pwdMsg.value = '密码修改成功'
    pwdMsgType.value = 'ok'
    pwd.value = { old: '', newP: '', confirm: '' }
    return true
  } catch (e) {
    pwdMsg.value = e?.response?.data?.message || e.message
    pwdMsgType.value = 'err'
    return false
  } finally {
    pwdLoading.value = false
  }
}
</script>

<style scoped>
/* 让卡片从背景图中“浮”出来，内部保持干净的近白底 */
.profile > .card {
  margin-bottom: 28px;
  border: 1px solid rgba(15, 23, 42, .06);
  background: rgba(255, 255, 255, .95);
  box-shadow: 0 10px 28px rgba(15, 23, 42, .06);
  backdrop-filter: blur(20px) saturate(130%);
  -webkit-backdrop-filter: blur(20px) saturate(130%);
}
.profile > .card:last-child { margin-bottom: 0; }

/* 两个核心时长数据 */
.profile-hours {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  margin: 4px 0 24px;
  padding-bottom: 20px;
  border-bottom: 1px solid rgba(0, 0, 0, .05);
}
.profile-hours__item + .profile-hours__item {
  padding-left: 28px;
  border-left: 1px solid rgba(0, 0, 0, .05);
}
.profile-hours__label {
  display: block;
  margin-bottom: 7px;
  color: #6b7280;
  font-size: 12px;
  font-weight: 500;
  letter-spacing: .02em;
}
.profile-hours__value {
  color: #111;
  font-size: 32px;
  font-weight: 700;
  line-height: 1;
  font-variant-numeric: tabular-nums;
}
.profile-hours__value small {
  margin-left: 3px;
  color: #6b7280;
  font-size: 14px;
  font-weight: 600;
}

/* 基本信息：3 × 2 网格，细线切分 */
.profile-info-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  border-top: 1px solid rgba(0, 0, 0, .05);
  border-left: 1px solid rgba(0, 0, 0, .05);
}
.profile-cell {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
  padding: 14px 16px;
  border-right: 1px solid rgba(0, 0, 0, .05);
  border-bottom: 1px solid rgba(0, 0, 0, .05);
}
.profile-cell:nth-child(3n) { border-right: none; }
.profile-cell:nth-last-child(-n + 3) { border-bottom: none; }
.profile-label {
  color: #6b7280;
  font-size: 12px;
  font-weight: 500;
  line-height: 1.4;
}
.profile-value {
  overflow: hidden;
  color: #111827;
  font-size: 14px;
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.profile-value--strong { font-weight: 600; }

/* 头像容器边框交给页面，圆形裁剪/加载失败回退逻辑在 UserAvatar 内 */
.profile-avatar { border: 3px solid var(--c-border); }
.profile-avatar-row { align-items: flex-start; }
.profile-avatar-placeholder {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  width: 80px;
  height: 80px;
  border: 3px solid var(--c-border);
  border-radius: 50%;
  color: #fff;
  background: linear-gradient(145deg, #64748b, #94a3b8);
}
.profile-avatar-placeholder svg { width: 58%; height: 58%; }
.profile-avatar-copy { min-width: 0; }
.avatar-file-input { display: none; }
.avatar-upload-btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-height: 40px;
  margin-top: 10px;
  padding: 0 15px;
  border: 1px solid rgba(255, 255, 255, .72);
  border-radius: 12px;
  color: #0a84ff;
  background: rgba(255, 255, 255, .55);
  box-shadow: 0 8px 22px rgba(15, 23, 42, .08), inset 0 1px 0 rgba(255, 255, 255, .8);
  backdrop-filter: blur(16px) saturate(150%);
  -webkit-backdrop-filter: blur(16px) saturate(150%);
  font-size: 13px;
  font-weight: 650;
  cursor: pointer;
  transition: transform .16s ease, background .16s ease;
}
.avatar-upload-btn:hover { background: rgba(255, 255, 255, .78); transform: translateY(-1px); }
.avatar-upload-btn:disabled { opacity: .6; cursor: wait; transform: none; }
.security-card__head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.security-card__head h3 { margin-bottom: 5px; }
.security-badge {
  flex: 0 0 auto;
  padding: 4px 10px;
  border-radius: 999px;
  color: #64748b;
  background: rgba(100, 116, 139, .12);
  font-size: 12px;
  font-weight: 650;
}
.security-badge--on { color: #147a3c; background: rgba(36, 138, 61, .12); }
.security-row { display: flex; align-items: center; gap: 13px; margin-top: 18px; padding-top: 16px; border-top: 1px solid rgba(0, 0, 0, .05); }
.security-row__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  width: 40px;
  height: 40px;
  border-radius: 12px;
  color: #0a84ff;
  background: rgba(10, 132, 255, .1);
}
.security-row__copy { flex: 1; min-width: 0; }
.security-row__copy strong { display: block; color: var(--c-text); font-size: 14px; }
.security-row__copy p { margin: 4px 0 0; color: var(--c-text-muted); font-size: 12.5px; line-height: 1.6; }
.twofa-setup { min-height: 40px; }
.twofa-qr-box { display: grid; place-items: center; min-height: 204px; margin: 14px 0 8px; padding: 8px; border: 1px solid rgba(0, 0, 0, .06); border-radius: 16px; background: #fff; }
.twofa-qr-box img { display: block; width: 188px; height: 188px; }
.twofa-manual { margin: 0 0 14px; color: #64748b; font-size: 12px; overflow-wrap: anywhere; }
.twofa-manual code { color: #334155; font-size: 12px; }
.twofa-code-input { letter-spacing: .25em; text-align: center; font-size: 20px; font-variant-numeric: tabular-nums; }
.twofa-setup-loading { padding: 10px 0; }

@media (max-width: 560px) {
  .profile-avatar-row { align-items: center; }
  .security-row { align-items: flex-start; flex-wrap: wrap; }
  .security-row .btn { margin-left: 53px; }
}
:global(html[data-theme='dark']) .security-row__copy strong { color: #f5f7fb; }
:global(html[data-theme='dark']) .security-row__copy p { color: #a7b0c0; }
:global(html[data-theme='dark']) .avatar-upload-btn {
  border-color: rgba(255, 255, 255, .13);
  background: rgba(255, 255, 255, .08);
}
:global(html[data-theme='dark']) .twofa-qr-box { border-color: rgba(255, 255, 255, .1); }
.fsd-level-badge {
  display: inline-block;
  width: fit-content;
  padding: 2px 8px;
  color: #2563eb;
  border-radius: 6px;
  background: #eff6ff;
  font-size: 12px;
  font-weight: 600;
}

/* 绑定设置：紧凑输入框 + 同行按钮 */
.profile-bind { max-width: 400px; }
.bind-field { margin-bottom: 16px; }
.bind-field > .profile-label { display: block; margin-bottom: 7px; }
.bind-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.bind-input {
  flex: 1;
  min-width: 0;
  height: 40px;
  padding: 0 12px;
  border-radius: 8px;
}
.profile-bind > .bind-input {
  display: block;
  width: 100%;
  max-width: 400px;
}
.bind-btn {
  flex: 0 0 auto;
  height: 40px;
  padding: 0 14px;
  border: 0;
  border-radius: 8px;
  box-shadow: none;
  white-space: nowrap;
}
.bind-btn:hover { border: 0; box-shadow: none; }
.bind-btn--save { min-width: 112px; }
.bind-message { line-height: 1.5; }

/* 深色主题下保持同样的“实心卡片”可读性 */
html[data-theme='dark'] .profile > .card {
  border-color: rgba(255, 255, 255, .08);
  background: rgba(15, 23, 42, .92);
  box-shadow: 0 10px 28px rgba(0, 0, 0, .22);
}
html[data-theme='dark'] .profile-hours,
html[data-theme='dark'] .profile-hours__item + .profile-hours__item,
html[data-theme='dark'] .profile-info-grid,
html[data-theme='dark'] .profile-cell {
  border-color: rgba(255, 255, 255, .08);
}
html[data-theme='dark'] .profile-hours__value,
html[data-theme='dark'] .profile-value { color: #f8fafc; }
html[data-theme='dark'] .profile-hours__label,
html[data-theme='dark'] .profile-label,
html[data-theme='dark'] .profile-hours__value small { color: #94a3b8; }
html[data-theme='dark'] .fsd-level-badge { color: #93c5fd; background: rgba(37, 99, 235, .16); }

/* 外观 / 背景设置卡片（白底液态玻璃：浅底、细边界、留白优先） */
.bg-settings__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  margin-bottom: 18px;
}
.bg-settings__head h3 { margin-bottom: 6px; }
.bg-settings__reset { flex-shrink: 0; }
.bg-mode-switch {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 4px;
  border: 1px solid rgba(15, 23, 42, .06);
  border-radius: 14px;
  background: rgba(241, 245, 249, .78);
  box-shadow: inset 0 1px 2px rgba(15, 23, 42, .04);
}
.bg-mode-btn {
  border: 0;
  background: transparent;
  border-radius: 10px;
  padding: 8px 16px;
  font-size: 13px;
  line-height: 1.4;
  font-weight: 600;
  color: var(--c-text-muted);
  cursor: pointer;
  transition: color .18s ease, background-color .18s ease, box-shadow .18s ease;
}
.bg-mode-btn:hover { color: var(--c-text); }
.bg-mode-btn.active {
  color: var(--c-primary);
  background: #fff;
  box-shadow: 0 2px 10px rgba(15, 23, 42, .08), 0 0 0 1px rgba(0, 113, 227, .08);
}
.bg-mode-btn:focus-visible,
.bg-preset:focus-visible { outline: 2px solid rgba(0, 113, 227, .55); outline-offset: 2px; }
.bg-mode-hint {
  margin: 10px 0 18px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--c-text-muted);
}
.bg-preset-section { margin-top: 2px; }
.bg-time-section { margin-top: 2px; }
.bg-preset-caption {
  margin: 0 0 12px;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.6;
  color: var(--c-text);
}
.bg-presets {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
  gap: 12px;
  max-width: 760px;
}
.bg-presets--time {
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  max-width: 760px;
}
.bg-preset {
  position: relative;
  display: flex;
  flex-direction: column;
  padding: 7px;
  border: 1.5px solid rgba(15, 23, 42, .07);
  border-radius: 16px;
  background: rgba(255, 255, 255, .72);
  color: var(--c-text);
  text-align: left;
  cursor: pointer;
  transition: border-color .18s ease, box-shadow .18s ease, transform .18s ease, background-color .18s ease;
}
.bg-preset:hover {
  border-color: rgba(0, 113, 227, .45);
  background: rgba(255, 255, 255, .92);
  transform: translateY(-1px);
  box-shadow: 0 10px 24px rgba(15, 23, 42, .07);
}
.bg-preset.active {
  border-color: var(--c-primary);
  background: rgba(0, 113, 227, .065);
  box-shadow: 0 0 0 3px rgba(0, 113, 227, .13), 0 10px 26px rgba(0, 113, 227, .12);
}
.bg-preset--time { cursor: default; }
.bg-preset--time:hover { transform: none; box-shadow: none; }
.bg-preset__thumb {
  display: block;
  width: 100%;
  aspect-ratio: 16 / 9;
  border-radius: 10px;
  overflow: hidden;
  background: #eaf1f8;
}
.bg-preset__thumb img { display: block; width: 100%; height: 100%; object-fit: cover; }
.bg-preset__label {
  display: block;
  margin-top: 8px;
  padding: 0 2px;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.4;
}
.bg-preset__time {
  display: block;
  margin-top: 2px;
  padding: 0 2px 2px;
  font-size: 11px;
  line-height: 1.5;
  color: var(--c-text-muted);
}
.bg-preset__check {
  position: absolute;
  top: 13px;
  right: 13px;
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: var(--c-primary);
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  box-shadow: 0 4px 12px rgba(0, 113, 227, .35);
}
.bg-preset-note { margin: 12px 0 0; font-size: 12px; line-height: 1.6; color: var(--c-text-muted); }
.bg-custom-row { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin-top: 16px; }

/* 深色主题兼容：保持同样的浅边界与低对比层次 */
html[data-theme='dark'] .bg-mode-switch { background: rgba(255, 255, 255, .055); border-color: rgba(255, 255, 255, .08); }
html[data-theme='dark'] .bg-mode-btn.active {
  background: rgba(30, 41, 59, .92);
  color: #93c5fd;
  box-shadow: 0 2px 10px rgba(0, 0, 0, .25), 0 0 0 1px rgba(138, 180, 255, .14);
}
html[data-theme='dark'] .bg-preset { background: rgba(15, 23, 42, .55); border-color: rgba(255, 255, 255, .08); color: #f8fafc; }
html[data-theme='dark'] .bg-preset:hover { background: rgba(30, 41, 59, .72); border-color: rgba(138, 180, 255, .38); }
html[data-theme='dark'] .bg-preset.active { background: rgba(10, 132, 255, .16); border-color: rgba(138, 180, 255, .65); box-shadow: 0 0 0 3px rgba(10, 132, 255, .16); }

/* 界面布局切换卡片 */
.layout-options {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 12px;
  max-width: 560px;
}
.layout-option {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 14px;
  border-radius: var(--radius-md);
  border: 1.5px solid var(--c-border-light);
  background: transparent;
  text-align: left;
  cursor: pointer;
  color: var(--c-text);
  transition: border-color .18s ease, background-color .18s ease, transform .18s ease;
}
.layout-option:hover {
  border-color: var(--c-primary);
  background: rgba(0, 113, 227, .05);
  transform: translateY(-1px);
}
.layout-option.active {
  border-color: var(--c-primary);
  background: rgba(0, 113, 227, .08);
  box-shadow: inset 0 0 0 1px rgba(0, 113, 227, .18);
}
.layout-option__label { font-size: 14px; font-weight: 600; }
.layout-option__hint { font-size: 12px; color: var(--c-text-muted); line-height: 1.5; }
.layout-option__preview {
  position: relative;
  display: block;
  width: 100%;
  height: 62px;
  border-radius: 8px;
  background: var(--c-bg-soft, rgba(128, 128, 128, .08));
  overflow: hidden;
  margin-bottom: 2px;
}
.layout-option__preview i { position: absolute; display: block; border-radius: 3px; background: rgba(0, 113, 227, .35); }
.layout-option__preview--sidebar i:nth-child(1) { left: 0; top: 0; bottom: 0; width: 26%; background: rgba(0, 113, 227, .28); }
.layout-option__preview--sidebar i:nth-child(2) { left: 34%; right: 8%; top: 18%; height: 14%; }
.layout-option__preview--topbar i:nth-child(1) { left: 0; right: 0; top: 0; height: 24%; background: rgba(0, 113, 227, .28); }
.layout-option__preview--topbar i:nth-child(2) { left: 8%; right: 8%; top: 40%; height: 14%; }
html[data-theme='dark'] .layout-option:hover { background: rgba(10, 132, 255, .1); }
html[data-theme='dark'] .layout-option.active { background: rgba(10, 132, 255, .16); box-shadow: inset 0 0 0 1px rgba(138, 180, 255, .3); }

@media (max-width: 760px) {
  .profile-info-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .profile-cell:nth-child(3n) { border-right: 1px solid rgba(0, 0, 0, .05); }
  .profile-cell:nth-child(2n) { border-right: none; }
  .profile-cell:nth-last-child(-n + 2) { border-bottom: none; }
  .profile-cell:nth-last-child(3) { border-bottom: 1px solid rgba(0, 0, 0, .05); }
}

@media (max-width: 520px) {
  .profile-hours { grid-template-columns: 1fr; }
  .profile-hours__item + .profile-hours__item {
    margin-top: 16px;
    padding-top: 16px;
    padding-left: 0;
    border-top: 1px solid rgba(0, 0, 0, .05);
    border-left: 0;
  }
  .bind-row { gap: 6px; }
  .bind-btn { padding: 0 10px; font-size: 12px; }
}

/* ===== 2FA ===== */

.passkey-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 0;
  border-bottom: 1px solid var(--c-border-light);
}
.passkey-row strong { display: block; font-size: 13px; color: var(--c-text); }
.passkey-row span { display: block; margin-top: 2px; font-size: 11px; color: var(--c-text-muted); }
.passkey-form { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; max-width: 520px; }
.passkey-form .input { flex: 1; min-width: 180px; }

/* ===== 已授权应用 ===== */
.oauth-apps {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.oauth-app {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid var(--glass-border-strong);
  border-radius: var(--radius-md);
  background: var(--glass-bg-strong);
  backdrop-filter: blur(calc(var(--glass-blur) * .6)) saturate(var(--glass-saturate));
  -webkit-backdrop-filter: blur(calc(var(--glass-blur) * .6)) saturate(var(--glass-saturate));
  box-shadow: var(--glass-highlight);
  transition: border-color var(--transition), background var(--transition);
}
.oauth-app:hover {
  border-color: var(--c-primary);
  background: var(--glass-bg-strong);
}

.oauth-app__icon {
  display: flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  width: 38px;
  height: 38px;
  overflow: hidden;
  border: 1px solid var(--glass-border);
  border-radius: 11px;
  background: var(--panel-bg);
  color: var(--c-text-secondary);
  font-size: 15px;
  font-weight: 700;
}
.oauth-app__icon img { width: 22px; height: 22px; object-fit: contain; }
.oauth-app__icon-fallback { line-height: 1; }

.oauth-app__body {
  display: flex;
  flex-direction: column;
  gap: 3px;
  flex: 1;
  min-width: 0;
}
.oauth-app__name {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--c-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.oauth-app__meta {
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--c-text-muted);
}

/* 幽灵按钮：常态灰，Hover 转红 */
.oauth-app__revoke {
  flex: 0 0 auto;
  height: 30px;
  padding: 0 12px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--c-text-muted);
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: color .18s ease, border-color .18s ease, background .18s ease;
}
.oauth-app__revoke:hover:not(:disabled) {
  border-color: color-mix(in srgb, var(--c-danger) 34%, transparent);
  background: color-mix(in srgb, var(--c-danger) 9%, transparent);
  color: var(--c-danger);
}
.oauth-app__revoke:focus-visible {
  outline: 2px solid var(--c-primary);
  outline-offset: 2px;
}
.oauth-app__revoke:disabled { opacity: .55; cursor: default; }

.oauth-apps__empty {
  margin: 2px 0 0;
  padding: 22px 0;
  text-align: center;
  font-size: 12.5px;
  color: var(--c-text-muted);
}

html[data-theme='dark'] .oauth-app {
  border-color: rgba(255, 255, 255, .10);
  background: rgba(255, 255, 255, .045);
}
html[data-theme='dark'] .oauth-app:hover {
  border-color: rgba(10, 132, 255, .45);
  background: rgba(255, 255, 255, .07);
}
html[data-theme='dark'] .oauth-app__icon {
  border-color: rgba(255, 255, 255, .12);
  background: rgba(255, 255, 255, .06);
}
html[data-theme='dark'] .oauth-apps__empty { color: #8b94a3; }

@media (max-width: 560px) {
  .oauth-app { gap: 10px; padding: 11px 12px; }
  .oauth-app__icon { width: 34px; height: 34px; border-radius: 10px; }
  .oauth-app__revoke { padding: 0 8px; font-size: 11.5px; }
}

/* QQ 绑定卡片 */
.qq-bind-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
}
.qq-bind-head h3 { margin: 0 0 6px; }
.qq-bind-head p { margin: 0; }
.qq-bind-state {
  flex: 0 0 auto;
  padding: 4px 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}
.qq-bind-state.is-bound {
  color: #1a7f37;
  background: rgba(52, 199, 89, .12);
  border: 1px solid rgba(52, 199, 89, .22);
}
.qq-bind-state.is-unbound {
  color: #6b7280;
  background: rgba(107, 114, 128, .1);
  border: 1px solid rgba(107, 114, 128, .18);
}
.qq-bind-bound {
  display: grid;
  gap: 10px;
  max-width: 560px;
}
.qq-bind-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16px;
  padding: 11px 0;
  border-bottom: 1px solid rgba(15, 23, 42, .07);
  font-size: 14px;
}
.qq-bind-row span { color: #6b7280; }
.qq-bind-row strong { color: #1d1d1f; font-weight: 600; text-align: right; word-break: break-all; }
.qq-bind-legacy { margin: 0 0 14px; }
.qq-bind-note { margin: 4px 0 0; }
.qq-bind-empty {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 16px 18px;
  border: 1px dashed rgba(15, 23, 42, .14);
  border-radius: 16px;
  background: rgba(248, 250, 252, .7);
}
.qq-bind-empty p { margin: 0; max-width: 460px; }
.qq-bind-cta { flex: 0 0 auto; }
.qq-bind-error { color: var(--c-danger); }
.qq-bind-notice { color: #0071e3; }
.qq-bind-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 14px;
}
@media (max-width: 640px) {
  .qq-bind-empty { align-items: flex-start; }
  .qq-bind-cta { width: 100%; }
}
</style>
