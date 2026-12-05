import react from '@vitejs/plugin-react'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'
import { apiBaseProblem } from './src/api/baseUrl.ts'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  // On Vercel the app is static and has no backend of its own: without the Render
  // origin every API call would hit the static host and fail. Stop the build instead.
  if (process.env.VERCEL && mode === 'production') {
    const problem = apiBaseProblem(loadEnv(mode, process.cwd(), 'VITE_').VITE_API_BASE_URL)
    if (problem) {
      throw new Error(`${problem}. Set it in the Vercel project settings (Environment Variables).`)
    }
  }

  return {
    plugins: [react()],
    server: {
      port: 5173,
      // Forward /api/* to the Django backend so no CORS setup is needed in dev.
      proxy: {
        '/api': {
          target: 'http://localhost:8000',
          changeOrigin: true,
        },
      },
    },
    test: {
      environment: 'jsdom',
      globals: true,
      setupFiles: './src/test/setup.ts',
      css: false,
      // Full-App renders (background, watcher, saved places) can exceed the 5 s default when all
      // test files run in parallel on a slow machine; this only guards against real hangs.
      testTimeout: 15_000,
    },
  }
})