import js from '@eslint/js'
import tseslint from 'typescript-eslint'
import react from 'eslint-plugin-react'
import globals from 'globals'

// Design-system enforcement. HARD-FAIL (error) across both app src trees. The only carve-outs
// left are packages/ui (the Chakra wrapper itself) and MarkdownEditor.tsx (the file the
// @uiw ban points AT). The app design-system/ shims used to be carved out too; they now
// re-export @varic/ui only, so the bans hold over them. Scope is the two app src trees
// only — NOT the whole repo (runner/scripts/electron are out of scope).
const bannedImports = {
  paths: [
    { name: '@chakra-ui/react', message: 'Import from @varic/ui instead.' },
    { name: '@emotion/react', message: 'Import from @varic/ui instead.' },
    { name: '@emotion/styled', message: 'Import from @varic/ui instead.' },
    { name: 'next-themes', message: 'Use useColorMode from @varic/ui instead.' },
    { name: '@uiw/react-md-editor', message: 'Use <MarkdownEditor> from the design system — it follows color mode (raw import pins data-color-mode to light).' },
    { name: '@uiw/react-markdown-preview', message: 'Use <MarkdownEditor> from the design system — it follows color mode.' },
    // Same reasoning as the Chakra ban: icons are part of the design system, so the
    // set lives in one file. Importing lucide directly puts a glyph outside it, and
    // the next restyle or library swap then has to find it.
    { name: 'lucide-react', message: "Import glyphs from '@varic/ui/icons' — add the glyph there if it's missing." },
    // Same reasoning again: react-diff-view ships its own :root stylesheet with
    // hard-coded light colours. <DiffPane> is the one place that loads it and restates
    // its 22 custom properties as semantic tokens; a raw import elsewhere would paint a
    // light diff in dark mode. packages/ui carves the bans off, so DiffPane.tsx is fine.
    { name: 'react-diff-view', message: 'Use <DiffPane> from @varic/ui — a raw import bypasses the token theming.' },
  ],
}

// apps/frontend/src/services/ IS the API layer, and holds nothing else: a module that makes
// no HTTP call belongs in src/utils/. The axios instance is therefore the service layer's
// alone. Enforced because the alternative is a reviewer noticing — which it did not, 14 times,
// across pages/ and design-system/ — and because a page that owns a URL and a response shape
// is a page nothing else can reuse and no parity test can read.
const axiosBoundary = [
  {
    group: ['**/services/axios'],
    message:
      'Every API call lives in apps/frontend/src/services/. Add a function there and call that.',
  },
]

const appRules = {
  'no-restricted-imports': ['error', bannedImports],
  'react/forbid-dom-props': ['error', { forbid: ['style'] }],
  'react/forbid-elements': [
    'error',
    {
      forbid: [
        { element: 'button', message: 'Use <Button> from @varic/ui.' },
        { element: 'input', message: 'Use <Input> from @varic/ui.' },
        { element: 'select', message: 'Use <Select> from @varic/ui.' },
        { element: 'textarea', message: 'Use <Textarea> from @varic/ui.' },
        { element: 'label', message: 'Use <Field>/<Label> from @varic/ui.' },
        { element: 'a', message: 'Use <Link> from @varic/ui.' },
        { element: 'form', message: 'Avoid raw <form>; wire submit on a handler.' },
      ],
    },
  ],
}

// eslint's own `confusing-browser-globals` list, the subset that is a plausible local name.
const confusingGlobals = [
  'addEventListener', 'blur', 'close', 'closed', 'confirm', 'defaultStatus', 'event', 'external',
  'find', 'focus', 'frameElement', 'frames', 'history', 'innerHeight', 'innerWidth', 'length',
  'location', 'locationbar', 'menubar', 'moveBy', 'moveTo', 'name', 'onblur', 'onerror',
  'onfocus', 'onload', 'onresize', 'onunload', 'open', 'opener', 'opera', 'outerHeight',
  'outerWidth', 'pageXOffset', 'pageYOffset', 'parent', 'print', 'removeEventListener',
  'resizeBy', 'resizeTo', 'screen', 'screenLeft', 'screenTop', 'screenX', 'screenY', 'scroll',
  'scrollbars', 'scrollBy', 'scrollTo', 'scrollX', 'scrollY', 'self', 'status', 'statusbar',
  'stop', 'toolbar', 'top',
]

