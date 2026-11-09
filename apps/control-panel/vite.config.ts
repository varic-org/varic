import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// A worktree publishes Django on its own offset port, so the default target follows
// VARIC_BACKEND_PORT. Unset = 8001, exactly as before.
const opsTarget =
  process.env.VARIC_OPS_TARGET ||
  `http://localhost:${Number(process.env.VARIC_BACKEND_PORT) || 8001}`

export default defineConfig({
  plugins: [react()],
  resolve: {
    dedupe: ['react', 'react-dom', '@emotion/react', '@chakra-ui/react', 'framer-motion', 'next-themes'],
  },
  server: {
    host: '0.0.0.0',
    // strictPort so a second worktree's console FAILS instead of silently landing on
    // 5274 — an auto-incremented port makes "is :5273 answering?" true for the wrong
    // checkout. VARIC_OPS_PORT is how a worktree asks for its own.
    port: Number(process.env.VARIC_OPS_PORT) || 5273,
    strictPort: true,
    proxy: {
      '/ops': {
        // WHERE DJANGO IS, FROM WHEREVER THIS DEV SERVER IS RUNNING.
        //
        // This used to be the bare Docker hostname `http://backend:8000`, which only
        // resolves INSIDE the compose network — and `control-panel` is not a compose
        // service, so nothing ever ran it there. Every real local use is `npm run dev -w
        // apps/control-panel` on the host, where that hostname does not resolve and every
        // /ops call 502s. The console rendered, and nothing in it worked.
        //
        // So the default is the host's published port, and the env var is how you say
        // otherwise (running it inside the network: VARIC_OPS_TARGET=http://backend:8000).
        target: opsTarget,
        changeOrigin: true,
      },
      // LOGIN LIVES UNDER /api, NOT /ops, and it has to be proxied too.
      //
      // `authClient` posts to a RELATIVE `/api/devtools/login/` because in production
      // nginx fronts both paths on one origin. With only `/ops` proxied, that POST hit
      // Vite, which has no such route and answers any unknown path with index.html — so
      // the login screen received a 200 full of HTML, tried to read a session out of it,
      // and failed in a way that looked like bad credentials rather than a missing proxy.
      '/api': {
        target: opsTarget,
        changeOrigin: true,
      },
    },
  },
})
