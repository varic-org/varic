# varic

varic is the shared AI workspace for your whole team: it answers from your code and data, makes changes as pull requests and runs agents for routine work, on hardware you control. You create agents for your organization's processes, chat with it about a connected codebase, work on changes in workstreams that end as pull requests, and chain steps into workflows. Any git repository can be registered as a Project; Varic scans it into the project's rulebook (starting from its `CODEBASE_RULEBOOK.md`, if it has one).

In development since 2025, open source since 2026: the history here starts at the open-source
release, not at the first line of code.

## Start here

| | |
|---|---|
| **Running your own server** | `curl -fsSL https://get.varic.ai \| sudo sh` — details in [docs/SELF_HOSTING.md](docs/SELF_HOSTING.md): server and box on one machine or two, updates, backups |
| **Using varic** | [docs.varic.ai](https://docs.varic.ai) — install on your server, the desktop app, and how each feature works |
| **New to the codebase** | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — the one design decision everything follows from, the map, and the known debt |
| **About to make a change** | [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) — setup, the gates and where each runs, where tests go |
| **Working on it day to day** | [docs/LOCAL_DEV.md](docs/LOCAL_DEV.md) — the desktop app's dev loop in detail, lanes, running two checkouts, every configuration value |
| **Conventions** | [CODEBASE_RULEBOOK.md](CODEBASE_RULEBOOK.md) — the only source of truth for "how this codebase does it" |
| **What changed in a release** | [docs/CHANGELOG.md](docs/CHANGELOG.md) — one entry per version: what it means for a server, the desktop app, the code |
| **Looking for a doc** | [docs/INDEX.md](docs/INDEX.md) — one status-tagged line per doc, so you never read every file to find context |

## Local dev

Three parts, and you only need the ones you are working on: the **web stack** (the browser app
and the server that cloud projects live on), the **desktop app** (which runs its own backend, no
Docker), and a **local box** (where a cloud project's setup, agents and rulebook scans run).

### First-time setup

```bash
# 1. Config. .env is gitignored; without it docker compose aborts on the required REDIS_PASSWORD.
cp .env.example .env
#    One value ships EMPTY on purpose (a key shared via an example file is no key):
key=$(openssl rand -base64 32 | tr '+/' '-_'); perl -pi -e "s|^CREDENTIAL_ENCRYPTION_KEY=\$|CREDENTIAL_ENCRYPTION_KEY=$key|" .env

# 2. Dependencies. The desktop app, the extension and the docs site are standalone packages.
npm ci
npm ci --prefix apps/desktop
npm ci --prefix apps/extension      # only to work on the Chrome extension
npm ci --prefix apps/docs           # only to work on the docs site
pip install -r requirements-dev.txt # ruff, pinned — the pre-commit hook needs it

# 3. The web stack. Migrations run on boot. Leave it running, or add -d.
docker compose up --build

# 4. The account you will sign in with (sign-in is by email).
docker compose exec backend python manage.py createsuperuser
```

### Running it

```bash
docker compose up -d                          # the web stack
bash apps/desktop/dev.sh                      # the desktop app — NOT `npm run dev`; starts the stack if it is down
bash infra/scripts/local_box.sh --check       # a local box for cloud projects: says what is missing, starts nothing
docker compose stop                           # when you are done (`start` brings it back)
```

- Browser app → http://localhost:5174
- Front door (what the desktop app and a local box use) → http://localhost:5175
- API docs → http://localhost:8001/api/docs

Two things that catch everyone: run `apps/desktop/dev.sh`, not a reconstructed command (it makes
the backend's Python venv, rebuilds the web UI when stale and stages the pinned agent CLIs); and
the desktop app starts **its own** backend on one SQLite file, then signs in to the compose stack,
which is where its cloud projects live. A cloud project runs nothing until a box is enrolled —
that is what `local_box.sh` is for. The rest — the ops console, what `dev.sh` does and why,
lanes, two checkouts side by side — is in [docs/LOCAL_DEV.md](docs/LOCAL_DEV.md).

### Host ports

Offset ports, so varic coexists with other projects' stacks on the same machine. Each is
overridable in `.env` (`VARIC_<NAME>_PORT`).

| Service | Host port | Usual default |
|---|---|---|
| Postgres | **5434** | 5433 |
| Redis | **6380** | 6379 |
| Backend (Django) | **8001** | 8000 |
| Browser app (Vite) | **5174** | 5173 |
| Ops console (Vite) | **5273** | 5173 |
| Front door (nginx: app + `/api` + `/box` + `/llm`) | **5175** | 80 |

## Configuration

`.env` (from `.env.example`) carries working local defaults — shared values, which is exactly
what disqualifies them from a server. **A deployment starts from `.env.prod.example`, and the
installer writes it for you** as `/etc/varic/varic.env`, domain filled in and every secret
generated ([docs/SELF_HOSTING.md](docs/SELF_HOSTING.md)). The backend refuses to start with
`DJANGO_DEBUG=False` and a key that ships in this repository. Every value a deployment sets, and
what each is for: [docs/LOCAL_DEV.md](docs/LOCAL_DEV.md#configuration).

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
