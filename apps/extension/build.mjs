import { mkdirSync, readFileSync, rmSync, cpSync, writeFileSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import * as esbuild from 'esbuild'
import { formatLeaks, privilegedLeaks } from './src/tooling/bundleGuard.js'
import { originsFor, resolveEnvironment } from './environments.mjs'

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

// WHICH ENVIRONMENT THIS BUILD TALKS TO. One symbol picks a whole row — see
// environments.mjs for why a per-URL override is the shape being avoided.
//
//   npm run build                         -> local (the docker-compose stack)
//   VARIC_ENV=uat npm run build           -> the uat lane's hosts (apps/desktop/.env)
//   VARIC_ENV=production npm run build    -> the production lane's hosts
//
// An unknown lane THROWS rather than falling back: a typo must fail the build, not quietly
// produce an extension pointed somewhere nobody intended.
// TWO WAYS TO SAY THE SAME THING, and the default FAILS CLOSED.
//
// `VARIC_ENV` names a lane. Naming a URL with `VARIC_API_BASE` also means "this is a local
// build" — the older spelling, kept because it is shorter for the common case.
//
// A build that names NEITHER is production. The original reason was the token-paste field,
// which `__VARIC_DEV__` kept out of shipped bundles; that field is gone now that sign-in is
// real, and the default still fails closed for the reason that outlives it: a build which
// forgot to say where it points must not point at a developer's laptop.
const OVERRIDE_API_RAW = (process.env.VARIC_API_BASE ?? '').replace(/\/+$/, '')
const LANE =
  process.env.VARIC_ENV || (OVERRIDE_API_RAW !== '' ? 'local' : 'production')
const env = resolveEnvironment(LANE)

// A per-URL escape hatch for a stack that is not on the standard local ports. It replaces
// BOTH urls together — never one — because a build minting tokens against one host while
// sending the human to sign in at another is the mismatched pair environments.mjs exists to
// prevent. Refused for a production build: a store artifact pointed at somebody's laptop.
const OVERRIDE_API = OVERRIDE_API_RAW
const OVERRIDE_APP = (process.env.VARIC_APP_BASE ?? '').replace(/\/+$/, '')
// Only an EXPLICIT production lane refuses an override — reaching production by default is
// what happens when nobody said anything, and nobody said anything means there is no
// override to conflict with.
if ((OVERRIDE_API || OVERRIDE_APP) && process.env.VARIC_ENV === 'production') {
  console.error('VARIC_API_BASE/VARIC_APP_BASE are local overrides and cannot be combined with the production lane.')
  process.exit(1)
}
const apiBase = OVERRIDE_API || env.apiUrl
// An API override with no APP override means the same origin serves both, which is what a
// single-port stack looks like. Stated here rather than left to whoever reads it later.
const appBase = OVERRIDE_APP || (OVERRIDE_API ? OVERRIDE_API : env.appUrl)

let origins
try {
  origins = originsFor({ apiUrl: apiBase, appUrl: appBase })
} catch {
  console.error(`VARIC_API_BASE/VARIC_APP_BASE must be URLs (want e.g. http://localhost:8001).`)
  process.exit(1)
}
// The EMITTED manifest only. The committed one stays at the LOCAL row — no deployment is
// named anywhere in this repo — and every build, including the one a Web Store reviewer
// sees, replaces it with exactly the lane's origins (plus the test-only extras below).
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
manifest.host_permissions = [...new Set([...origins, ...EXTRA])]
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
    __VARIC_API_BASE__: JSON.stringify(apiBase),
    // Literal false in a production build, so esbuild strips the dev token field and its
    // markup entirely — the affordance cannot ship even by accident.
    __VARIC_DEV__: JSON.stringify(isDevBuild),
    // Where the LOGIN PAGE is. Empty means "same origin as the API", which is what
    // production is (nginx serves the app and proxies /api/ from one server block). A split
    // local stack — Vite on one port, Django on another — must say so, or the sign-in tab
    // opens a 404 and the poll waits on it until it times out.
    __VARIC_APP_BASE__: JSON.stringify(appBase),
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
// THE ICONS, which the manifest names and esbuild knows nothing about. Copied rather than
// generated here: they are rendered from the brand vector by
// `infra/scripts/gen_extension_icons.py` and committed, so a build needs no rasteriser and
// `--check` on that script is what keeps them honest. A manifest naming a file that is not
// in `dist/` installs as a grey puzzle piece and Chrome says nothing about it.
cpSync(join(root, 'icons'), join(out, 'icons'), { recursive: true })
writeFileSync(join(out, 'build-meta.json'), JSON.stringify({ version: manifest.version, apiBase }, null, 2))

console.log(`built ${manifest.name} ${manifest.version} -> dist/  (api: ${apiBase})`)

// --zip: the shippable artifact. There is no Chrome Web Store listing, so the only way a
// tester installs this is Load unpacked from an unzipped folder — which means the ZIP IS THE
// RELEASE and its filename is the only label anyone will read. Lane and version are both in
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
