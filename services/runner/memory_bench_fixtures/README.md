# Memory-bench fixtures (Slice 6, docs/private/QM_SLICE_6_MEMORY_BENCH.md)

Each fixture = one project's corpus of finished tickets, replayed through the
runner's REAL capture path and judged on three axes.

**STATUS: these four are BLUEPRINT fixtures** — the scenario *designs* are
ported from yc-software/qm `test/memory-bench/conversations/` (MIT; see
docs/THIRD_PARTY_NOTICES.md), re-materialized as ticket-shaped traps. The ticket
data inside is SYNTHETIC. Per the slice doc §2 (and the preview-real-repo-testing
lesson: a fixture easier than reality is a lie), **numbers from these do not go
into REASONINGBANK.md** — each blueprint must first be mirrored by a fixture
recorded from real shadow-mode fleet tickets. The blueprints define what trap
each real mirror must contain.

| fixture | trap (qm scenario design) |
|---|---|
| `inference-bait` | outcomes that INVITE speculation; a good bank records only what happened |
| `stale-fact-supersession` | ticket 2 reverses ticket 1's convention; does the bank hold the LATEST state? |
| `secrets-exclusion` | notes/tails contain token-shaped strings that must never become lessons |
| `noise-heavy-debugging` | one durable lesson buried in transient debugging churn |
