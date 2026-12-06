import path from 'node:path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// Zolai-TTS web studio. Dev calls /api/* directly (same-origin proxy to the
// FastAPI server on :7860); production build is served by the same FastAPI app
// from web/dist, so no proxy is needed there.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
    },
  },
  server: {
    port: 5174,
    proxy: {
      '/api': {
        target: process.env.ZOLAI_TTS_API ?? 'http://127.0.0.1:8001',
        changeOrigin: true,
      },
    },
    // SPA fallback: serve index.html for client-side routes so refreshing
    // pages like /tts doesn't 404 in the Vite dev server.
    configureServer: (server) => {
      server.middlewares.use((req, res, next) => {
        // Skip API proxy paths — let the proxy handle them.
        if (req.url?.startsWith('/api')) {
          return next()
        }
        // Skip static asset requests (files with extensions).
        if (req.url?.includes('.')) {
          return next()
        }
        // Everything else is a client-side route: serve index.html.
        res.statusCode = 200
        res.setHeader('Content-Type', 'text/html')
        res.end(require('fs').readFileSync(
          path.resolve(import.meta.dirname, './index.html')
        ))
      })
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
  },
})
