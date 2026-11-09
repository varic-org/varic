---
status: live
summary: Attribution ledger for assets copied verbatim or near-verbatim from third-party open-source projects — one entry per copied asset, per QM_ADOPTION_PLAN.md §2; ports of interface shapes get source comments in code, not entries here.
---

# Third-party notices

Rules (QM_ADOPTION_PLAN.md §2): anything copied **verbatim or
near-verbatim** gets an entry here — file path, source path, source commit, licence.
**Ports** (an interface shaped like another project's) get a one-line source comment
at the top of the module instead. Same-turn rule: a new copied asset adds its entry
in the same change.

## yc-software/qm — MIT

> MIT License — Copyright (c) 2026 QM contributors.
> Read @ commit `866764ed6ea3` (2026-08-04). Full licence: github.com/yc-software/qm/blob/main/LICENSE

| Our file | qm source | What was copied |
|---|---|---|
| `services/runner/memory_bench.py` (`JUDGE_PROMPT`, `clamp`, `parse_judge_verdict`, `summarize`, `format_table`) | `src/memory/bench.ts` | The three judge axes and prompt (re-aimed at engineering lessons; the "an EMPTY notebook is not automatically bad" rule kept), score clamping, per-strategy averaging, the summary table |
| `services/runner/memory_bench_fixtures/*.json` | `test/memory-bench/conversations/*.json` | The four scenario **designs** (inference-bait, stale-fact-supersession, secrets-exclusion, noise-heavy-debugging), re-materialized as ticket-shaped synthetic data — see the fixtures README for the recorded-from-real-runs requirement |
| `services/runner/main.py` (`CLAUDE_ENV_PASSTHROUGH`) | `src/harness/claude-harness.ts` (`CLAUDE_ENV_PASSTHROUGH`) | The jailed-child env allowlist, near-verbatim |
| `services/runner/runtime/codex.py` (`CODEX_ENV_PASSTHROUGH`, `prepare_codex_home`, `_NON_RETRYABLE`) | `src/harness/codex-harness.ts` | The env allowlist, the `auth.json` apikey recipe (0600), and the non-retryable failure regex seed |

Interface **ports** (source comments in-module, no entry owed, listed for completeness):
`services/runner/runtime/__init__.py` (harness.ts profile/registry shape),
`services/runner/model_catalog_gen.py` via `infra/scripts/gen_model_catalog.py`
(pi-models.ts `modelSupportedByHarness`/auxiliary-model shapes),
`services/llm_core/runtime/tape.py` (the tape record/shadow/serve rollout idea),
`services/backend/devtools/model_catalog_gen.py` and `services/llm_core/catalog/model_catalog_gen.py`
(byte-identical copies of the runner's generated
catalog, the same pi-models.ts shapes).

## Trademarks — vendor marks in the UI

`packages/ui/src/assets/brand/vendor/{anthropic,aws,github,postgres,sentry,slack}.svg` (copied
into `packages/ui/src/components/vendorMarks/`) are the marks of Anthropic, Amazon Web Services,
GitHub, the PostgreSQL Community Association, Sentry and Slack Technologies respectively. Each
SVG carries its source URL and retrieval date. They are used nominatively — to identify the
service an integration connects to — and remain the property of their owners. The AGPL-3.0
licence this software carries grants no rights in those marks, nor in the varic mark.

## Bundled at build time — not in this repository, but inside the shipped app

`apps/desktop/scripts/bundle-*.sh` fetch these at pack time and `extraResources` ships them
inside the `.dmg`. Versions are pinned in those scripts; licences are as each project declares
them at that version.

| Component | Pinned in | Licence |
|---|---|---|
| `@anthropic-ai/claude-code` (the `claude` CLI) | `bundle-claude.sh` | Anthropic's commercial terms — proprietary, redistributed as published on npm |
| `@openai/codex` | `bundle-codex.sh` | Apache-2.0 |
| `@earendil-works/pi-coding-agent` (the `pi` CLI) | `bundle-pi.sh` | MIT |
| ripgrep (`rg`, beside `pi`) | `bundle-pi.sh` | MIT or Unlicense |
| fd (beside `pi`) | `bundle-pi.sh` | MIT or Apache-2.0 |
| CPython (python-build-standalone) | `bundle-python.sh` | PSF License (CPython); MIT (the standalone build tooling) |
| Playwright + Chromium | `bundle-python.sh` | Apache-2.0 (Playwright); BSD-3-Clause (Chromium) |
