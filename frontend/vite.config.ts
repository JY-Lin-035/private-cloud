import { readFileSync, existsSync } from 'node:fs'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const BUILD_ID = existsSync('.buildid') ? readFileSync('.buildid', 'utf8').trim() : String(Date.now())

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const aadsId = /^\d{4,12}$/.test((env.VITE_AADS_UNIT_ID || '').trim())
    ? env.VITE_AADS_UNIT_ID.trim()
    : ''

  return {
    define: { __BUILD_TS__: JSON.stringify(BUILD_ID) },
    plugins: [
      react(),
      tailwindcss(),
      {
        name: 'inject-aads-noscript',
        transformIndexHtml(html) {
          if (!aadsId) return html
          const snippet = `    <!-- BEGIN AADS AD UNIT ${aadsId} -->\n    <div id="frame" style="width: 100%;margin: auto;position: relative; z-index: 10;"><iframe data-aa='${aadsId}' src='https://acceptable.a-ads.com/${aadsId}/?size=Adaptive' style='border:0; padding:0; width:70%; height:auto; overflow:hidden;display: block;margin: auto'></iframe></div>\n    <!-- END AADS AD UNIT ${aadsId} -->\n  </noscript>`
          return html.replace('  </noscript>', snippet)
        },
      },
    ],
    server: {
      allowedHosts: true,
      proxy: {
        '/api': {
          target: 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
      },
    },
  }
})
