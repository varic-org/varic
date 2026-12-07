# Desktop build resources (electron-builder `buildResources`)

Drop the app icon here — electron-builder picks these up automatically by name:

- `icon.icns` — macOS (1024×1024 source)
- `icon.ico`  — Windows (multi-size)
- `icon.png`  — Linux AppImage, 512×512

`icon.png` (and `assets/icon.png`) are rendered from the brand vector by
`python infra/scripts/gen_desktop_icon.py` — indigo mark on a white tile, on the macOS icon grid —
then `icon.ico` by `python infra/scripts/gen_desktop_ico.py`. Do not hand-edit them.
See `packages/ui/src/assets/brand/README.md` for the full brand map.

## What else lands here at build time (gitignored)

`scripts/before-pack.js` runs the bundle scripts, which fill this folder; `package.json`'s
`build.extraResources` then copies it — and the Python code — into the app's `Resources/`:

| Built here | In the app (`Resources/…`) | What it is |
| --- | --- | --- |
| `py-runtime/` | `py-runtime/` | A relocatable CPython 3.12 with **one** resolve of `services/backend/requirements-desktop.txt` plus `playwright` and `websockets` (`scripts/bundle-python.sh`). Everything the app runs in Python runs on it. |
| `pw-browsers/` | `pw-browsers/` | The headless Chromium behind chat's PDF rendering; the server is pointed at it with `PLAYWRIGHT_BROWSERS_PATH`. |
| `claude-cli/bin/` | `claude-cli/bin/` | The pinned `claude`, `codex`. First on every child's `PATH`. |
| `pi-cli/` | `pi-cli/` | The pinned `pi` (Gemini, a model on your own server, agents) with the `rg` and `fd` it runs (`scripts/bundle-pi.sh`). |
| — | `py/<name>/` | `services/<name>/`, flattened, so `PYTHONPATH=Resources/py` is the same import root as `services/` in a checkout. Tests, `__pycache__`, and (for `backend`) `.env*`, Dockerfiles, requirements files and any SQLite file are filtered out. |
| — | `py/frontend/dist/` | The built UI, served by the backend. |

`py-runtime`, `pw-browsers` and `claude-cli/bin` are built for the machine the scripts run on
(macOS arm64, Linux x64/arm64, Windows x64), which is why a Linux app is built on Linux and a
Windows one on Windows. On Windows the interpreter is `py-runtime/python.exe` (no `bin/`) and
the CLIs are `claude.exe`, `codex.exe`, `pi.exe`.

## What the app runs

`py/backend` (Django, `config.settings_desktop`: one SQLite file,
`gunicorn -c config/gunicorn_desktop.py`), with `py/host_agent` (the local box agent,
`host_agent.main run --local`) and `py/runner`. `lib/backend/django.js` starts all three.

An installed app keeps everything in `<userData>-backend` (`lib/devdata.js`). The plain
`<userData>` dir is where builds up to 0.2.34 kept their data; it is never opened, moved or
imported.

## Upgrades and downgrades of the backend's data

Before its server starts, the app runs `manage.py desktop_migrate`
(`services/backend/core/schema_guard.py`):

- **Data from a newer app is refused, untouched.** The window shows one sentence; the
  SQLite file is not written.
- **A database about to be migrated is copied first**, to
  `varic.sqlite3.backup-<UTC time>` beside it; the newest three are kept.

`infra/scripts/e2e_desktop_upgrade.py` walks both on real files.

## Checking a bundle without building one

```bash
# The Resources/ folder exactly as extraResources lays it out — no Electron, no signing:
node apps/desktop/scripts/assemble_resources.js --out /tmp/Resources \
  --skip claude-cli/bin,pw-browsers            # the smoke supplies a stand-in `claude`
# The real adapter, Supervisor, backend, box agent and runner, run as a packaged app on it:
SMOKE_RESOURCES=/tmp/Resources node apps/desktop/scripts/smoke_backend.js
```

The smoke fails if any child's Python, code or `sys.path` entry is outside that folder.
`test/backend_packaged.test.js` holds `extraResources` to what the backend imports and to
what must never ship.

## Size

Measured 2026-10-06 (arm64, as packed — no `.pyc`): `py-runtime` is 369 MB / 13,303 files
(`site-packages` 311 MB); gzipped, 128 MB. Voice input is most of it: `onnxruntime` 76 MB, `av` 45 MB, `numpy`
22 MB, `tokenizers`/`hf_xet`/`ctranslate2`/`huggingface_hub` ~27 MB; Django is 31 MB (mostly
locale files) and `lxml` 20 MB. The speech **model** (~145 MB) is not bundled: it is fetched
into the app's data folder the first time the mic is used.
