---
status: live
summary: The local development loop past the README's one screen — the ops console and runner in detail, what apps/desktop/dev.sh does and why, which hosted server a build talks to (lanes), running two checkouts side by side, and every configuration value a deployment sets.
---

# Local development, in detail

The README's [Local dev](../README.md#local-dev) section is the one screen you need to start.
This is everything behind it: background when something behaves oddly, and the reference when you
change how the app is launched or configured. Nothing here is a required step.

Maintainers working in the private repository with Claude Code have `/setup` (does the README's
first-time setup end to end, including the traps a cold machine hits) and `/run-full` (starts or
stops the stack, the desktop app, the ops console and a runner together). They do the same things
as the commands below.

## 1. The web stack

```bash
docker compose up -d        # start; `docker compose up --build` after a dependency change
docker compose stop         # stop; `start` brings it back, `down` also removes the containers
```

Git checks out shell scripts and `infra/scripts/cli_versions.env` with LF on every platform.
If an older Windows checkout still has CRLF and the backend build fails at `vendor-clis`,
save any local edits, then refresh those files with `git checkout-index --force -- infra/scripts/cli_versions.env` and rebuild.

The dev stack is `restart: unless-stopped`: a container that crashes is restarted, one you stopped
deliberately stays down across Docker Desktop restarts and reboots. (`docker-compose.prod.yml`
keeps `always` — a server should recover unconditionally.)

> **If `docker` is "command not found" while Docker Desktop is plainly installed**, its
> `/usr/local/bin/docker` symlink is dangling — it points at the copy Docker was first run from, so
> running it once from a mounted DMG breaks it the moment the image is ejected. The binary itself is
> fine: `ln -sf /Applications/Docker.app/Contents/Resources/bin/docker ~/.local/bin/docker` repairs
> it without sudo. Worth knowing because `docker info` then fails in a way that reads exactly like a
> daemon that is down.

**The ops console** (the fleet view — runners, runs, job logs; `control.<your domain>` on a server):

```bash
npm run dev -w apps/control-panel      # http://localhost:5273
```

It is staff-only, so sign in with an account that has `is_staff`. If every panel reads as empty or
errors, check `/ops/runners` through **:5273** rather than the page: `401` is Django refusing an
unauthenticated call and means the proxy works; a `200` full of HTML means it does not.

## 2. A runner

```bash
bash infra/scripts/local_runner.sh --check    # what is missing; starts nothing
bash infra/scripts/local_runner.sh            # mint a token for the newest cloud project, run it
```

A **cloud** project created in the desktop app is created, credentialed and visible — and nothing
executes it until a runner polls. On a server its tickets run on its workspace's box, and no box
is pointed at your machine, so no job is ever claimed. This script closes that gap locally. It
never invents a credential: it uses what the project already has and asks for
`VARIC_LOCAL_GITHUB_TOKEN` / `VARIC_LOCAL_ANTHROPIC_KEY` only for what is genuinely absent.

A process rather than a compose service, on purpose: a server runs the runner as a systemd unit
on a host, and `services/runner` must not import the other services. **Local** projects need none
of this — the desktop app supervises their runner itself.

## 3. The desktop app

`bash apps/desktop/dev.sh` is **the** command — not `npm run dev`, not `electron .`. `dev.sh`
creates/validates the backend's Python venv (`~/.varic-backend-venv`, or `$VARIC_BACKEND_VENV`;
Python 3.12+, `services/backend/requirements-desktop.txt`), exports `VARIC_BACKEND_PYTHON` (the
Electron shell starts the backend with it) and `VARIC_PYTHON` (the runners), rebuilds
`apps/frontend/dist` whenever it is missing **or stale** — any tracked source newer than the bundle —
and stages the pinned `claude`/`codex` CLIs into `apps/desktop/build/claude-cli/bin` and `pi` into
`apps/desktop/build/pi-cli`. Skipping it opens a window that then fails in a way that looks
unrelated to the missing setup.

The app starts its own backend: `services/backend` on its **desktop profile** — one SQLite file,
no Docker, no Postgres, no Redis. It opens on the varic sign-in, against the compose stack (the
`local` lane, its front door on `localhost:5175`), which is also where its **cloud** projects live —
so `dev.sh` starts the stack when it is not answering (`VARIC_DEV_NO_STACK=1` skips that). Once you
have signed in, local projects still open with the stack down.

