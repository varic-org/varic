## What changed, and why

<!-- The diff shows what. Say why, and say what you deliberately left out. -->

## What you verified

<!-- Green tests are necessary, not sufficient. For anything user-facing, exercise the real
     path in the running app and say so. If you could not, say that instead of implying you did. -->

## Gates

- [ ] **CI is green.** On the public repository that is the *quick checks* workflow, on every
      push. In the maintainers' repository the full pipeline runs once a maintainer puts the
      **`ready`** label on the PR — a later push does not re-trigger it, the label is removed
      and added back.
- [ ] `npm run check` and `ruff check .` pass locally.
- [ ] **Preflight ran on what I pushed** (`infra/scripts/preflight-docker.sh`), required for any
      change under `apps/` or `services/`. Its last line, pasted:
      `preflight: PASS <commit> <time>` → ______
      Plus the unit gate, which preflight does not repeat:
      `infra/scripts/preflight-docker.sh --run 'python infra/scripts/test_gate.py'` is green.
      *(docs-only or comment-only change: write "docs only" here instead.)*
- [ ] **Rulebook.** The change conforms to `CODEBASE_RULEBOOK.md`. If it needed a new rule,
      the rulebook edit is in this PR — no rule was invented on the side.
- [ ] **File-size ceiling.** No file over 500 lines
      (`infra/scripts/check_file_size.py`); no grandfathered file grew. If a file was
      split, `refactor_guard.py` / `refactor_guard_ts.mjs` output is quoted below.
- [ ] **Requirement.** User-facing behaviour changed ⇒ the PR description states, in one
      or two sentences, what must now stay true (the maintainers keep the requirement
      registry outside version control and write the shard from that; maintainers put the
      shard in with `status: proposed` and never bless their own work).
      *(Check this box and write "no behaviour change" if none applies.)*
- [ ] **Docs index.** Any doc created, superseded, or materially re-statused has its
      `docs/INDEX.md` line updated **in this same change**.
- [ ] **`infra/scripts/known_failures.txt` did not grow.** The list may only shrink — no
      line was added to turn a red build green.
- [ ] Secrets, tokens, live hostnames and IPs stay out of the diff, the tests, and the
      commit messages.

## Contributor Licence Agreement

- [ ] I have signed the [CLA](docs/CLA.md), or I am a Varic maintainer. The bot asks on your
      first PR; reply with the sentence it quotes.

