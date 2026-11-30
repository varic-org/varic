# varic

varic is one copilot for your organization: it answers, plans, builds and ships, on hardware you control. You create agents for your organization's processes, chat with it about a connected codebase, chain steps into workflows, and queue tickets that a runner turns into pull requests. Any git repository can be registered as a Project; the runner clones it, reads its `CODEBASE_RULEBOOK.md`, and executes tickets against it autonomously.

Developed privately since 2025 and opened in 2026: the public history starts at the open-source
release, not at the first line of code.

## Start here

| | |
|---|---|
| **Running your own server** | `curl -fsSL https://get.varic.ai \| sudo sh` — details in [docs/SELF_HOSTING.md](docs/SELF_HOSTING.md): server and box on one machine or two, updates, backups |
| **Using varic** | [docs.varic.ai](https://docs.varic.ai) — install on your server, the desktop app, and how each feature works |
| **New to the codebase** | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — the one design decision everything follows from, the map, and the known debt |
| **About to make a change** | [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) — setup, the gates, the `ready` label, where tests go |
| **Conventions** | [CODEBASE_RULEBOOK.md](CODEBASE_RULEBOOK.md) — the only source of truth for "how this codebase does it" |
| **What changed in a release** | [docs/CHANGELOG.md](docs/CHANGELOG.md) — one entry per version: what it means for a server, the desktop app, the code |
| **Looking for a doc** | [docs/INDEX.md](docs/INDEX.md) — one status-tagged line per doc, so you never read every file to find context |

## Local dev

### First-time setup

Two ways to get there. **Pick one — you do not need both.**

#### Option A — `/setup` (needs Claude Code; otherwise use B)

```
/setup
```

Does everything in Option B for you: config, dependencies, the stack, the account (it asks you for
the email and password), and the workspace + project. It also handles the traps a cold setup
actually hits — host-port conflicts with your other projects, wedged image pulls, containers that
start with no network, and `ELECTRON_RUN_AS_NODE`. It finishes by verifying sign-in against the
real API, then closes the app.

When it's done, skip to [Running it](#running-it) — **none of Option B is still required.**

#### Option B — by hand

Do these once, in order. Steps 3–5 are the web stack: the browser app, and the server the
desktop app's cloud projects live on. The desktop app itself needs only steps 1 and 2 — it
starts its own backend and signs itself in.

```bash
# 1. Config. .env is gitignored, so a fresh clone has none — without it every
#    docker compose command aborts on the required REDIS_PASSWORD.
cp .env.example .env
#    One value ships EMPTY on purpose (a key shared via an example file is no key):
key=$(openssl rand -base64 32 | tr '+/' '-_'); perl -pi -e "s|^CREDENTIAL_ENCRYPTION_KEY=\$|CREDENTIAL_ENCRYPTION_KEY=$key|" .env

# 2. Dependencies (the desktop app is a standalone package — it needs its own install)
npm ci
npm ci --prefix apps/desktop
npm ci --prefix apps/extension   # the Chrome extension is standalone too
npm ci --prefix apps/docs        # so is the docs site (only needed to work on the docs)

# 3. Start the web stack. Migrations run automatically on boot.
docker compose up --build          # leave running, or add -d

# 4. Create the account you will sign in with. Sign-in authenticates by EMAIL and
#    refuses ambiguous addresses — if two accounts share one email, neither can log in.
docker compose exec backend python manage.py createsuperuser

# 5. Seed tickets from .claude/tickets/*.md into an EXISTING project — optional.
#    It creates nothing itself: make the project first (or use /setup, which does).
#    In this repo it reports "Seeded 0 tickets" — .claude/tickets/ holds only TEMPLATE.md.
docker compose exec backend python manage.py seed_devtools --project-id <id>
```

---

### Running it

Setup is done — these are the commands you use from now on. Two ways again: **pick one.**

#### Option 1 — `/run-*` (needs Claude Code; otherwise use 2)

| Command | Starts |
|---|---|
| `/run-full` | **everything**: the stack, the desktop app, the ops console, and a runner |

Each takes `restart` or `stop` as an argument:

```
/run-full stop
/run-full restart
```

`/run-full` is the only run command, and it is all-or-nothing: `stop` takes the stack down as well
as the app. It is safe to run twice — anything already in the desired state is left alone.

#### Option 2 — by hand

**The web app** (Django API + the browser UI):

```bash
docker compose up -d
```

> **If `docker` is "command not found" while Docker Desktop is plainly installed**, its
> `/usr/local/bin/docker` symlink is dangling — it points at the copy Docker was first run from, so
> running it once from a mounted DMG breaks it the moment the image is ejected. The binary itself is
> fine: `ln -sf /Applications/Docker.app/Contents/Resources/bin/docker ~/.local/bin/docker` repairs
> it without sudo. Worth knowing because `docker info` then fails in a way that reads exactly like a
> daemon that is down.

- Browser app → http://localhost:5174
- Front door (what the desktop app and a local box use) → http://localhost:5175
- API docs → http://localhost:8001/api/docs

**The desktop app:**

```bash
bash apps/desktop/dev.sh        # Ctrl-C stops the app, its backend and its runners
```

The app starts its own backend: `services/backend` on its **desktop profile** — one SQLite
file, no Docker, no Postgres, no Redis. The app opens on the Varic sign-in, against the compose
stack (the `local` lane, its front door on `localhost:5175`), which is also where its **cloud** projects live — so
`dev.sh` starts the stack when it is not answering (`VARIC_DEV_NO_STACK=1` skips that). Once you
have signed in, local projects still open with the stack down.

**The ops console** (the fleet view — runners, runs, job logs; `control.varic.ai` in production):

```bash
npm run dev -w apps/control-panel      # http://localhost:5273
```

It is staff-only, so sign in with an account that has `is_staff`. If every panel reads as empty or
errors, check `/ops/runners` through **:5273** rather than the page: `401` is Django refusing an
unauthenticated call and means the proxy works; a `200` full of HTML means it does not.

**A runner — cloud projects do not run without one:**

```bash
bash infra/scripts/local_runner.sh --check    # what is missing; starts nothing
bash infra/scripts/local_runner.sh            # mint a token for the newest cloud project, run it
```

A **cloud** project created in the desktop app is created, credentialed and visible — and nothing
executes it until a runner polls. In the cloud its tickets run on its workspace's box, and no box
is pointed at your machine, so no job is ever claimed. This script is what closes
that gap locally. It never invents a credential: it uses what the project already has and asks for
`VARIC_LOCAL_GITHUB_TOKEN` / `VARIC_LOCAL_ANTHROPIC_KEY` only for what is genuinely absent.

A process rather than a compose service, on purpose: production runs the runner as a systemd unit
on a host, and `services/runner` must not import the other services. **Local** projects need none of
this — the desktop app supervises their runner itself.

**Stopping the stack** — so it isn't burning CPU when you aren't working on varic:

```bash
docker compose stop     # `start` brings it back; `down` also removes the containers
```

The dev stack is `restart: unless-stopped`, so a container that crashes is restarted, but one you
stopped deliberately stays down across Docker Desktop restarts and reboots. (`docker-compose.prod.yml`
keeps `always` — a server should recover unconditionally.)

---

### The desktop app in detail

Background, not steps — nothing here is required to run the app. Read it when something behaves
oddly, or before you change how the app is launched.

`bash apps/desktop/dev.sh` is **the** command — not `npm run dev`, not `electron .`. `dev.sh`
creates/validates the backend's Python venv (`~/.varic-backend-venv`, or `$VARIC_BACKEND_VENV`;
Python 3.12+, `services/backend/requirements-desktop.txt`), exports `VARIC_BACKEND_PYTHON` (the
Electron shell starts the backend with it) and `VARIC_PYTHON` (the runners), rebuilds
`apps/frontend/dist` whenever it is missing **or stale** — any tracked source newer than the bundle —
and stages the pinned `claude`/`codex` CLIs into `apps/desktop/build/claude-cli/bin` and `pi` into `apps/desktop/build/pi-cli`.
Skipping it opens a window that then fails in a way that looks unrelated to the missing setup.

