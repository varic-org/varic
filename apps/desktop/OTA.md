# OTA UI updates (P1 core + P2 signing)

The desktop app ships on **two independent channels**:

| Channel | Ships | Mechanism |
| --- | --- | --- |
| **Shell** | Electron binary + bundled Python server/runner | signed shell manifest → background download → **Update** installs it (`lib/shell-update.js`, `lib/shell-install.js`) |
| **OTA UI** | the web-UI bundle (`frontend/dist` — HTML/JS/CSS) | this module |

The app's backend serves the SPA from a directory (`services/backend/core/desktop_spa.py`).
OTA is therefore just **"manage which directory it serves"** — drop a bundle into a cache
and the server picks it up. Under STRICT LOCKSTEP (`lib/ota.js` header) a bundle is
installed only when its version equals the shell's, so in practice this channel repairs a
stale cache rather than delivering new UI: a UI change ships as a `.dmg`.

## How it works

- `lib/ota.js` is Electron-free, dependency-light, fully unit-tested. All side
  effects (`fetch`, `fs`, tar extraction) are injected, so tests need no network
  or real tar.
- The shell hands the server the OTA cache dir as `VARIC_UI_CACHE_DIR`, and which shell
  it is as `VARIC_SHELL_VERSION` / `VARIC_SHELL_CONTRACT` (`lib/backend/launch.js`).
- The server resolves the dir to serve **per request** (`desktop_spa.py`): it re-reads
  `<cacheDir>/active.json` off disk (fallback chain: active bundle → `VARIC_FRONTEND_DIST`
  → the bundled baseline). Because it re-reads the pointer, a bundle installed **after**
  boot is served on the next full-page load — no restart needed.
- In the background (non-blocking), after a start that got through, `lib/updates.js` calls `ota.checkAndDownload(...)` to
  fetch a newer compatible bundle into the cache. **Same-session apply:** when the
  download lands, `main.js` pushes `ui-update-ready` to the renderer, which shows a
  one-click **Reload** banner (`UpdateBanner`); clicking it does a `location.reload()`
  that re-hits `GET /` and serves the new bundle in the SAME session. The user is
  never told to quit and relaunch for a UI-only release. (The **shell** channel applies
  when the user presses **Update**, which restarts the app — only the UI channel is
  same-session.)

Cache lives under `app.getPath('userData')/ui`:

```
ui/active.json     -> { "version": "2026.06.22" }   (atomic pointer)
ui/ui/<version>/   -> extracted bundle (index.html, assets, ...)
ui/tmp/            -> download + extract staging (never served)
```

## Manifest format

```json
{
  "ui_version": "2026.06.22",
  "contract_version": 1,
  "url": "https://.../ui-2026.06.22.tar.gz",
  "sha256": "<hex sha256 of the tarball>",
  "sig": "<base64 Ed25519 signature of the canonical payload>"
}
```

- `ui_version` — dotted numeric, compared segment-by-segment.
- `contract_version` — the shell contract this bundle expects.
- `url` — tarball of the built `frontend/dist`.
- `sha256` — integrity check; a mismatch rejects the install.
- `sig` — **authenticity** (P2). Ed25519 signature over the canonical payload
  (below), verified against a pinned public key BEFORE anything else is trusted.

### The signed payload (canonical — both sides must agree)

The signature covers exactly this string (`signedPayload()` in `lib/ota.js`):

```
`${ui_version}\n${contract_version}\n${sha256}`
```

Three fields, newline-joined, no trailing newline. The release signer
(`scripts/release-ui.mjs`) imports `signedPayload` from `lib/ota.js` so the
signer and verifier can never drift — a round-trip test asserts byte-equality.
`url` is NOT signed: it's authenticated transitively, since the signed `sha256`
pins which tarball is acceptable regardless of where `url` points.

## The contract_version gate (why it exists)

The shell holds `SHELL_CONTRACT_VERSION` (`main.js`), and `infra/scripts/release-ui.mjs`
writes the same number into every manifest it signs. A UI bundle is installed only if
`manifest.contract_version <= SHELL_CONTRACT_VERSION`: a UI built for a newer shell must
never land on an older one.

The number has no twin in the Python. The server ships inside the same `.dmg` as the shell,
built from the same commit, and strict version lockstep already refuses every bundle that
is not this shell's own — the contract gate is defence in depth for a manifest that names
the right version and the wrong contract.

## Eligibility (all gates must pass, in order)

