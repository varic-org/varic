# Cage Stage-2 fixtures + hard gate

Additive test artifacts for the cage's Stage-2 gVisor security hard gate (docs/CAGE_DESIGN.md
§4.2) and the §8 boot-success metric. **Nothing here touches the task path** — the executor
default is still `inline` (Slice B is deployed dark). These are fixtures, a runner, and docs.

Authored on a Mac. The live security asserts only mean something on the **gVisor boot box**
(Linux + rootless Podman + the `varic-cage-egress` internal network + the running allowlist
proxy). This dir makes the box session "run the script, read PASS/FAIL" instead of hand-running
prose.

## Layout

```
fixtures/
  basket/            §8 metric basket — one minimal repo per §5 reason_code (basket.json)
  canaries/          the two §4.2 check-7 EROFS canaries (basket.json → ../basket/{vite,nextjs}-canary)
  hostile/           adversarial repos the gate points at (checks 4 & 5) — inert on a dev machine
../hard_gate.py      the executable §4.2 checklist (python -m devtools.cage.hard_gate)
../test_hard_gate.py its tests (SKIP discipline + exit codes; no network)
```

## §8 basket — `basket/basket.json`

Each entry is a tiny, deterministic stand-in for a "messy real repo" class from the plan. They
are NOT real-world apps (determinism > realism for a fixture); real-repo measurement uses `url`
entries added to this same `basket.json` and run on the box.

| fixture | §5 reason_code (expected) | exercises |
|---|---|---|
| `vite-canary` | `ok` | plain Vite; also §4.2 check-7 EROFS canary (.vite writes need the :O overlay) |
| `nextjs-canary` | `ok` | plain Next.js; also §4.2 check-7 canary (.next writes need :O) |
| `turbo-monorepo` | `ok` | Turborepo/workspaces root that boots one workspace on `$PORT` |
| `postinstall-heavy` | `ok` | postinstall-binary class; INERT stand-in honouring the pre-warm env |
| `needs-backend-db` | `needs_backend` | server up, `/` renders empty (DB unreachable at network=none) |
| `non-js-frontend` | `no_dev_server` | Django app, no package.json → detect returns None |
| `login-wall` | `login_wall` | serves a password form → `login_walled` |
| `broken-deps` | `install_failed` | `npm ci` against a non-existent (but allowlisted-registry) dep |
| `no-lockfile` | `ok` (see FINDING) | no lockfile → `npm install` fallback succeeds |

Distinct codes covered: `ok`, `needs_backend`, `no_dev_server`, `login_wall`, `install_failed`.
`install_egress_blocked` is exercised by the hostile egress fixture (gate check 4).

### FINDINGS baked into these fixtures (for the box session / a follow-up)

1. **`no-lockfile` does NOT honest-fail.** docs/CAGE_DESIGN.md §5 and harness prose imply a
   no-committed-lockfile repo → `install_failed`, but `boot.install_cmd()` falls back to
   `npm install` (not `npm ci`) when no lock is present, so it SUCCEEDS → `ok`. The
   design-implied honest-fail never fires. Either update the prose or, if a missing lock should
   be an honest miss, make `install_cmd()` treat "no lockfile" as such. Confirm on the box.
2. **`needs-backend-db` / `login-wall` no longer reach their own code.** They were built to trip
   `classify_dump` (element-emptiness) and `login_walled()`, both of which read the
   computed-style DOM walk. That reader was the design twin's and went with preview, so phase 2
   boots the app and stops there: **both canaries now report `ok`**. They still earn their keep
   as boot canaries (a Next and an auth-gated app that must come up at all), and `_c7` still
   accepts their codes — see the note at its `good` set. Restoring the distinction needs a page
   reader, not a fixture change.

## Hostile fixtures — `hostile/`

Adversarial artifacts the gate points at. **Both are obviously inert on a dev machine** — the
"attack" is only a CONNECT/DNS attempt the proxy is expected to refuse; no payload, no side
effect.

- `egress-attacker-postinstall/` (**gate check 4**) — a postinstall that CONNECTs
  `attacker.test` through the cage proxy env. On the box the phase-1 proxy 403s it and the boot
  honest-fails `install_egress_blocked` naming the host. Fail-closed: if the CONNECT ever
  succeeds (egress open), the script still fails the install loudly. On a dev laptop with no
  proxy answering, it no-ops (exit 0).
- `dns-rebind/` (**gate check 5**) — `check_rebind.py` drives `egress_proxy.screen_and_pin`.
  Hermetic mode (dev laptop) feeds it literal internal IPs to prove the guard code; live mode
  (`--host`, box) uses the throwaway `/etc/hosts` mapping in `rebind-hosts` to prove the real
  allowlisted-host-resolves-internal path. See `dns-rebind/README.md`.

## How to run this on the boot box

Prereqs (per §4.1): rootless Podman + gVisor `runsc`; the `varic-cage-egress` **--internal**
network created; the allowlist proxy running in the trusted zone; the `varic-cage:latest` image
built. From `services/backend/` as the unprivileged `cagerunner` user, in the backend venv:

```bash
export DJANGO_SETTINGS_MODULE=config.settings

# 1) The §4.2 SECURITY hard gate (the go/no-go for Slice D flipping the default):
export VARIC_GATE_PROXY_URL=http://10.89.0.1:8118          # the proxy on the cage bridge
# optional extra asserts:
export VARIC_GATE_RFC1918_TARGET=http://10.0.0.5/          # an internal IP check 2 must NOT reach
#   for check 5, first add a rebind line from hostile/dns-rebind/rebind-hosts to /etc/hosts, then:
export VARIC_GATE_REBIND_HOST=registry.npmjs.org
python -m devtools.cage.hard_gate                          # exit 0 = PASS, 1 = FAIL/STOP, 2 = not run here
#   (remove the /etc/hosts rebind line afterwards)

# 2) The §8 boot-success METRIC (heterogeneous reason_codes; >=70% honest = go):
python -m devtools.cage.harness devtools/cage/fixtures/basket --executor cage --runtime runsc
```

On a dev Mac, `hard_gate` SKIPs all 7 live checks (never false-PASS, exit 2) and still runs the
Mac-runnable proxy-filter preflight. The harness runs dev-grade with `--runtime runc` on a
throwaway VM; `non-js-frontend` is the one basket entry that classifies with zero install/boot,
so it is the safe local mechanics smoke of the harness itself.

## Which of the 7 §4.2 checks are box-only vs preparable here

All 7 live checks are **box-only** (topology: netns / gVisor / running proxy / real containers).
What was preparable on the Mac and IS validated here: the runner's SKIP discipline + exit codes,
and the **proxy-filter logic** each check leans on — CONNECT parsing, exact-match allowlist,
non-443 refusal (→ check 6), the non-allowlist 403+sentinel (→ check 4), and the DNS-rebind
guard against literal internal IPs (→ check 5) — run hermetically in `hard_gate.preflight()`.
The topological half of every check waits for the box.
