---
status: live
summary: Run your own varic — one command (`curl -fsSL https://get.varic.ai | sudo sh`) installs a server from ready-made images and later updates it with rollback; a box on the same machine or a separate one; inviting teammates, backups, TLS and troubleshooting. The from-a-clone `deploy.sh` path is gone (R684); an old clone install moves once with migrate_clone.sh.
---

# Self-hosting varic

One Linux machine runs the **server** (the web app, API, database). Agents run on a **box**:
the same machine (the installer asks) or a separate VM (recommended for teams). One command
installs the server and, run again later, updates it.

```bash
curl -fsSL https://get.varic.ai | sudo sh -s -- --domain varic.example.com --email ops@example.com
```

---

## 1. What you need

| | |
|---|---|
| **Server** | amd64 or arm64, Ubuntu 22.04 / 24.04 / 26.04 (or Debian 12 / 13), root. **4 GB RAM** at least (checked), **10 GB free disk** (checked; suggested 40 GB). Ports 80 + 443 open inbound. |
| **A box on the same machine** | **30 GB free disk** in total (checked). RAM depends on the project the box runs; 8 GB in total is a starting point. Under 8 GB the installer's default is no box, and it says why; asked for anyway, it warns and goes on. |
| **A separate box VM** | Same OS choices. The size depends on the project; 4 vCPU, 8 GB RAM, 80 GB disk is a starting point, and 16 GB RAM when setup must run Docker to start the project. No inbound ports. |
| **DNS** | One A record, e.g. `varic.example.com` → the server's public IP. Not needed for a trial. |
| **An AI provider** | Any one — Anthropic, OpenAI, Google, OpenRouter, or your own endpoint (a local model counts). |
| **GitHub token** | A personal access token for the repositories varic will work on. |

Nothing is cloned or built on the server: the installer pulls the release's images **by
digest** and checks their signatures with cosign, which it installs (pinned, checksum
verified) when the host has none. A server under 6 GB RAM with no swap gets a 2 GB `/swapfile`.

---

## 2. Install

**1. Create the machine and point DNS at it.** Add your SSH key when you create it. A cloud VM
made without one (Hetzner, for one) gets a root password marked "change at first login", and
every non-interactive `ssh root@… '<command>'` fails until you log in once by hand.

**2. Run the installer** as root:

```bash
curl -fsSL https://get.varic.ai | sudo sh -s -- --domain varic.example.com --email ops@example.com
```

With no options it asks for the domain (empty = trial) and email on the terminal. It asks one
more thing:

```
Run a worker on this machine too? [Y/n]
```

Under 8 GB RAM the prompt reads `[y/N]` with the reason; answering yes still installs the box, with a warning that jobs may run out of memory. Without a terminal
(cloud-init, CI) a box is installed when there is room, unless `--no-worker`. Add one later with
`sudo varic worker add`.

| Option | |
|---|---|
| `--domain` | The hostname from your A record. |
| `--email` | Let's Encrypt contact, and the first admin unless `--admin-email` is given. |
| `--admin-email` | A different address for the first admin. |
| `--workspace-name NAME` | The first workspace's name. Asked for when the installer asks for the domain; default `<email local part>'s workspace`. A re-run never renames an existing workspace. |
| `--skip-dns-check` | Continue when the domain does not resolve to this host (NAT, a proxy in front). |
| `--trial` / `--ip X` | Plain HTTP on this server's IP, no domain (below). |
| `--worker` / `--no-worker` | Run a box (a worker) on this machine too, or not, without asking. |
| `--registry-token-file F` | Only for a **private copy** of the images (your own mirror). The public `ghcr.io/varic-org` images need no token. From a root-only file (`install -m 600`); if a pull is refused and no token was given, the installer asks for one at a hidden prompt. It goes to `docker login` on stdin into a throwaway Docker config that is removed before anything else runs; root's own login is never touched. |
| `--images-from DIR` | `docker load` every `*.tar` / `*.tar.gz` in `DIR` first (an air-gapped server). Every image the stack runs is pinned, `postgres` and `redis` too, so an offline server needs all five archives. An image that lost its registry digest in `docker save` is accepted only when its image id and its layers are exactly the pinned ones for this architecture. Loaded images skip signature verification, with a warning. |

It ends with:

```
  varic 0.2.48 is up: https://varic.example.com
  Sign in as: ops@example.com
  Password:   <generated>
