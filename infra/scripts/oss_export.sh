#!/usr/bin/env bash
# The public tree, built from this one.
#
#   infra/scripts/oss_export.sh --out DIR            # export HEAD into DIR (fresh, or emptied)
#   infra/scripts/oss_export.sh --out DIR --verify   # ...then run the gates inside DIR
#   infra/scripts/oss_export.sh --out DIR --push URL # ...then commit it as the next public
#                                                    #    release and push to URL's default branch
#
# Varic is open core. THIS repository is the private superset: the whole product plus our
# deploy plumbing, release automation, agent tooling, plans and (later) the premium `ee/`.
# The PUBLIC repository is derived from it by this script and nothing else:
#
#   1. `git archive HEAD` — tracked files only. Never the working directory: it holds .env
#      files, release bundles and two gigabytes of untracked state.
#   2. Delete every path in infra/scripts/oss_export_exclude.txt.
#   3. Rewrite the handful of lines that only make sense here (CI runner labels,
#      docs/INDEX.md to the kept docs).
#   4. gitleaks over the result. A finding is a hard stop.
#   5. --verify: the gates, inside the exported tree — ruff, compileall, the hermetic Python
#      suites, the frontend typecheck and node tests. What breaks here is a public test that
#      reads a private file; fix the list, not the test.
#   6. --push: one commit per export on top of the public history, naming the private sha.
#
# The flow of changes is one-way by construction: nothing here reads the public repository.
# An outside PR on the public repository is applied here (`gh pr diff N | git am -3`) and
# reaches the public tree with the next export.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
EXCLUDE="$HERE/oss_export_exclude.txt"

OUT=""; VERIFY=0; PUSH=""
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT=$2; shift 2 ;;
    --verify) VERIFY=1; shift ;;
    --push) PUSH=$2; shift 2 ;;
    -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
    *) echo "oss_export: unknown argument $1" >&2; exit 2 ;;
  esac
done
[ -n "$OUT" ] || { echo "oss_export: --out DIR is required" >&2; exit 2; }

say() { printf '\n── %s\n' "$*"; }

# ── 1. archive HEAD ──────────────────────────────────────────────────────────
SHA=$(git -C "$ROOT" rev-parse HEAD)
VERSION=$(tr -d '[:space:]' < "$ROOT/VERSION")
if [ -n "$(git -C "$ROOT" status --porcelain --untracked-files=no)" ]; then
  echo "oss_export: HEAD has uncommitted tracked changes; export only what is committed." >&2
  exit 1
fi
say "archive $SHA (v$VERSION) → $OUT"
mkdir -p "$OUT"
find "$OUT" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
git -C "$ROOT" archive --format=tar HEAD | tar -x -C "$OUT"

