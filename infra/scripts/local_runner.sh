#!/usr/bin/env bash
# Run a REAL runner against the local Django stack, so a cloud project created in the
# desktop app actually executes instead of sitting there.
#
#   bash infra/scripts/local_runner.sh            # mint what is missing, then run
#   bash infra/scripts/local_runner.sh --check    # say what is missing, start nothing
#
# WHY THIS EXISTS. The desktop app can create a `cloud` project against the local backend,
# and until now nothing ever claimed its work: the row was written and the job waited
# forever. So "cloud project" locally meant something
# different from "cloud project" on uat — which is the divergence this script closes.
#
# WHY A PROCESS AND NOT A COMPOSE SERVICE. Production runs the runner as a systemd unit on a
# box, not as a container beside the backend, and `services/runner` "deploys standalone and
# must not import the other services" (rulebook). A process on the host is the faithful
# shape; a container would be a fourth way to run it that exists only in dev.
#
# WHAT IT DELIBERATELY WILL NOT DO. It never invents a credential. The GitHub token and the
# model key are yours; this script reads them from the environment and refuses with the exact
# variable name when one is absent, rather than writing a placeholder that fails at the first
# claim with a vendor error.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

# This checkout's VARIC_* keys (its ports, its VARIC_TAG), out of the repo-root .env —
# the file compose already reads, so there is one config surface. Outer env still wins.
. "$ROOT/infra/scripts/env_worktree.sh"

BASE_URL="${VARIC_LOCAL_BASE_URL:-http://localhost:8001}"
CHECK=0
[ "${1:-}" = "--check" ] && CHECK=1

say()  { printf '%s\n' "$*"; }
die()  { printf '✗ %s\n' "$*" >&2; exit 1; }

# ── docker, via the bundle when the PATH symlink dangles (same trap as dev.sh) ───────
if command -v docker >/dev/null 2>&1; then DOCKER=docker
elif [ -x /Applications/Docker.app/Contents/Resources/bin/docker ]; then DOCKER=/Applications/Docker.app/Contents/Resources/bin/docker
else die "no docker binary found — the local runner needs the local stack."; fi

compose() { (cd "$ROOT" && "$DOCKER" compose "$@"); }

# ── 1. the backend must answer ───────────────────────────────────────────────────────
code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 "$BASE_URL/api/docs" 2>/dev/null || echo 000)
[ "$code" = "200" ] || die "backend not answering at $BASE_URL (status $code). Start it: docker compose up -d"
say "✓ backend answering at $BASE_URL"

# ── 2. celery must be running, or workflow runs park forever ─────────────────────────
#
# Not a nicety. Without a celery worker the run is created, the coding step is dispatched,
# and nothing ever picks it up — the UI shows a run that never progresses and no error
# anywhere explains why. Checked here so that failure is impossible rather than folklore.
#
# Checked by SERVICE name, not by container name: the container is named after the compose
# project, which is the DIRECTORY BASENAME — so the old `project-maestro-celery-1` grep was
# false in every worktree and died blaming celery for being down when it was up.
celery_state=$(compose ps -a --format '{{.Service}} {{.State}}' 2>/dev/null | awk '$1=="celery"{print $2; exit}')
if [ "$celery_state" != "running" ]; then
  if [ -z "$celery_state" ]; then
    die "no celery container in the compose project for $ROOT — this checkout's stack is not up. Fix: (cd $ROOT && docker compose up -d)"
  fi
  die "celery is $celery_state, not running — workflow runs would park forever at the coding step. Fix: (cd $ROOT && docker compose up -d celery)"
fi
say "✓ celery worker up"

# ── 3. a python that can run the runner ──────────────────────────────────────────────
PY=""
for cand in "${VARIC_RUNNER_PY:-}" "$ROOT/.venv/bin/python" "$HOME/.varic-venv/bin/python" python3; do
  [ -n "$cand" ] || continue
  command -v "$cand" >/dev/null 2>&1 || [ -x "$cand" ] || continue
  if "$cand" -c 'import runner.main' >/dev/null 2>&1; then PY="$cand"; break; fi
done
if [ -z "$PY" ]; then
  if [ "$CHECK" = "1" ]; then
    say "✗ the runner package is not importable by any candidate python"
    say "  fix: ./.venv/bin/pip install -e services/runner"
    exit 1
  fi
  PY="${VARIC_RUNNER_PY:-$ROOT/.venv/bin/python}"
  [ -x "$PY" ] || die "no python to install the runner into (looked for $PY)"
  say "==> installing the runner into $PY (one time) ..."
  "$PY" -m pip install -e "$ROOT/services/runner" >/dev/null || die "pip install -e services/runner failed"
fi
say "✓ runner importable by $PY"