0. **Signature (FIRST trust gate)**: `sig` is a valid Ed25519 signature of the
   canonical payload under the pinned public key. Missing/garbage/wrong-key →
   `{updated:false, reason:'bad signature'}`, nothing downloaded. This runs before
   contract/staleness/sha because a forged manifest controls every other field.
1. **Contract**: `contract_version <= SHELL_CONTRACT_VERSION`.
2. **Staleness**: `ui_version` strictly newer than the baseline, where baseline =
   the newer of the shipped `SHELL_UI_VERSION` and the active cached version.
3. **Integrity (sha256)**: the downloaded tarball hashes to `manifest.sha256`.

On any failure (network, bad JSON, sha mismatch, contract too new, extract failure)
the function returns `{updated:false, reason}` — it never throws and never corrupts
the active pointer. The previous version is kept until the new one is fully installed;
old versions are pruned to the active one plus the newest two.

## The switch: `VARIC_UI_MANIFEST_URL`

- **Unset (default, from source):** no network check fires. A bundle already in the cache
  is still served by the server. A packaged build uses its lane's feed.
- **Set:** the background check runs against that manifest URL each launch.

## Extraction

The default extractor shells out to the system `tar -xzf` (present on macOS, Linux,
and Windows 10+), keeping the module dependency-free. Tests inject a fake extractor.

## P2: signing + the release tool (IMPLEMENTED)

OTA ships **executable code** (JS). A sha256 only proves tarball==manifest; it
does NOT prove the manifest is authentic. P2 closes that hole with an **Ed25519
signature** (Node built-in `crypto`, no new deps) over the canonical payload,
verified against a **pinned public key** committed at `desktop/ui-signing-pub.pem`
(SPKI PEM). The verifier (`verifyManifestSig` in `lib/ota.js`) is the FIRST gate
in `checkAndDownload`.

### Generate the signing key (one-time)

```sh
node scripts/release-ui.mjs genkey          # refuses to overwrite an existing key
node scripts/release-ui.mjs genkey --force  # rotate (see rotation note below)
```

- Writes the **private key** to `~/.varic-release/ui-signing-key.pem`, mode
  `0600` (override path with `VARIC_RELEASE_KEY`). It is **gitignored** and is
  **never** printed to stdout.
- Writes/refreshes the **public key** to `desktop/ui-signing-pub.pem` — **commit
  this**. It is pinned into the packaged app (listed in `package.json` `build.files`).
- Prints only the public key + the private-key file location.

**Private-key handling:** keep it secret. Store it as a CI secret (or on the
release machine only). NEVER commit it, NEVER paste it. Whoever holds it can sign
UI updates for every installed app.

### Cut a release

```sh
node scripts/release-ui.mjs release            # version from desktop/package.json
node scripts/release-ui.mjs release 2026.06.22 # explicit version
```

Steps: `vite build` in `frontend/` → tar `frontend/dist` into
`dist-releases/ui-<version>.tar.gz` → sha256 → sign the canonical payload with the
private key → write `dist-releases/ui-manifest.json` (with `sig`). `dist-releases/`
is gitignored.

### Upload to the host

If these env vars are set, `release` rsyncs the tarball + manifest up:

| Env var | Meaning | Default |
| --- | --- | --- |
| `VARIC_RELEASE_HOST` | ssh host (e.g. `deploy@your-host.example.com`) | — (no upload) |
| `VARIC_RELEASE_DIR` | remote dir, e.g. `/srv/varic/desktop-releases` | — |
| `VARIC_RELEASE_BASE_URL` | where the tarball is served (sets manifest `url`) | — (required; no default names a deployment) |
| `VARIC_RELEASE_KEY` | private-key path | `~/.varic-release/ui-signing-key.pem` |

If no host is configured, `release` just produces the local artifacts and prints
the next steps. Upload is `rsync` over ssh — no new deps.

### How the app finds the manifest

Packaged builds read their manifest URL from the lane baked at build time
(`lib/environments.js`, derived from `VARIC_LANE_<LANE>_OTA_BASE`); no hostname is a
constant in the code. `VARIC_UI_MANIFEST_URL` still overrides. In **dev** (`npm run dev`, `app.isPackaged === false`) the default
is NOT applied — auto-OTA stays inert unless you set the env explicitly. Safe by
default both ways.

### Key rotation

The public key is **pinned in the shipped app**. Rotating the signing key
(`genkey --force`) changes `desktop/ui-signing-pub.pem`, so **already-installed
apps will reject manifests signed by the new key** until they get a shell release
carrying the new pinned pubkey. Rotation therefore requires a shell update — plan
it like a breaking change, not a hot-swap.
