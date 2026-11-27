import { defineConfig } from 'vite'

export default defineConfig({
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    // Development: forward API/thumbnails to the local backend so the app can
    // always call same-origin /api paths (same as the production single port).
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
})