export default tseslint.config(
  // Only the design-system scope is linted; everything else is ignored.
  {
    ignores: [
      '**/dist/**',
      '**/node_modules/**',
      '**/*.config.{js,ts}',
      // Workflow-tool scripts are harness DSL, not app code — they use top-level
      // `return`, which ESLint's module parse rejects (broke main CI after #296).
      '.claude/workflows/**',
      // Same DSL, same reason: workflow-scripts/ holds worked EXAMPLES (its README —
      // "here to be read and copied from, not run"). Missing this entry is what failed
      // CI's lint step on this branch the moment the folder became tracked.
      'workflow-scripts/**',
      // A worktree is a COPY of the repo: linting it double-reports every file and
      // resurrects errors from whatever branch it holds. CLAUDE.md excludes
      // .claude/worktrees/ from scans; the lint config never did, which is why
      // `npm run check` was unrunnable locally while CI (no worktrees) passed.
      '.claude/worktrees/**',
      '.venv/**',
      '**/static/**',
      '**/*.min.js',
      'apps/desktop/build/**',
      // The VitePress docs site: a standalone package with no @varic/ui and no React, so no
      // rule here applies to it. Named so it is ignored on purpose rather than walked with
      // zero rules; its own `tsc` and `vitepress build` (CI frontend job) are its gates.
      'apps/docs/**',
      // Cage Stage-2 gate fixtures are throwaway sample repos (some carry JSX in bare .js,
      // postinstall scripts, etc.) exercised only by the boot-box harness — not app source.
      'services/backend/devtools/cage/fixtures/**',
      // The e2e engine and Varic's specs: no @varic/ui, no React, so no rule here applies.
      // Named so they are ignored on purpose; their gates are `tsc` (npm run typecheck) and
      // the engine's vitest suite plus the e2e smoke itself (preflight).
      'packages/e2e-engine/**',
      'e2e/**',
    ],
  },
  {
    files: [
      'apps/frontend/src/**/*.{ts,tsx}',
      'apps/control-panel/src/**/*.{ts,tsx}',
      'packages/ui/src/**/*.{ts,tsx}',
    ],
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    languageOptions: {
      globals: { ...globals.browser, ...globals.node },
      parserOptions: { ecmaFeatures: { jsx: true } },
    },
    plugins: { react },
    settings: { react: { version: 'detect' } },
    rules: {
      // Keep enforcement focused: silence general lint noise, surface only the DS bans.
      '@typescript-eslint/no-unused-vars': 'off',
      '@typescript-eslint/no-explicit-any': 'off',
      '@typescript-eslint/no-empty-object-type': 'off',
      '@typescript-eslint/ban-ts-comment': 'off',
      '@typescript-eslint/no-non-null-assertion': 'off',
      'no-empty': 'off',
      'no-undef': 'off',
      'no-unused-expressions': 'off',
      '@typescript-eslint/no-unused-expressions': 'off',
      'no-constant-binary-expression': 'off',
      'no-useless-escape': 'off',
      'no-control-regex': 'off',
      // A bare `stop` that meant a local callback compiled against `window.stop()` and
      // shipped a Stop button that aborted the page's own requests (#770). These are the
      // browser globals whose names read like ordinary locals; reach them as `window.x`.
      'no-restricted-globals': ['error', ...confusingGlobals.map(name => ({
        name,
        message: `Bare \`${name}\` is the browser's window.${name}, not a local. Name the local you meant, or write window.${name}.`,
      }))],
    },
  },
  // App globs get the design-system bans at WARN.
  {
    files: ['apps/frontend/src/**/*.{ts,tsx}', 'apps/control-panel/src/**/*.{ts,tsx}'],
    rules: appRules,
  },
  // The axios boundary, on top of the design-system bans. Scoped to apps/frontend — it is the
  // only app with a src/services/ — and carved out for that directory itself.
  //
  // `no-restricted-imports` is restated WHOLE on purpose: flat config REPLACES a rule's options
  // rather than merging them, so a block naming only `patterns` here would silently switch the
  // @chakra-ui/@emotion/lucide bans off across the whole app.
  {
    files: ['apps/frontend/src/**/*.{ts,tsx}'],
    ignores: ['apps/frontend/src/services/**'],
    rules: {
      'no-restricted-imports': ['error', { ...bannedImports, patterns: axiosBoundary }],
    },
  },
  // apps/extension: linted, but with its OWN narrow block and NONE of the design-system
  // bans. It is a standalone MV3 package that imports no @varic/ui — `no-restricted-imports`
  // on @chakra-ui/react is irrelevant to it, and `react/forbid-elements` is actively wrong
  // for an injected overlay that must own its own raw DOM. The alternative was adding it to
  // `ignores`, which is what `eslint .` would effectively do by default: walk the files and
  // enable zero rules. Unlinted AND untypechecked is a real regression against the
  // strict-everywhere rule, so it is scoped in rather than ignored out. Its dist/ output is
  // already covered by the '**/dist/**' ignore above.
  {
    files: ['apps/extension/src/**/*.{ts,js}'],
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    languageOptions: { globals: { ...globals.browser } },
    rules: {
      // Same posture as the app scope: unused-symbol enforcement comes from tsc, not lint.
      '@typescript-eslint/no-unused-vars': 'off',
      '@typescript-eslint/no-explicit-any': 'off',
      'no-undef': 'off',
    },
  },
  // The token boundary, second lock. src/tooling/bundleGuard.js checks the emitted bundle
  // for src/background/ MODULES — so it cannot see a content-script module that inlines the
  // storage key as a string literal and calls chrome.storage.session.get itself. That module
  // imports nothing privileged and passes the guard. The only thing stopping it reading the
  // token is that chrome.storage.session defaults to TRUSTED_CONTEXTS_ONLY (now also stated
  // explicitly in serviceWorker.ts) — a default is not an assertion. Content scripts have no
  // legitimate reason to touch chrome.storage at all: everything they need comes back over
  // chrome.runtime messages.
  {
    files: ['apps/extension/src/content/**/*.{ts,js}'],
    rules: {
      'no-restricted-properties': [
        'error',
        {
          object: 'chrome',
          property: 'storage',
          message:
            'Content scripts share a DOM with the customer page and must hold no extension state. Ask the service worker over chrome.runtime.sendMessage.',
        },
      ],
    },
  },
  // The one file the @uiw bans point AT: <MarkdownEditor> is the wrapper that drives
  // data-color-mode, so it is the only legal importer of the raw editor. Everything else
  // in the ban list still applies to it.
  {
    files: ['apps/frontend/src/design-system/components/MarkdownEditor.tsx'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          paths: bannedImports.paths.filter((p) => !p.name.startsWith('@uiw/')),
          // Restated: this block replaces the rule, and dropping it would leave one file
          // in apps/frontend/src able to import the axios instance.
          patterns: axiosBoundary,
        },
      ],
    },
  },
  // Carve-out: @varic/ui IS the Chakra wrapper — enforcement off there.
  // The two app design-system/ trees are NOT carved out any more: the shims re-export
  // @varic/ui only (no @chakra-ui/react left in apps/), so the bans hold over them like
  // any other app file. `design-system/components/` keeps a narrow carve-out below for
  // the two things that genuinely cannot obey — see there.
  {
    files: ['packages/ui/src/**/*.{ts,tsx}'],
    rules: {
      'no-restricted-imports': 'off',
      'react/forbid-dom-props': 'off',
      'react/forbid-elements': 'off',
    },
  },
)