**You do not install the CLIs yourself.** They are the same binaries, at the same pinned versions,
that `electron-builder` bundles into a release, staged by the same `scripts/bundle-*.sh`. A dev run
therefore drives what a customer gets, rather than whatever happens to be on your PATH — which used
to mean `spawn codex ENOENT` on the ChatGPT harness for anyone who had never installed Codex, and a
different `claude` than the one we ship for everyone who had. Staging is one-time and prints what it
resolved; a failure (no network) is a warning and falls back to your PATH. `VARIC_USE_SYSTEM_CLIS=1`
opts out deliberately, for testing a newer CLI before its pin is bumped.

The staleness check matters as much as the missing one: the backend serves whatever is in
`dist` (no dev server, no HMR), so a missing-only check meant a bundle built once was served
forever — you edit a component, relaunch, and see the old one with nothing saying so.

- Dev keeps its data under its own base folder, `<Electron userData>-dev-backend` (the suffix
  is `VARIC_DEV_DATA_SUFFIX`, default `-dev`), so it never touches your installed app's
  projects, database or sealed keys. The base holds only `server.json` (which server the app
  talks to) and the single-instance lock; each server's data is in its own sibling,
  `…-dev-backend-s-<12 hex>` (the start of the SHA-256 of the server's address). To reset one
  server, quit the app and delete its `-s-` folder.
- The lane is which HOSTED server the app knows about — where cloud projects open and where
  in-app feedback goes. Default `local` (the compose stack); there is no fallback to a remote
  host. To use a deployed lane instead, `VARIC_ENV=uat bash apps/desktop/dev.sh` — you'll need
  an account there and the lane's hosts in `apps/desktop/.env`.
- The backend is launched as `python -m runner.tether gunicorn -c config/gunicorn_desktop.py
  config.wsgi`; the database is `varic.sqlite3` in the data folder.

**`dev.sh` clears `ELECTRON_RUN_AS_NODE` for you.** Every terminal inside VS Code exports it, and
Electron then runs `main.js` as plain Node: `require('electron').app` is undefined and the app dies
on `Cannot read properties of undefined (reading 'getVersion')` — a trace that points at our source
and says nothing about the cause. You no longer have to prefix the command, though
`env -u ELECTRON_RUN_AS_NODE` remains harmless.

**`apps/desktop/.env` no longer decides the lane either.** That file exists so `release.sh` can bake
a backend into a `.dmg`, and it sets `VARIC_ENV=uat` for that purpose. Sourcing it used to import
that choice into dev runs, so a machine set up to cut releases could not run dev at all. The lane is
now yours: nothing set means `local`, and `VARIC_ENV=uat bash apps/desktop/dev.sh` opts out.

### Which hosted server a build talks to

One symbol picks a whole row — see [`apps/desktop/lib/environments.js`](apps/desktop/lib/environments.js).
Each lane fixes the API host *and* the OTA feed together, so a build cannot talk to one environment
while updating itself from another.

| `VARIC_ENV` | API | OTA feed |
|---|---|---|
| `local` (dev default) | `localhost:5175` | none — dev never self-updates |
| `uat` | `$VARIC_LANE_UAT_API_URL` | `$VARIC_LANE_UAT_OTA_BASE` |
| `production` | `$VARIC_LANE_PRODUCTION_API_URL` | `$VARIC_LANE_PRODUCTION_OTA_BASE` |

The deployed lanes' hosts are **not in the code**: they come from `apps/desktop/.env` (copy
`apps/desktop/.env.example`), which the release scripts and `dev.sh` load. A build whose lane has
no host fails at build time, naming the variable, rather than shipping pointed at someone's server.

