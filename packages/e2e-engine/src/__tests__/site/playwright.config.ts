import { defineE2EConfig } from 'e2e-engine'

export default defineE2EConfig({
  name: 'site',
  boot: { command: ['node', 'server.mjs'], ready: '^READY (?<baseURL>\\S+) (?<state>\\S+)$', timeoutS: 30 },
  cases: './cases/*.csv',
  workers: 1,
})
