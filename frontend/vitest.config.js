/**
 * Vitest 配置 —— CWFLY 前端单元测试
 *
 * - 默认环境 node（utils 都是纯逻辑，跑得最快）；
 * - 需要 DOM / localStorage / MutationObserver 的用例，在测试文件首行用
 *   `// @vitest-environment jsdom` 单独切换（jsdom@25 已在 devDependencies）；
 * - include 限定到 src 下各 __tests__ 目录的 *.test.js，避免误跑其它目录：
 *   utils（纯工具逻辑）、composables（组合式函数）以及组件/页面的轻量渲染测试。
 */
import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      // 与 vite.config.js 保持一致的 @ -> src 别名（prefetch.js 依赖 @/router）
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  test: {
    environment: 'node',
    include: ['src/**/__tests__/**/*.test.js'],
    reporters: 'default',
    clearMocks: true,
    unstubGlobals: true,
    unstubEnvs: true,
  },
})