# ── 2. delete the private paths ──────────────────────────────────────────────
say "delete $(grep -cvE '^\s*(#|$)' "$EXCLUDE") exclusion patterns"
deleted=0
while IFS= read -r line; do
  line=${line%%#*}; line=$(echo "$line" | xargs)
  [ -n "$line" ] || continue
  # shellcheck disable=SC2086
  for match in $(cd "$OUT" && compgen -G "$line" || true); do
    rm -rf "${OUT:?}/$match" && deleted=$((deleted + 1))
  done
done < "$EXCLUDE"
echo "   $deleted path(s) removed"
# Empty directories left behind are not files git would track, but tidy anyway.
find "$OUT" -type d -empty -not -path '*/.git*' -delete

# ── 3. rewrites ──────────────────────────────────────────────────────────────
say "rewrite"
# Our CI runs on our own runners; those are registered to this repository and will never pick
# up a job in the public one. Hosted runners, same jobs.
if grep -q 'runs-on: \[self-hosted' "$OUT/.github/workflows/ci.yml"; then
  sed -i.bak -E 's/runs-on: \[self-hosted, linux, ARM64, [a-z0-9-]+\]/runs-on: ubuntu-latest/' "$OUT/.github/workflows/ci.yml"
  rm -f "$OUT/.github/workflows/ci.yml.bak"
  echo "   ci.yml: runs-on → ubuntu-latest"
fi
# docs/INDEX.md lists every doc; keep only the lines whose target survived.
if [ -f "$OUT/docs/INDEX.md" ]; then
  python3 - "$OUT/docs/INDEX.md" <<'PY'
import re, sys, os
p = sys.argv[1]; docs = os.path.dirname(p)
out = []
for line in open(p):
    m = re.search(r'\]\(([^)#]+)', line)
    if line.startswith('- ') and m and not os.path.exists(os.path.join(docs, m.group(1))):
        continue
    out.append(line)
# drop section headers that no longer head anything
cleaned, i = [], 0
while i < len(out):
    if out[i].startswith('#') and i + 1 < len(out) and all(not l.startswith('- ') for l in out[i+1:next((j for j in range(i+1, len(out)) if out[j].startswith('#')), len(out))]):
        i = next((j for j in range(i+1, len(out)) if out[j].startswith('#')), len(out)); continue
    cleaned.append(out[i]); i += 1
open(p, 'w').write(''.join(cleaned))
PY
  echo "   docs/INDEX.md: pruned to the kept docs"
fi
# The file-size ratchet lists files by path; an excluded file would be a stale entry.
if [ -f "$OUT/infra/scripts/file_size_baseline.txt" ]; then
  python3 - "$OUT" <<'PY'
import os, sys
root = sys.argv[1]; p = os.path.join(root, 'infra/scripts/file_size_baseline.txt')
keep = []
for line in open(p):
    body = line.split('#', 1)[0].strip()
    if body and not os.path.exists(os.path.join(root, body.split(' ', 1)[1])):
        continue
    keep.append(line)
open(p, 'w').write(''.join(keep))
PY
  echo "   file_size_baseline.txt: pruned to files that exist"
fi
# The export is the fact; say so where a reader would otherwise look for the rest.
cat > "$OUT/EXPORT.md" <<EOF
# About this repository

This is the open-source edition of Varic, exported from the private development
repository at commit \`${SHA}\` (release ${VERSION}). Everything a user or contributor needs
is here: every service, app and test, and the self-host path (\`docs/SELF_HOSTING.md\`).

What is not here: the maintainers' own deploy and release automation, internal plans and
notes, and the premium edition, which plugs in through the seam described in
\`docs/EXTENDING.md\` ("Add a premium feature").

Pull requests are welcome and land here with the next export; see \`CONTRIBUTING.md\`.
EOF

# ── 4. secrets ───────────────────────────────────────────────────────────────
say "gitleaks"
if command -v gitleaks >/dev/null 2>&1; then
  gitleaks dir "$OUT" --config "$OUT/.gitleaks.toml" --no-banner --redact --exit-code 1 >/dev/null 2>&1 && echo "   clean" || {
    echo "oss_export: gitleaks found something. Fix it in THIS repository, never in the export." >&2
    gitleaks dir "$OUT" --config "$OUT/.gitleaks.toml" --no-banner --redact --exit-code 1 || true
    exit 1
  }
else
  echo "   gitleaks not installed — REFUSING to push without it (brew install gitleaks)" >&2
  [ -z "$PUSH" ] || exit 1
fi

# ── 5. verify ────────────────────────────────────────────────────────────────
if [ "$VERIFY" = 1 ]; then
  # Every gate runs and the worst result is the exit code: one red gate must not hide the next.
  set +e; VERIFY_RC=0
  gate() { eval "$1" || { VERIFY_RC=1; echo "   ✗ FAILED: ${1:0:70}"; }; }
  say "verify: index"
  # The gates read `git ls-files` and the bundle tests `git archive HEAD`, so the export needs a
  # real commit even in a scratch run. Throwaway identity, hooks off: this commit is never pushed.
  [ -d "$OUT/.git" ] || git -C "$OUT" init -q
  git -C "$OUT" add -A
  git -C "$OUT" -c user.name=export -c user.email=export@localhost -c core.hooksPath=/dev/null \
    commit -q --allow-empty -m "export of ${SHA} (verify)" && echo "   committed for the gates"
  say "verify: python"
  gate 'cd "$OUT" && ruff check -q . && ruff format --check -q . && echo "   ruff ok"'
  gate 'cd "$OUT" && python3 -m compileall -q services infra/scripts >/dev/null && echo "   compileall ok"'
  gate 'cd "$OUT" && python3 infra/scripts/check_file_size.py | tail -1'
  say "verify: hermetic python suites"
  gate 'cd "$OUT" && python3 infra/scripts/test_gate.py $(for s in infra runner llm_core resolver_core credentials_core integrations lessons_core plans_core knowledge_core setup_core setup_engine host_agent renderer; do printf -- '\''--suite %s '\'' "$s"; done) 2>&1 | tail -4'
  say "verify: django on sqlite (desktop profile)"
  gate 'cd "$OUT" && python3 infra/scripts/test_gate.py --suite django-sqlite 2>&1 | tail -4'
  say "verify: frontend"
  gate 'cd "$OUT" && npm ci --silent --no-audit --no-fund >/dev/null 2>&1 && echo "   npm ci ok"'
  gate 'cd "$OUT" && npm run -s typecheck >/dev/null && echo "   typecheck ok"'
  gate 'cd "$OUT" && npm run -s lint >/dev/null && echo "   lint ok"'
  gate 'cd "$OUT" && npm test -w apps/frontend 2>&1 | grep -E '\''^# (pass|fail)'\'' | tr '\''\n'\'' '\'' '\'' && echo'
  gate 'cd "$OUT/apps/frontend" && npx vite build --logLevel error >/dev/null && echo "   vite build ok"'
  set -e
  [ "$VERIFY_RC" = 0 ] || { echo "oss_export: verify FAILED — fix the exclude list (or the tree), then export again." >&2; exit 1; }
fi

# ── 6. push ──────────────────────────────────────────────────────────────────
if [ -n "$PUSH" ]; then
  say "push → $PUSH"
  if [ ! -d "$OUT/.git" ]; then
    git -C "$OUT" init -q
    git -C "$OUT" remote add origin "$PUSH"
    git -C "$OUT" fetch -q origin 2>/dev/null && git -C "$OUT" reset -q --soft origin/HEAD 2>/dev/null || true
  fi
  git -C "$OUT" add -A
  if git -C "$OUT" diff --cached --quiet; then
    echo "   nothing changed since the last export"
  else
    git -C "$OUT" commit -q -m "Release ${VERSION}" -m "Exported from the private repository at ${SHA}." # COMMIT_PREP_OK
    git -C "$OUT" push -q origin HEAD:main
    echo "   pushed $(git -C "$OUT" rev-parse --short HEAD)"
  fi
fi

say "done: $(cd "$OUT" && find . -type f -not -path './.git/*' -not -path './node_modules/*' | wc -l | tr -d ' ') files in $OUT"