```

The password is shown **once**. Store it.

**3. Sign in** at `https://<domain>` and create a project for a repository.

**4. Add an AI provider and the GitHub token** from the project's *Get this project running*
checklist (it opens the project's **Settings → AI**). Any provider works. To share one across
every project, add it once in **Settings → AI providers**. Keys are stored encrypted; the
server's own environment never supplies one.

**5. A box.** If you said yes, this machine is already one (Settings → All boxes). Otherwise copy
the checklist's *Connect a server* command and run it on the box VM:

```bash
curl -fsSL https://varic.example.com/box/install.sh | sudo sh -s -- --token vbx_...
```

**6. Start a workstream** → setup runs on the box, then the agent makes the change and opens a pull request.

### What is where

| Path | |
|---|---|
| `/etc/varic/varic.env` | The configuration (mode 0600): domain, generated secrets. Written once, never regenerated — it holds the key that decrypts every stored credential. |
| `/opt/varic/releases/<version>/` | One release: the compose file pinned to image digests, the nginx and selfhost scripts, the `varic` CLI. Copied out of the release's web image. |
| `/opt/varic/current`, `/opt/varic/previous` | The running release and the one before it. |
| `/var/lib/varic/` | Data (box bundles, desktop downloads, site roots) and `backups/`. |
| `/usr/local/bin/varic` | The CLI, always the current release's. |

```
varic status | version | update | rollback | start | worker add | logs [-f] [service] | backup | restore-backup FILE | set-domain | admin-reset EMAIL | uninstall | help
```

### From a clone (retired)

The old path (`git clone` + `deploy.sh setup`, images built on the server) is gone: varic.ai
itself runs the images now (R684). A server still on a clone moves once, data kept:

```bash
cd /opt/maestro && sudo git pull --ff-only          # the clone, to get the script
sudo bash infra/scripts/selfhost/migrate_clone.sh --version X --email ADMIN --dry-run
sudo bash infra/scripts/selfhost/migrate_clone.sh --version X --email ADMIN   # --rollback goes back
```

It backs the checkout's stack up, copies `.env.prod` to `/etc/varic/varic.env` and every compose
volume into the `varic` project's (originals kept), stops the old containers (kept), and runs
the pinned installer for X. `VARIC_DATA_DIR` keeps pointing where it did.

### Trial mode: no domain yet

To look around before you have a domain, serve varic over **plain HTTP on the server's IP**:

```bash
curl -fsSL https://get.varic.ai | sudo sh -s -- --trial   
```

> **Not secure.** Passwords, sessions and API keys cross the network unencrypted. Use it to
> try varic, with a throwaway key and no real data. Every page of the app says so in a red
> banner that cannot be dismissed.

| Flag | |
|---|---|
| `--trial` | Serve `http://<this server's IP>`: no DNS check, no certificate, no renew hook. |
| `--ip` | The address to serve, when the detected one is wrong (behind NAT, a private network). Default: what `api.ipify.org` sees, then `hostname -I`. |
| `--admin-email` | The first admin. Default: `admin@<ip-with-dashes>.invalid`, e.g. `admin@203-0-113-7.invalid` — a sign-in name only, it receives nothing. |

The configuration (`/etc/varic/varic.env`) gets `VARIC_TRIAL=1` and `http://<ip>` everywhere a domain would go (app URL,
CSRF/CORS origins, OAuth callbacks). Boxes install against `http://<ip>` too.
**The desktop app needs HTTPS** and refuses an `http://` server, so a trial is browser only.

**Add a domain later, keeping all data:** point an A record at the server, then

```bash
sudo varic set-domain --domain varic.example.com --email ops@example.com
```

It checks DNS (`--skip-dns-check` as in setup), gets the certificate while the trial keeps
serving (a failure changes nothing; fix it and re-run), takes a backup, rewrites `.env.prod`
for `https://<domain>` (every secret kept, `VARIC_TRIAL` cleared), restarts, and runs the same
health and box-script checks as setup. Afterwards `http://<ip>` no longer serves the app:
everyone signs in again at the domain, and **every box must be reinstalled** (project
Settings → Box → Reinstall). `set-domain` refuses on an install that already has a domain.

---

## 3. What setup does

The installer copies the release out of its pinned web image, then runs the same steps as
`install.sh` below, minus the clone check and the image build (and with `/etc/varic/varic.env`
for `.env.prod`); its renew hook and daily backup run through `/opt/varic/current`. With a box
chosen, it ends by running `varic worker add`: `manage.py mint_box_token` mints a single-use install
token for a box named `this-server` in the admin's workspace and the server's own
`/box/install.sh` spends it. A re-run reinstalls that same box.

`install.sh`, from a clone:

In order, and every step is safe to re-run:

1. Checks: root, a git clone, x86_64, Ubuntu/Debian.
2. Installs `curl`, `openssl`, `certbot`; Docker from `get.docker.com` if missing. Requires
   Docker Compose ≥ 2.24.
3. Adds a 2 GB swapfile when RAM < 6 GB and swap < 2 GB.
4. Refuses if ports 80/443 are taken by something else; checks DNS (see `--skip-dns-check`).
5. Writes `.env.prod` (mode 0600) from `.env.prod.example` — domain filled in, every secret
   generated (`DJANGO_SECRET_KEY`, `CREDENTIAL_ENCRYPTION_KEY`, `POSTGRES_PASSWORD`,
   `REDIS_PASSWORD`). **An existing `.env.prod` is never rewritten** — it holds the key that
   decrypts every stored credential. Setup refuses to run with a different `--domain` than
   the one in it; edit `VARIC_DOMAIN` by hand if the domain really changed.
6. Builds the images (the web image carries the box agent bundle, built from this commit), runs migrations, starts the stack (HTTP only until a certificate exists).
7. Issues a Let's Encrypt certificate (webroot), installs the renew hook, restarts nginx on HTTPS
   (skipped with `--trial`, which serves plain HTTP; so is the DNS check).
8. Installs the daily backup timer.
9. Health check: `/` must answer 200 and `/api/devtools/projects/` 401, and every celery
   container must be up — each worker answering its own ping, beat running without a
   restart (up to 60 s). Then the render sidecar check (below) — it only warns.
10. Creates the admin (`manage.py bootstrap_admin`): verified email, staff, personal workspace.
    The workspace is named `<email local part>'s workspace` unless `--workspace-name NAME` is
    given (the installer asks when it asks for the domain); a re-run never renames it. The
    summary says so when no email provider is configured, and where the verification codes are.
11. Checks `https://<domain>/box/install.sh` names your domain — otherwise every box would
    install against the wrong server.

### The render sidecar (`renderer`)

When a chat answer hands someone a PDF, the page is rendered by Chromium in its own
container, `renderer`. The page is written by a model, so that container is sealed: no
network at all, a read-only filesystem, no capabilities, a non-root user, and none of
`.env.prod`. The API talks to it over a unix socket on a small in-memory volume; it has no
port and there is nothing to configure. Building its image downloads Chromium (~115 MB), so
the first `setup` or `update` after it arrives takes a few minutes longer.

It is optional. If it is down, chat still answers and hands back the page as an HTML file,
saying so. `setup` and `update` end by rendering one PDF through it and checking the seals;
a failure there prints a warning and the deploy still succeeds. By hand, from `/opt/varic`:

```bash
sudo bash infra/scripts/renderer_smoke.sh     # one PDF + the seals; exit 0 = all held
sudo varic logs renderer                # one line per render, and why a render failed
```

`docker compose ... ps renderer` shows `healthy` once it has rendered a test page of its own.

### Self-host settings in `.env.prod`

Setup writes these from `.env.prod.example`; change them by editing `.env.prod`, then
`sudo varic start`.

| Key | Written as | Meaning |
|---|---|---|
| `VARIC_DOMAIN` | your domain | The one hostname nginx serves and certifies. |
| `PUBLIC_APP_URL` | `https://<domain>` | Links and the box install script point here. |
| `VARIC_TRIAL` | empty | `1` = trial mode: plain HTTP on the IP in `VARIC_DOMAIN`, not secure (`setup --trial`; `set-domain` clears it). |
| `VARIC_SIGNUP` | `invite` | `invite`: signup only through an invite from a server admin, or for a workspace a server admin created. `open`: anyone. |
| `VARIC_WEB_OPERATOR` | `1` | The web app works without the desktop app. Read when nginx starts: after a change, `docker compose --env-file .env.prod -f docker-compose.prod.yml up -d nginx` (no rebuild). |
| `VARIC_BOX_EXECUTION` | `1` | A workspace's work runs on its boxes, not only setup. |
| `VARIC_DATA_DIR` | empty | Desktop updates, site roots, extras; empty = `.varic-data/` inside the clone. |
| `VARIC_NGINX_EXTRAS` | empty | A directory of extra nginx server blocks. Leave empty. |
| `RESEND_API_KEY`, `DEFAULT_FROM_EMAIL` | empty | Optional email via Resend; set both or neither. |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `EMAIL_USE_SSL` | empty, `587`, empty, empty, `1`, empty (on for port 465) | Optional email via any SMTP provider (with `DEFAULT_FROM_EMAIL`). Both this and Resend set = Resend. Cloud hosts often block mail ports: try 2525 or Resend. |
| `VARIC_GITHUB_WEBHOOK_SECRET`, `VARIC_SLACK_SIGNING_SECRET` | empty | Webhooks answer 503 until set. |
| `GITHUB_CLIENT_ID`/`SECRET`, `SLACK_CLIENT_ID`/`SECRET` | empty | OAuth "Connect" flows stay off until set. |
| `GITHUB_APP_PRIVATE_KEY` | empty | The GitHub App's key (PEM, `\n` for newlines). Empty = pull requests, comments and reviews come from the connected account, with a note. |

---

## 4. Inviting teammates

Signup is **invite-only** (`VARIC_SIGNUP=invite`). v1 sends no email:

1. **Settings → Teams → Add people**, enter their email.
2. **Copy link** next to the pending invite, and send it yourself.
3. They sign up through the link; the redeemed invite verifies their email.

Signup without an invite is refused, and so is an invite from a workspace a non-admin
created: only a server admin (or a workspace one created) admits new people.

---

## 5. Boxes

- **Linux only. A separate VM is recommended for a team**, and nothing enforces it. Agents run your project's code on the box, and the server holds the database and the keys.
- **Model keys never reach the box.** Its agents get per-job tokens that work only
  through the server's LLM proxy.
- Add more boxes the same way (project **Settings → Box**); **Settings → All boxes** lists
  every box in the workspace.

**A box on the server's own machine** is fine for a trial or a small team, and a separate
machine is the recommendation for anything more. Why: the box runs Docker, and its agent user
(`varic-host`) is in the `docker` group, which is root on that machine. On the server's machine
that means root over the server's database and keys. Nothing on one machine can take that away.

What the installer does about it (`infra/scripts/selfhost/box_isolation.sh`, R680): the
server's compose network (postgres, redis, backend, boxlink, renderer) is reachable only through
nginx's 80/443. Two doors are closed:

- **Every other container** (setup cages, the agent relay, sandboxes, anything else docker runs
  there): `DOCKER-USER` drops what they send to the server's network, except a connection to the
  published 80/443 and replies.
- **The box's user on the host** (`varic-host`): an agent with the sandbox off runs on the host
  itself. `OUTPUT` drops the same, by uid. Without this, an agent could open `172.x.x.x:5432`
  directly.

The internet stays open. `varic-box-isolation.service` puts the rules back after a reboot or a
docker restart; `varic update` refreshes them (a re-created network has a new subnet). A box
installed after the server is added to them by its installer, and taken out by
`varic-box uninstall`; the server's guard stays.

```sh
sudo bash infra/scripts/selfhost/box_isolation.sh check    # exit 0 = every rule is in place
sudo bash infra/scripts/selfhost/box_isolation.sh apply    # put them back (idempotent)
sudo bash infra/scripts/selfhost/box_isolation.sh remove   # take all of it off this machine
```

`check` also fails if a server container publishes any port but 80/443: a published port is
reachable by every box process through docker's proxy.

**Box egress.** Outbound HTTPS the install and the work need:

| Host | Why |
|---|---|
| your varic domain | Agent bundle, enrollment, the live box channel, the LLM proxy |
| `get.docker.com`, Docker Hub | Docker; the `node:22` and project images |
| `deb.nodesource.com` | Node.js 22 |
| `registry.npmjs.org` | The agent CLIs (one per provider), and your projects' npm installs |
| `cli.github.com` | `gh`, used to open pull requests |
| `github.com` | Clone and push your repositories |
| `pypi.org`, `files.pythonhosted.org` | The host agent's Python dependencies |
| your distro's apt mirrors | Base packages |

Plus whatever your own projects fetch while installing.

---

## 6. Updating

Run the install command again, or:

```bash
sudo varic update                    # the newest release
sudo varic update --version 0.2.48   # that one
```

It gets the new release's images (pulled by digest, or `--images-from`), copies its bundle to
`/opt/varic/releases/<new>`, then from there: tests the new nginx config **before** touching
anything, stops the app (nginx, db and redis stay up) and takes a backup into
`/var/lib/varic/backups`, migrates, starts the new containers, restarts nginx and health-checks
(`/` 200, `/api` 401, then every celery container: workers answer their ping, beat stays up).
Only then do `current` and `previous` move. On the same version it only makes sure the stack
is up.

Updating a 1.x server to 2.0.0 or later stops first, changing nothing, while the server still
has projects marked `local`; it lists them and prints the commands that delete them.

**It rolls back on its own**, from the old release directory: a failed nginx check changes
nothing; a failure after the stop starts the old containers again, and once migrate has run it
restores this update's own backup first. `current` never moved, so the old release is what
serves.

**Back by hand:** `sudo varic rollback` returns to `previous` and restores the backup taken just
before that update — everything written since is lost, so it asks (or `--yes`). Run it again and
`previous` is the newer release: that is an update (backup, migrate), never a restore. An update
never goes to an older version (`varic update --version <older>` refuses); `varic start` migrates
(nothing, when nothing is pending) and starts the stack.

Boxes keep the version they were installed with; the app marks any that no longer match
(project **Settings → Box → Reinstall**).

### From a clone

```bash
cd /opt/varic
sudo varic update
```

It `git pull --ff-only`s (keep tracked files unedited, or the pull refuses), builds, validates
the new nginx config **before** touching anything, stops the app (nginx, db and redis stay up)
and takes a backup, migrates, then swaps the containers, restarts nginx and health-checks. It
then checks the render sidecar (§3); that check only warns.

**It rolls back on its own.** A failed build or nginx check changes nothing: the old stack keeps
serving and the clone goes back to the previous commit. A failure from the stop on (backup,
migrate, swap, health, workers) puts the clone back, rebuilds and starts the previous commit, restores the
database and data volumes from the backup *this* update took (once migrate has run), and
health-checks it; it exits non-zero naming the failed step, the backup and the log. If the
rollback itself fails it stops and prints the manual commands. `varic update --no-rollback`
only prints those commands (for debugging a failed update in place).

It ends with a line like:

```
box protocol 2 → 3 (a1b2c3d → e4f5a6b)
!! contract changed: reinstall every box ...
```

**When it says the contract changed (or box code changed), reinstall every box:** in a
project on that box open **Settings → Box → Reinstall**, copy the command and run it on the box. It
re-enrolls the same box, so its projects stay on it; *Add a box* would enroll a second one.

Or upgrade in place from a shell on each box:

```bash
mkdir -p /tmp/varic-host
curl -fsSL https://varic.example.com/box/varic-host.tar.gz | tar -xz -C /tmp/varic-host
sudo bash /tmp/varic-host/infra/scripts/install_host_agent.sh upgrade
sudo bash /tmp/varic-host/infra/scripts/install_host_agent.sh verify
```

`upgrade` keeps the box's config and token. If it fails, use **Settings → Box → Reinstall**.

---

## 7. Backups

```bash
sudo varic backup            # from a clone: sudo varic backup
```

Setup also installs `varic-backup.timer`: daily at 03:00 (±30 min), catching up after downtime.
The newest **7** archives are kept, in `/var/lib/varic/backups/<UTC timestamp>.tar.gz`
(`backups/` in a clone; directory
0700, archives owner-only). `update` takes one before every upgrade. A backup refuses to start
when the disk holding `backups/` has less than twice the database + data volumes, plus 1 GB.

Each archive holds:

| File | Contents |
|---|---|
| `db.sql` | `pg_dump` of the database (plain SQL, no owner/ACL) |
| `volumes.tar.gz` | Chat attachments, extension screenshots, project rules (`chat_attachments/`, `extension_assets/`, `project_rules/`) |
| `env.prod` | `.env.prod` — **including `CREDENTIAL_ENCRYPTION_KEY`** |
| `COMMIT` | The git commit that was running (an installed server: its release version) |

**Guard the archives like the server's root password.** `env.prod` decrypts every stored
credential; without it a restored database's keys and tokens are unreadable. Copy them off
the server; that is not automated.

### Restore onto a fresh server

As root, on a new server with the DNS record moved to it. The archive is any backup — the
daily ones, or the final `/root/varic-final-<UTC time>.tar.gz` that `varic uninstall` writes:

```bash
mkdir /root/restore && tar -xzf /path/to/<ts>.tar.gz -C /root/restore
install -d -m 700 /etc/varic && install -m 600 /root/restore/env.prod /etc/varic/varic.env
# the release in the archive's COMMIT file (its VERSION)
curl -fsSL https://get.varic.ai/v/"$(cat /root/restore/COMMIT)" | sudo sh -s -- --domain <same domain> --email ops@example.com
sudo varic restore-backup /path/to/<ts>.tar.gz   # stops the app, replaces db + volumes
sudo varic start                                 # migrates, restarts everything, health-checks
```

The admin password setup prints during a restore belongs to a database the restore then
replaces: sign in with your old accounts. Boxes reconnect on their own when the domain is
unchanged.

---

## 8. TLS

Let's Encrypt via the distro `certbot`, webroot mode. Renewal is certbot's own
`certbot.timer`; a deploy hook at `/etc/letsencrypt/renewal-hooks/deploy/varic-nginx-reload`
reloads nginx after each renewal.

```bash
sudo certbot renew --dry-run                                  # renewal works
sudo /etc/letsencrypt/renewal-hooks/deploy/varic-nginx-reload # the hook works
```

---

## 9. Troubleshooting

Run these as root from `/opt/varic/current` (or the clone). `dc` below is
`docker compose --env-file .env.prod -f docker-compose.prod.yml`.

| Symptom | Cause → fix |
|---|---|
| `TLS pending: no certificate for <domain> yet` | No certificate was issued: the A record does not point here, or port 80 is blocked inbound. Fix that, re-run the install command with the same `--domain` and `--email`. nginx only picks up a new certificate on restart: `dc restart nginx`. |
| `certbot` fails during setup | Same two causes. Behind NAT or a proxy, `--skip-dns-check` skips setup's check but Let's Encrypt must still reach port 80. |
| 502 after recreating `backend` by hand | nginx cached the old container IP: `dc restart nginx`. (`update` does this for you.) |
| Asked for an email verification code | No email is configured. The code is in the backend log: `sudo varic logs backend \| grep code=` prints the lines `email verification for <email>: code=...` from the last 24 hours and ends (in a pipe `varic logs` does not follow; `-f` makes it). To send the emails instead: `RESEND_API_KEY` (or `EMAIL_HOST` + `EMAIL_HOST_USER` + `EMAIL_HOST_PASSWORD` for any SMTP provider) and `DEFAULT_FROM_EMAIL` in `/etc/varic/varic.env`, then `sudo varic start`. |
| Box install fails, or a box connects to the wrong server | `PUBLIC_APP_URL` in `.env.prod` is wrong; every install command is built from it. Fix it, then `sudo varic start`. |
| `unhealthy: / 000` | TLS or DNS. `/ 502`: backend not up — `dc ps`, `dc logs backend`. |
| `celery <svc> is not up` | That container restarts, or its worker never answered `celery inspect ping`; its last 20 log lines are printed above the error (1.0.0: `kombu.exceptions.VersionMismatch`). An update rolls back on it; `sudo varic logs <svc>` for the rest. |
| `ports 80/443 are taken` | Another web server is running. Stop it; varic's nginx needs both ports. |
| `DNS: <domain> does not resolve` | No A record yet. Add it, or pass `--skip-dns-check` (certbot still needs it). |
| `not enough disk for a backup` | Free space, or delete old `backups/*.tar.gz`. `update` backs up first, so it stops too. |
| `not updated: this server has N project(s) marked local` | Projects made in the 1.x desktop app to run on someone's own computer. 2.0.0 would run them on this server, with the team's AI key. Check the list, run the commands it prints, then update again. |
| `an extras site would be dropped (above: WARNING skipped)` | A block in `VARIC_NGINX_EXTRAS` names a certificate that does not exist. Issue it, or `sudo VARIC_ALLOW_SKIPPED_EXTRAS=1 varic update` to serve without that site. (Unset extras: never happens.) |
| Chat hands back an `.html` file instead of a PDF, or `the render sidecar did not pass` | The `renderer` container is down or cannot start Chromium. `dc ps renderer`, `dc logs renderer` (a `self-test failed: ...` line names the cause), then `dc up -d renderer` and `sudo bash infra/scripts/renderer_smoke.sh`. Nothing else is affected. |
| `postgres did not become ready` | `dc logs db`. Usually disk full or a damaged volume. |
| `a varic database from an earlier install is still here` | A first install found `docker volume varic_postgres_data` from a previous varic on this machine; its password is not this install's. Keep it: put that install's `/etc/varic/varic.env` back first (Restore onto a fresh server). Start over: `docker volume rm varic_postgres_data`. |
| `could not fetch cosign` | The installer could not download the pinned cosign (or its checksum did not match); the images ran unverified. Install cosign and re-run the install command. |
| `update failed before the new stack started` | Run the rollback it prints, then fix the cause. Do not restart single containers in between. |
| Lost the admin password | `sudo varic admin-reset ops@example.com` asks for a new one twice (hidden) when run at a terminal; one the server's password rules refuse is asked for again, with the reason. When its input or output is not a terminal (a script, `PW=$(sudo varic admin-reset ...)`) it generates one and prints it once. |
| `.env.prod is for 'x', not 'y'` | Setup never rewrites `.env.prod`. Use the original `--domain`, or edit `VARIC_DOMAIN` (and the URLs that carry it) by hand. |

---

## 10. Uninstalling

```bash
sudo varic uninstall               # asks you to type the server's domain (or IP for a trial)
sudo varic uninstall --keep-data   # keep the database, config and certificate for a reinstall
sudo varic uninstall --yes         # no question: for a script
```

Before anything is touched it refuses when docker is not answering, when a compose project
named `varic` runs from anywhere but `/opt/varic/releases`, or when `VARIC_DATA_DIR` is inside
`/opt/varic`. Then, in order: a backup to `/root/varic-final-<UTC time>.tar.gz` (0600) — the
only backup that survives, since `/var/lib/varic/backups` goes with `/var/lib/varic`. A failed
backup removes nothing; `--no-backup` skips it, and so does a re-run after `/etc/varic` is gone.
Next a worker on the same machine (`varic-box uninstall`, `--keep-data` passed through). Then the daily backup timer, the
`varic` compose project's containers, network and images (by label and exact repo; `postgres`
and `redis` only when nothing else uses them), the worker isolation guard, the certificate's
renew hook and the certificate, `/etc/varic`, `/var/lib/varic`, and last `/opt/varic` and
`/usr/local/bin/varic`.

`--keep-data` keeps every `varic_*` volume, `/etc/varic` (with a `kept-data` note) and
`/var/lib/varic`, and the certificate. The install command with the same domain brings the
server back on that data. The installer refuses when the kept database volume is gone (restore
the final backup, or `sudo rm -r /etc/varic /var/lib/varic` to start over) or comes from a
newer varic than it installs. To drop kept data later, the summary prints the exact commands:
`docker volume rm` with the kept `varic_*` names, `rm -r /etc/varic /var/lib/varic`, and
`certbot delete --cert-name <domain>`.

Never removed, and listed at the end with the command for each: docker, certbot, cosign,
`/swapfile`, `/etc/apt/apt.conf.d/90varic-lock-wait`, `/var/www/certbot`, other certificates,
and a `VARIC_DATA_DIR` outside `/var/lib/varic` (no remove command when it is a system
directory or a migrated clone's). A step that fails keeps `/opt/varic` and the `varic` command,
and a failed docker step also keeps `/etc/varic` and `/var/lib/varic` with the volumes: fix the
cause and run `sudo varic uninstall` again to finish. A symlinked `/opt/varic` loses only the
link; the directory it pointed to is listed.
