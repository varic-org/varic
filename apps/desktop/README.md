# varic Desktop

Electron shell around the app's own backend. It starts three kinds of child process on
`127.0.0.1` and shows the web UI the backend serves:

- the **server** — `services/backend` on its desktop profile (`config.settings_desktop`:
  one SQLite file, no Docker, no Redis);
- one **runner** per project on this computer (`services/runner`);
- the **box agent** that runs setup for those projects (`services/host_agent`).

One window, one project list. The page lists the hosted server's projects beside the ones
on this computer, and opening one shows the hosted server's own web UI in a view laid over
the window (`lib/cloudview.js`), with its own sign-in.

Nothing a project owns is stored by the shell: credentials are in the backend's database,
encrypted under an install secret the shell seals with the OS keychain
(`lib/backend/install-secret.js`).

## Layout

```
apps/desktop/
  main.js          Electron main — THIN. ipc registrations + Supervisor wiring.
  preload.js       contextBridge → window.varic (the only renderer surface).
  lib/             PURE logic (no Electron) — unit-tested under node --test:
    backend/       the backend: start (django.js), where it comes from (launch.js), its
                   migration, sign-in, install secret, and the runners + box agent
    supervisor.js  Child + Supervisor: start/stop, log capture, graceful shutdown
    spawnargs.js   the runner's spawn spec, and every child's PATH
    cloudview.js   the hosted server's UI in a locked-down view over the window
    ota.js, shell-update.js, updates.js   the two signed update channels (OTA.md)
    devdata.js     which data dir this run uses
  scripts/         bundle + pack hooks, and smoke_backend.js
  test/            node:test specs
  build/           electron-builder resources (build/README.md: the bundle layout)
```

## Run in dev

```bash
npm ci --prefix apps/desktop
bash apps/desktop/dev.sh
```

The app opens on the Varic sign-in (`lib/cloudgate.js`), so on the `local` lane `dev.sh`
first checks the compose stack's API and runs `docker compose up -d` when it is not answering
(waits two minutes; a deployed lane never touches Docker). It then
makes a Python 3.12 venv with `services/backend/requirements-desktop.txt`
(`~/.varic-backend-venv`, or `$VARIC_BACKEND_VENV`), builds `apps/frontend/dist` when its
sources are newer, stages the pinned agent CLIs and launches Electron. Not `npm run dev`
on its own: the app needs `VARIC_BACKEND_PYTHON`, which `dev.sh` sets.

There is no hot reload — the page must come from the backend's own origin — so a UI change
shows on the next launch.

| Variable | What it does |
| --- | --- |
| `VARIC_BACKEND_PYTHON` | The Python the server runs on (set by `dev.sh`). A packaged app ignores it and uses its own. |
| `VARIC_PYTHON` | Another Python for the runners. Defaults to the one above. |
| `VARIC_DEV_DATA_SUFFIX` | The data dir is `<userData><suffix>-backend`; default suffix `-dev`. A worktree sets its own so two apps can run at once. |
| `VARIC_ENV` | Which hosted server the app signs in to and cloud projects come from (`local`, or a lane from `apps/desktop/.env`). Default `local`. |
| `VARIC_USE_SYSTEM_CLIS=1` | Use the `claude`/`codex`/`pi` on `PATH` instead of the staged pins. |
| `VARIC_DEV_NO_STACK=1` | Do not check or start the local stack. |

## Test

```bash
cd apps/desktop
npm test                                   # node --test test/*.test.js — headless
VARIC_BACKEND_PYTHON=/path/to/venv/bin/python node scripts/smoke_backend.js
```

The smoke drives the real adapter, Supervisor, backend, box agent and runner end to end
without Electron, in a throwaway home (see the header of the file).

## Build

```bash
npm run dist:mac      # dmg
npm run dist:win      # NSIS installer (x64)
npm run dist:linux    # AppImage
```

`VARIC_ENV` must name the lane (`scripts/before-pack.js` refuses otherwise). Releases go
through `infra/scripts/release.sh` — see `BUILD_AND_RELEASE.md`.
