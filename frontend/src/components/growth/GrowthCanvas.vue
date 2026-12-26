<template>
  <div class="growth-canvas">
    <slot />
  </div>
</template>

<script setup>
/**
 * 应用内增长页面（履历 / 活动 2.0 / 运营后台）的白色画布。
 * - 提供局部设计变量，页面内既可沿用现有 tokens，也不受暗色主题下全局变量翻转影响；
 * - 白色页面底色 (#fff) + 极淡的环境光，符合官网液态玻璃与留白约束；
 * - 不修改任何全局样式，仅包裹本页内容。
 */
</script>

<style scoped>
.growth-canvas {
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

  position: relative;
  color: var(--ink);
  background-color: #fff;
  background-image: radial-gradient(720px 300px at 100% 0%, rgba(0, 113, 227, 0.045), transparent 70%);
  border: 1px solid var(--line);
  border-radius: 28px;
  box-shadow: 0 20px 60px rgba(20, 36, 60, 0.055), 0 2px 8px rgba(20, 36, 60, 0.03);
  padding: 36px 38px 46px;
  min-height: calc(100vh - 128px);
  font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', 'SF Pro Text', 'PingFang SC', 'Microsoft YaHei', sans-serif;
  -webkit-font-smoothing: antialiased;
}

/* 应用外壳的背景层是 fixed + z-index:-1；本页挂载时用同层白底覆盖，保证主底色为纯白。
   页面卸载后自动失效，不影响其他页面。 */
.growth-canvas::before {
  content: '';
  position: fixed;
  inset: 0;
  z-index: -1;
  background: #fff;
  pointer-events: none;
}

@media (max-width: 760px) {
  .growth-canvas {
    padding: 24px 16px 32px;
    border-radius: 20px;
    min-height: calc(100vh - 100px);
  }
}
</style>
