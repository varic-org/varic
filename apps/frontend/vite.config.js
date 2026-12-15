import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { pluginEntry } from './plugin.alias.mjs'

// Build-time app version = the release (the repo root's VERSION, which bump-version.mjs moves
// with apps/desktop/package.json). Embedded as __APP_VERSION__ so the WEB app shows a version
// too; on desktop the runtime window.varic.appVersion() (the actual installed app) overrides it.
const _here = dirname(fileURLToPath(import.meta.url))
const _appVersion = readFileSync(resolve(_here, '../../VERSION'), 'utf8').trim()

export default defineConfig({
  plugins: [react()],
  define: {
    __APP_VERSION__: JSON.stringify(_appVersion),
  },
  resolve: {
    // The plugin hook: `@plugin` is the plugin checkout's entry when VARIC_PLUGIN_PATH is set,
    // the in-tree stub otherwise (plugin.alias.mjs, src/plugin/).
    alias: { '@plugin': pluginEntry(_here) },
    dedupe: ['react', 'react-dom', '@emotion/react', '@chakra-ui/react', 'framer-motion', 'next-themes'],
  },
  server: {
    host: '0.0.0.0',
    port: 5173,
    watch: {
      usePolling: true, // needed inside Docker
    },
    proxy: {
      '/api': {
        // The Docker web-dev backend.
        target: 'http://backend:8000',
        changeOrigin: true,
      }
    }
  }
})