**You do not install the CLIs yourself.** They are the same binaries, at the same pinned versions,
that `electron-builder` bundles into a release, staged by the same `scripts/bundle-*.sh`. A dev run
therefore drives what a user gets, rather than whatever happens to be on your PATH — which used
to mean `spawn codex ENOENT` on the ChatGPT harness for anyone who had never installed Codex, and a
different `claude` than the one shipped for everyone who had. Staging is one-time and prints what it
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
  host. To use a deployed lane instead, `VARIC_ENV=<lane> bash apps/desktop/dev.sh` — you'll need
  an account there and the lane's hosts in `apps/desktop/.env`.
- The backend is launched as `python -m runner.tether gunicorn -c config/gunicorn_desktop.py
  config.wsgi`; the database is `varic.sqlite3` in the data folder.

**`dev.sh` clears `ELECTRON_RUN_AS_NODE` for you.** Every terminal inside VS Code exports it, and
Electron then runs `main.js` as plain Node: `require('electron').app` is undefined and the app dies
on `Cannot read properties of undefined (reading 'getVersion')` — a trace that points at our source
and says nothing about the cause. You no longer have to prefix the command, though
`env -u ELECTRON_RUN_AS_NODE` remains harmless.

**`apps/desktop/.env` does not decide the lane either.** That file exists so `release.sh` can bake
a backend into a `.dmg`, and it sets the release lane for that purpose. Sourcing it used to import
that choice into dev runs, so a machine set up to cut releases could not run dev at all. The lane is
now yours: nothing set means `local`, and `VARIC_ENV=<lane> bash apps/desktop/dev.sh` opts out.

## 4. Which hosted server a build talks to

One symbol picks a whole row — see [`apps/desktop/lib/environments.js`](../apps/desktop/lib/environments.js).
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

## 5. Running two checkouts at once

Each checkout is already its own compose project — the project name is the directory basename — so
a second clone or a git worktree gets its own containers and **its own volumes**, and a migration
in one never reaches another. Only the host ports and the desktop app's profile are shared. To
claim a set, give the second checkout its own `.env` with every `VARIC_*_PORT` moved by one offset
(offset 10 is Postgres 5444, backend 8011, browser app 5184 — the README's table is offset 0),
rewrite `CORS_ALLOWED_ORIGINS`/`CSRF_TRUSTED_ORIGINS` to match (leave them and the browser blocks
the login POST, which reads as a CSRF bug rather than a port bug), and give its desktop app its own
profile with `VARIC_DEV_DATA_SUFFIX` and its own runner scratch paths with `VARIC_TAG`. Maintainers
have `infra/scripts/worktree_env.sh` in the private repository, which does exactly that and moves
a worktree to the next free offset when its ports are taken.

Two things to expect: a second checkout's **database is empty**, so sign up again in that stack;
and a fresh worktree has **no `.env`** until you make one, because `.env` is gitignored and
`git worktree add` does not bring it.

## Configuration

`.env` is gitignored, so a fresh clone has none — start with `cp .env.example .env`, which carries
working local defaults except `CREDENTIAL_ENCRYPTION_KEY`, deliberately empty — generate one as in
the README's first-time setup.

**A deployment starts from `.env.prod.example`, not this file** — and on a server you do not copy
it by hand: the installer writes `/etc/varic/varic.env` from it, domain filled in and every secret
generated ([SELF_HOSTING.md](SELF_HOSTING.md)); edit it, then `sudo varic start`. `.env.example`'s
defaults work locally *because* they are shared, which is exactly what disqualifies them from a
server; the backend refuses to start with `DJANGO_DEBUG=False` and a key that ships in this
repository. The values a deployment sets for itself:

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
EMAIL_HOST / EMAIL_PORT / EMAIL_HOST_USER / EMAIL_HOST_PASSWORD / EMAIL_USE_TLS / EMAIL_USE_SSL
                                                       (or any SMTP provider; Resend wins if both)
```

Nothing in the code names a deployment. Two addresses are build-time, not runtime: the desktop and
extension lanes read theirs from `apps/desktop/.env` (see `apps/desktop/.env.example`), and the web
build reads `VITE_CONTROL_PANEL_URL` for the "View logs" link to your ops console — unset, the link
is not rendered. Maintainers keep their own hosts, ssh aliases and public URLs in `.env.claude` at
the root of the private repository, which its ops scripts and release commands load.

Redis requires AUTH: compose passes `REDIS_PASSWORD` to `redis-server --requirepass`, and Django
DERIVES `CELERY_BROKER_URL` from it — so `REDIS_PASSWORD` is the only secret to set (keep it
alphanumeric; set `CELERY_BROKER_URL` explicitly only to override host/port/db).
