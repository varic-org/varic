# Contributing to varic

**The full guide is [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md)** — setup, every gate and
when it runs, where tests go, how to split a file that is over the ceiling, and the branch
and commit conventions. This file exists only because GitHub surfaces a root
`CONTRIBUTING.md` and not the one in `docs/`. Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
first if you are new; most of the rest stops being surprising after it.

## Licence

**AGPL-3.0-only** — [LICENSE](LICENSE). Before your first PR is merged you sign the
[Contributor Licence Agreement](docs/CLA.md) once, by replying to the CLA bot's comment on the
PR with the sentence it quotes. It grants Varic the right to relicense your contribution; you
keep your copyright.

## The five things that will bite you first

- **CI here is the quick checks only** — lint, types, builds and the unit-test gate, on every
  push, no secrets. The real-stack gate is on you: run `infra/scripts/preflight-docker.sh` before
  opening a PR that touches `apps/` or `services/`, and paste the `preflight: PASS …` line it
  prints into the PR template. The maintainers run the whole pipeline again when they import
  the PR (docs/CONTRIBUTING.md §2).
- **[CODEBASE_RULEBOOK.md](CODEBASE_RULEBOOK.md) is binding**, and it is the only source of
  truth for how this codebase does things. Do not invent a rule that is not in it; if a
  change needs one, propose the rulebook edit in the same PR.
- **500-line file ceiling**, enforced by `infra/scripts/check_file_size.py`. Grandfathered
  files may shrink, never grow. Splitting one has a required procedure — `refactor_guard.py`,
  in docs/CONTRIBUTING.md §3b. Do not eyeball a "code moved" diff.
- **Behaviour change ⇒ state the requirement** in the PR description: one or two sentences
  on what must now stay true. The maintainers keep the requirement registry outside version
  control (`docs/requirements/` is gitignored behind its marker) and write the shard from
  that. Nobody blesses their own work — a human sets `blessed`.
- **New or changed doc ⇒ its `docs/INDEX.md` line, in the same change.** CI fails on a
  missing line, and `infra/scripts/known_failures.txt` may only shrink — never add a line
  to turn a build green.