In dev, `VARIC_ENV` chooses the lane. A **packaged** build bakes its lane at build time
(`VARIC_ENV=uat npm run dist:mac`) and ignores the variable — a shipped app's backend must not be
ambient state, and a Finder launch has a stripped env anyway. Packaging with `VARIC_ENV` unset,
unknown, or `local` fails the build rather than guessing.

### Host ports

varic runs on **offset host ports** so it can coexist with other projects' stacks on the same machine:

| Service | Host port | Override | Usual default |
|---|---|---|---|
| Postgres | **5434** | `VARIC_DB_PORT` | 5433 |
| Redis | **6380** | `VARIC_REDIS_PORT` | 6379 |
| Backend (Django) | **8001** | `VARIC_BACKEND_PORT` | 8000 |
| Frontend (Vite) | **5174** | `VARIC_FRONTEND_PORT` | 5173 |
| Ops console (Vite) | **5273** | `VARIC_OPS_PORT` | 5173 |
| Front door (nginx: app + `/api` + `/box` + `/llm`; the desktop app signs in here) | **5175** | `VARIC_FRONT_PORT` | 80 |
| MySQL (`test` profile) | **3307** | `VARIC_MYSQL_PORT` | 3306 |

#### Running two checkouts at once

Each checkout is already its own compose project — the project name is the directory basename — so
a git worktree gets its own containers and **its own volumes**, and a migration in one never
reaches another. Only the host ports and the desktop app's profile were shared. To claim a set:

```bash
cd .claude/worktrees/<name>
bash infra/scripts/worktree_env.sh      # seeds .env if missing, claims a free offset
docker compose up -d
```

An offset is one number added to every port above — offset 10 is Postgres 5444, backend 8011,
frontend 5184. Offset 0 is the table above, unchanged, which is what a plain clone keeps. The
script rewrites `CORS_ALLOWED_ORIGINS`/`CSRF_TRUSTED_ORIGINS` to match (leave them and the browser
blocks the login POST, which reads as a CSRF bug rather than a port bug).

