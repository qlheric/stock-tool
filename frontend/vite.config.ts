import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// E2E 测试可设 PROXY_TARGET 指向隔离测试后端（如 http://localhost:8766）；
// 默认仍 8765，生产/日常开发不受影响。
const apiTarget = process.env.PROXY_TARGET || 'http://localhost:8765'
const wsTarget = apiTarget.replace(/^http/, 'ws')

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // 开发期把 /api 与 /ws 代理到后端（默认 8765，可用 PROXY_TARGET 覆盖）
      '/api': {
        target: apiTarget,
        changeOrigin: true,
      },
      '/ws': {
        target: wsTarget,
        ws: true,
      },
    },
  },
})
