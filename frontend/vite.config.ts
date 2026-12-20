import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

/**
 * The Baithak backend sends no CORS headers (docs/api.md §0.4), so the browser
 * reaches it through this same-origin proxy in both `vite` and `vite preview`.
 * Override the target with BAITHAK_API_TARGET (default: the documented local
 * address, http://127.0.0.1:8000).
 */
const target = process.env.BAITHAK_API_TARGET ?? 'http://127.0.0.1:8000'
const proxy = {
  '/api': { target, changeOrigin: true },
  '/health': { target, changeOrigin: true },
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: { proxy },
  preview: { proxy },
})