# -- 4+5. the runner token, and ONLY the credentials that are actually missing --------
#
# NEVER CLOBBER WHAT THE PROJECT ALREADY HAS. The first version of this script wrote
# VARIC_LOCAL_* onto the project unconditionally, which would have overwritten a key the
# user had just entered through the app -- destroying the very thing a test was checking.
# So: read the project's credential health first, demand an env var only for what is
# genuinely absent, and write only that.
#
# Written through the same writer the app uses (credresolve.write_secret -> the project's
# Connection row), never into a column: a writer that saves where the resolver does not
# read reports success and changes nothing observable.
MINT=$(cat <<'MINTPY'
import os, sys
from devtools.models import Project, ProjectCredential, RunnerToken
from devtools.credresolve import write_secret
from devtools import api

project = Project.objects.filter(execution_mode='cloud', deleted_at__isnull=True).order_by('-id').first()
if project is None:
    print('NO_CLOUD_PROJECT')
    sys.exit(0)

status = api._credential_status_out(project)
# The model credentials asked for are the ones the project's chosen AI runs on, and no other:
# a ChatGPT or own-server project is never asked for an Anthropic key. No AI chosen: nothing.
providers = sorted(api._harness_providers(project))
if not providers:
    print('NO_AI')
ENV = {'anthropic': 'VARIC_LOCAL_ANTHROPIC_KEY', 'openai': 'VARIC_LOCAL_OPENAI_KEY',
       'google': 'VARIC_LOCAL_GEMINI_KEY'}
needs = [('github', 'VARIC_LOCAL_GITHUB_TOKEN', status.github_set)]
for p in providers:
    held = api._provider_credential_ok(project, status, p)
    needs.append((p, ENV.get(p, 'a tested server in Settings → AI providers → My model'), held))
for name, env_var, present in needs:
    if present:
        print('KEPT\t%s' % name)
        continue
    supplied = os.environ.get(env_var, '') if env_var.startswith('VARIC_') else ''
    if not supplied:
        print('MISSING\t%s' % env_var)
    elif name in ('github', 'anthropic'):
        write_secret(project, name, supplied)
        print('WROTE\t%s' % name)
    else:
        cred, _ = ProjectCredential.objects.get_or_create(project=project)
        cred.extra_provider_keys = {**cred.extra_provider_keys, name: supplied}
        cred.save()
        print('WROTE\t%s' % name)

token, created = RunnerToken.objects.get_or_create(project=project)
print('PROJECT\t%s\t%s' % (project.id, project.name))
print('TOKEN\t%s' % token.token)
MINTPY
)

out=$(compose exec -T \
  -e VARIC_LOCAL_GITHUB_TOKEN="${VARIC_LOCAL_GITHUB_TOKEN:-}" \
  -e VARIC_LOCAL_ANTHROPIC_KEY="${VARIC_LOCAL_ANTHROPIC_KEY:-}" \
  -e VARIC_LOCAL_OPENAI_KEY="${VARIC_LOCAL_OPENAI_KEY:-}" \
  -e VARIC_LOCAL_GEMINI_KEY="${VARIC_LOCAL_GEMINI_KEY:-}" \
  backend python manage.py shell -c "$MINT" 2>/dev/null | tr -d '\r')

printf '%s' "$out" | grep -q NO_CLOUD_PROJECT && die "no cloud project in the local backend yet -- create one in the desktop app first."
printf '%s' "$out" | grep -q NO_AI && die "the project has no AI chosen -- choose one in Settings → AI first."

printf '%s\n' "$out" | awk -F'\t' '$1=="KEPT"{printf "  kept the project'"'"'s existing %s credential\n", $2}'
printf '%s\n' "$out" | awk -F'\t' '$1=="WROTE"{printf "  wrote %s credential from your environment\n", $2}'
missing=$(printf '%s\n' "$out" | awk -F'\t' '$1=="MISSING"{printf " %s", $2}')

if [ "$CHECK" = "1" ]; then
  [ -n "$missing" ] && { say "x the project lacks a credential and the environment does not supply one:$missing"; exit 1; }
  say "credentials satisfied"
  say "--- would start: $PY -m runner.main start --base-url $BASE_URL"
  exit 0
fi
[ -n "$missing" ] && die "the project lacks a credential and the environment does not supply one:$missing"

TOKEN=$(printf '%s\n' "$out" | awk -F'\t' '$1=="TOKEN"{print $2}')
PROJECT=$(printf '%s\n' "$out" | awk -F'\t' '$1=="PROJECT"{print $2" "$3}')
[ -n "$TOKEN" ] || die "could not mint a runner token; backend said: $out"
say "project $PROJECT -- runner token ready"

# ── 6. run it ────────────────────────────────────────────────────────────────────────
#
# VARIC_BASE_BRANCH=1 is REQUIRED: without it the runner ignores the server's base_branch and
# forks off the default branch, so the diff is computed against the wrong base and the review
# reads as nonsense. VARIC_RUN_DB=0 keeps the runner's own bookkeeping DB out of a dev run.
export VARIC_BASE_BRANCH=1
export VARIC_RUN_DB=0
export VARIC_REPOS_DIR="${VARIC_REPOS_DIR:-$HOME/varic-repos}"
mkdir -p "$VARIC_REPOS_DIR"
say "==> starting the runner against $BASE_URL (repos in $VARIC_REPOS_DIR)"
say "    Ctrl-C to stop. Leave it running while you drive the app."
cd "$ROOT/services"
exec "$PY" -m runner.main start --token "$TOKEN" --base-url "$BASE_URL"
