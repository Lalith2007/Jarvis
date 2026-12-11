import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import { FrontendConfig } from './electron/config.cjs'

// https://vite.dev/config/
export default defineConfig({
  base: './',
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': { target: FrontendConfig.BACKEND_ORIGIN, changeOrigin: true },
      '/ws': { target: FrontendConfig.BACKEND_ORIGIN, ws: true },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/__tests__/setup.ts'],
  },
})
