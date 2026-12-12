import { mkdirSync, readFileSync, rmSync, cpSync, writeFileSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import * as esbuild from 'esbuild'
import { formatLeaks, privilegedLeaks } from './src/tooling/bundleGuard.js'
import { resolveEnvironment } from './environments.mjs'

const root = dirname(fileURLToPath(import.meta.url))
const out = join(root, 'dist')

const CONTENT_ENTRY = 'src/content/contentScript.ts'
const PANEL_ENTRY = 'src/panel/panel.ts'
const WORKER_ENTRY = 'src/background/serviceWorker.ts'

// Emitted file (as the manifest names it) -> the entry point it is built from. This map is
// what lets the token guard's input be DERIVED from manifest.json rather than restated: the
// manifest is the only thing that decides what Chrome injects into a page, so a hand-kept
// second list of page-injected entries is a list that can silently disagree with it. Add a
// second content script to the manifest without adding it here and the build stops, instead
// of shipping a bundle nothing guards.
const BUNDLES = {
  'background/serviceWorker.js': { entry: WORKER_ENTRY, format: 'esm' },
  'content/contentScript.js': { entry: CONTENT_ENTRY, format: 'iife' },
  'panel/panel.js': { entry: PANEL_ENTRY, format: 'esm' },
}

const manifest = JSON.parse(readFileSync(join(root, 'manifest.json'), 'utf8'))

// WHICH KIND OF BUILD. One symbol, and it names no server — see environments.mjs: no build
// points anywhere; a fresh install asks for the designer's Varic server (R730).
//
//   npm run build                         -> production (the default FAILS CLOSED: a build
//                                            that forgot to say is the one customers get)
//   VARIC_ENV=local npm run build         -> development: label LOCAL, loopback servers allowed
//   VARIC_ENV=uat npm run build           -> label UAT
//
// An unknown lane THROWS rather than falling back.
const LANE = process.env.VARIC_ENV || 'production'
const env = resolveEnvironment(LANE)

// The per-URL build knobs are GONE, and a build that still sets one stops rather than
// ignoring it: someone expecting an extension pointed at their stack would otherwise get one
// pointed nowhere and not know why. Choose the server in the panel instead.
for (const gone of ['VARIC_API_BASE', 'VARIC_APP_BASE']) {
  if ((process.env[gone] ?? '') !== '') {
    console.error(`${gone} is gone: no build points at a server any more (R730). Build with VARIC_ENV=local and choose the server in the panel.`)
    process.exit(1)
  }
}

// TEST-ONLY EXTRA ORIGINS. `captureVisibleTab` needs `activeTab` — granted by a real
// toolbar click — or a host permission for the tab's URL. Playwright cannot click the
// toolbar, so without this the whole screenshot path is unautomatable: the crop silently
// comes back unavailable and every assertion downstream of it is vacuous.
//
// Refused on any production build, and never in the committed manifest.
const EXTRA = (process.env.VARIC_EXTRA_ORIGINS ?? '')
  .split(',').map((o) => o.trim()).filter((o) => o !== '')
if (EXTRA.length > 0 && LANE === 'production') {
  console.error('VARIC_EXTRA_ORIGINS is test-only and cannot be combined with the production lane.')
  process.exit(1)
}
// ANY VARIC SERVER (R730), granted at install so choosing one never stops on Chrome's
// "Allow access?" prompt. Asking per server needs a host permission the worker can fetch with:
// the content script's all-sites match does NOT count (`permissions.contains()` stays false —
// seen on Chrome 156 against uat), so each switch opened a dialog. Granting https up front adds
// no install warning: the all-sites content script already earns "all your data on all
// websites". If injection is ever narrowed to on-demand, revisit this — the grant is the wide
// part then. Development builds may also choose a loopback server.
const ANY_SERVER = LANE === 'production'
  ? ['https://*/*']
  : ['https://*/*', 'http://localhost/*', 'http://127.0.0.1/*']
manifest.host_permissions = [...new Set([...ANY_SERVER, ...EXTRA])]
const isDevBuild = LANE !== 'production'
if (isDevBuild) manifest.name = `${manifest.name}${env.label ? ` (${env.label.toLowerCase()})` : ' (dev)'}`


// Anything loaded into the customer's document. The token guard runs against exactly these.
const PAGE_INJECTED = (manifest.content_scripts ?? []).flatMap((cs) =>
  (cs.js ?? []).map((file) => {
    const bundle = BUNDLES[file]
    if (bundle === undefined) {
      console.error(
        `manifest.json injects ${file} into every page but build.mjs does not build it. ` +
          'Add it to BUNDLES (and to the esbuild calls below) — an unbuilt content script ' +
          'is one the token boundary guard cannot check.',
      )
      process.exit(1)
    }
    return bundle.entry
  }),
)

// EVERY BUNDLE THAT HOLDS NO CREDENTIAL, which is more than the ones injected into the page.
// The guard ran against PAGE_INJECTED alone, so the PANEL — which is equally unprivileged,
// and which `src/lanes.ts` explicitly says "must not import from src/background: that is
// where the credential lives" — was never checked. It was importing
// `background/tabSessions` the whole time. That import was harmless (it reached only
// chrome.storage.session) and that is precisely the problem: the point of a structural
// control is that safety stops being re-argued per import. The session store now lives at
// `src/tabSessionStore.ts` and the panel is checked like everything else.
const UNPRIVILEGED = [...PAGE_INJECTED, PANEL_ENTRY]

const clientVersion = readFileSync(join(root, 'src/clientVersion.ts'), 'utf8').match(
  /CLIENT_VERSION = '([^']+)'/,
)?.[1]
if (clientVersion !== manifest.version) {
  console.error(
    `manifest.json version ${manifest.version} != CLIENT_VERSION ${clientVersion}. ` +
      'schema.client is the packet\'s only record of which build produced it; a drifted ' +
      'one makes per-build workarounds impossible.',
  )
  process.exit(1)
}

