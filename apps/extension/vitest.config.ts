import { defineConfig } from 'vitest/config'

// Tests live in a `__tests__/` folder beside the code they test — `src/**/__tests__/*.test.ts`.
// The Python half of the repo uses `tests/` for the same reason; `__tests__` is the JS
// spelling of it. See CODEBASE_RULEBOOK.md 'Tests'.
//
// This glob is the ONLY thing that finds them: test_gate.py has no JS suite kind, so a
// file outside `__tests__/` runs nowhere and says nothing about it.
export default defineConfig({
  test: {
    include: ['src/**/__tests__/*.test.ts'],
    environment: 'node',
  },
})