**A taken port moves a worktree, it does not stop it.** If the offset a worktree recorded is no
longer free — another stack started, or a process you do not own grabbed the port — re-running the
script moves it to the next clear offset, names what was holding the old one, and rewrites `.env`.
Two things it will not move: an offset you asked for with `--offset N`, which is refused instead so
the flag means what it says, and the main checkout, whose ports every doc and bookmark already
names — that one reports the clash and leaves the call to you.

The **desktop app** runs from each checkout too. Electron's single-instance lock is keyed on the
userData dir, so before this a second checkout's app quit on launch with no window and no
explanation; the script gives each one its own profile (`VARIC_DEV_DATA_SUFFIX`), and its own
runner scratch paths (`VARIC_TAG`). Its whole state — the backend's database, logs, sealed credentials —
follows that dir.

Two things to expect: a new worktree's **database is empty**, so sign up again in that stack; and a
worktree has **no `.env`** until the script seeds one, because `.env` is gitignored and
`git worktree add` does not bring it.

## Configuration

`.env` is gitignored, so a fresh clone has none — start with `cp .env.example .env`, which carries
working local defaults except `CREDENTIAL_ENCRYPTION_KEY`, deliberately empty — generate one as in
the quick start above.

**A deployment starts from `.env.prod.example`, not this file** — and on a server you do not copy
it by hand: the installer writes `/etc/varic/varic.env` from it, domain filled in and every secret
generated ([docs/SELF_HOSTING.md](docs/SELF_HOSTING.md)); edit it, then `sudo varic start`. `.env.example`'s defaults work locally
*because* they are shared, which is exactly what disqualifies them from a server; the backend
refuses to start with `DJANGO_DEBUG=False` and a key that ships here. The values a deployment
sets for itself:

```
VARIC_DOMAIN                                           (the one public hostname)
VARIC_DATA_DIR / VARIC_NGINX_EXTRAS                    (empty on a self-host)
VARIC_WEB_OPERATOR                                     (1 = web app works without the desktop app)
VARIC_SIGNUP                                           (invite | open)
PUBLIC_APP_URL                                         (your public origin)
VARIC_BOX_EXECUTION                                    (1 = boxes run tickets)
POSTGRES_DB / POSTGRES_USER / POSTGRES_PASSWORD
DJANGO_SECRET_KEY / DJANGO_ALLOWED_HOSTS
CREDENTIAL_ENCRYPTION_KEY                              (decrypts every stored credential)
REDIS_PASSWORD / CELERY_RESULT_BACKEND
CORS_ALLOWED_ORIGINS / CSRF_TRUSTED_ORIGINS
VARIC_GITHUB_WEBHOOK_SECRET / VARIC_SLACK_SIGNING_SECRET  (webhooks 503 until set)
GITHUB_OAUTH_REDIRECT_URI / GITHUB_OAUTH_SUCCESS_URL   (no default — your own callback)
SLACK_OAUTH_REDIRECT_URI / SLACK_OAUTH_SUCCESS_URL     (no default — your own callback)
RESEND_API_KEY / DEFAULT_FROM_EMAIL                    (optional email; both or neither)
```

Nothing in the code names a deployment. Your own hosts, ssh aliases and public URLs go in
`.env.claude` at the repo root (gitignored; keys in `.env.claude.example`), which every ops script
and the `/full-deploy`, `/release` and `/sync-feedback` commands load. Two more addresses are
build-time, not runtime:
the desktop and extension lanes read theirs from `apps/desktop/.env` (see
`apps/desktop/.env.example`), and the web build reads `VITE_CONTROL_PANEL_URL` for the
"View logs" link to your ops console — unset, the link is not rendered.

Redis requires AUTH: compose passes `REDIS_PASSWORD` to `redis-server --requirepass`,
and Django DERIVES `CELERY_BROKER_URL` from it — so `REDIS_PASSWORD` is the only
secret to set (keep it alphanumeric; set `CELERY_BROKER_URL` explicitly only to
override host/port/db).

---

## Licence

**GNU Affero General Public License v3.0 only** — [LICENSE](LICENSE). Copyright 2026 Varic.

Run it, self-host it, change it. The one obligation ordinary GPL does not have: if you modify
varic and let people use it over a network, you must offer those users the modified source
(AGPL §13). Unmodified self-hosting carries no publication duty. Code varic writes into your
repositories is yours — program output is not covered.

Contributions need the one-time [Contributor Licence Agreement](docs/CLA.md), which lets
Varic also offer varic under other terms, including commercial licences for organisations
that cannot accept the AGPL. The varic name and logo are not covered by the licence.

See also [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md),
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), and
[docs/THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md) for what varic bundles.