rmSync(out, { recursive: true, force: true })
mkdirSync(out, { recursive: true })

const common = {
  bundle: true,
  minify: process.env.NODE_ENV === 'production',
  // ALWAYS on, independently of `minify`. Dead-branch elimination is part of esbuild's
  // minifier, so without this a default (unminified) build kept the whole __VARIC_DEV__
  // block — inert, but present in bytes. A control that only holds in one build mode is
  // not a control; devField.test.ts asserts the bytes in the mode people actually run.
  minifySyntax: true,
  sourcemap: true,
  target: 'chrome116',
  metafile: true,
  // Baked at build time so the shipped bundle carries no branching on a runtime env var.
  define: {
    // Literal false in a production build, so esbuild strips the dev token field and its
    // markup entirely — the affordance cannot ship even by accident.
    __VARIC_DEV__: JSON.stringify(isDevBuild),
    // The lane's human label, shown in the panel header beside the version. Empty on
    // production by design (customers see no environment chip); 'UAT'/'LOCAL' elsewhere.
    // A tester's bug report is unplaceable without it — a zip loaded unpacked carries no
    // store version and no update channel to infer the build from.
    __VARIC_LANE__: JSON.stringify(env.label),
  },
  absWorkingDir: root,
  logLevel: 'info',
}

// MV3: the service worker is a module, content scripts are NOT — a content script declared
// in the manifest is loaded as a classic script, so it must be a self-contained IIFE.
const [worker, content, panel] = await Promise.all([
  esbuild.build({ ...common, entryPoints: [WORKER_ENTRY], format: 'esm', outfile: 'dist/background/serviceWorker.js' }),
  esbuild.build({ ...common, entryPoints: [CONTENT_ENTRY], format: 'iife', outfile: 'dist/content/contentScript.js' }),
  esbuild.build({ ...common, entryPoints: [PANEL_ENTRY], format: 'esm', outfile: 'dist/panel/panel.js' }),
])

let leaks
try {
  leaks = privilegedLeaks(
    { outputs: { ...worker.metafile.outputs, ...content.metafile.outputs, ...panel.metafile.outputs } },
    UNPRIVILEGED,
  )
} catch (err) {
  // A guard that could not run is a red build, never a quiet one — see bundleGuard.js.
  console.error('TOKEN BOUNDARY GUARD FAILED: ' + err.message)
  process.exit(1)
}
if (leaks.length > 0) {
  console.error('TOKEN BOUNDARY VIOLATION:\n' + formatLeaks(leaks))
  process.exit(1)
}

writeFileSync(join(out, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n')
cpSync(join(root, 'src/panel/panel.html'), join(out, 'panel/panel.html'))
// What an organisation may set through Chrome policy (the server, R730). The manifest names it.
cpSync(join(root, 'managed_schema.json'), join(out, 'managed_schema.json'))
// THE ICONS, which the manifest names and esbuild knows nothing about. Copied rather than
// generated here: they are rendered from the brand vector by
// `infra/scripts/gen_extension_icons.py` and committed, so a build needs no rasteriser and
// `--check` on that script is what keeps them honest. A manifest naming a file that is not
// in `dist/` installs as a grey puzzle piece and Chrome says nothing about it.
cpSync(join(root, 'icons'), join(out, 'icons'), { recursive: true })
writeFileSync(join(out, 'build-meta.json'), JSON.stringify({ version: manifest.version, lane: LANE }, null, 2))

console.log(`built ${manifest.name} ${manifest.version} -> dist/  (lane: ${LANE}, no server: chosen in the panel)`)

// --zip: the server's test build. A tester installs it with Load unpacked from an unzipped
// folder, so its filename is the only label anyone will read. (Not the Chrome Web Store
// upload: the store wants manifest.json at the zip's root, built as in full-deploy.md.) Lane and version are both in
// the name on purpose: a build pointed at the wrong backend looks identical once unzipped.
if (process.argv.includes('--zip')) {
  const lane = (env.label || 'production').toLowerCase()
  const name = `varic-extension-${lane}-${manifest.version}.zip`
  const zipPath = join(root, name)
  rmSync(zipPath, { force: true })
  // -r from `dist`'s parent with a relative path, so the archive contains `dist/…` and
  // unzipping gives a folder to point Load unpacked at rather than loose files.
  execFileSync('zip', ['-qr', zipPath, 'dist'], { cwd: root, stdio: 'inherit' })
  console.log(`packaged -> ${name}`)
}
