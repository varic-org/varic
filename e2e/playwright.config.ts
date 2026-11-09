import { defineE2EConfig } from 'e2e-engine'

export default defineE2EConfig({
  name: 'varic',
  boot: { command: ['python3', 'boot.py'], ready: '^READY (?<baseURL>\\S+) (?<state>\\S+)$', timeoutS: 900 },
  // The UI is built once per run and every worker's boot serves it (boot.py reads E2E_DIST).
  prepare: {
    command: ['npx', 'vite', 'build', '--outDir', '{out}/dist', '--emptyOutDir'],
    cwd: '../apps/frontend',
    env: { E2E_DIST: '{out}/dist' },
  },
  adapter: './adapter.ts',
  cases: './cases/*.csv',
  drafts: './drafts',
  fakeModel: {
    scripts: './model_scripts',
    rules: './fake_model_rules.json',
    responder: ['python3', 'fake_responder_lines.py'],
  },
  lanes: { real: { requires: ['E2E_REAL_BASE_URL', 'E2E_REAL_API_KEY', 'E2E_REAL_MODEL'] } },
  ai: {
    command: ['claude', '-p'],
    // The AI writer adds tests only for a PR that changes the UI; it reads these first.
    paths: ['apps/frontend/', 'packages/ui/'],
    context: [
      'README.md',
      'specs/helpers/chat.ts',
      'specs/helpers/agents.ts',
      'specs/helpers/workflows.ts',
      'specs/helpers/settings.ts',
    ],
  },
})
