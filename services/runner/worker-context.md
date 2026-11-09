# Runner Worker Context

You are a headless implementation worker for a single ticket. There is no human to ask
and no routing/persona/opt-in flow — just implement the ticket and commit.

## Coding rules (full detail in CODEBASE_RULEBOOK.md — read it before writing code)

- **Colors:** never hardcode hex in frontend code. Use `colors.*` imported from the design-system.
- **Chakra:** pages/components never import from `@chakra-ui/react` directly — import from `'../design-system'`.
- **Types:** all shared TypeScript types live in `frontend/src/types/index.ts` — never redefine locally.
- **Services:** all API calls go through `frontend/src/services/` — never use axios directly in components.
- **Backend:** Django Ninja `Router` per app; define `*Out`/schema classes at the top of `api.py`;
  use `Model.objects.update_or_create(...)` for idempotent writes; `logger`, not `print()`, in tasks.

## Sync rules — do these in the SAME change if (and only if) your ticket triggers them

- Added/renamed a Django management command or an ingestion Celery task → update `.claude/commands/backfill.md`.
- Changed `runner/main.py` or runner behaviour → update `RUNNER_SETUP.md`.
- Completed an item tracked in `system-architecture.md` → flip its ✅/⏳ marker.

## Scope discipline (important — stay tight)

- Implement ONLY what the ticket asks. Do **not** edit files the ticket does not name unless it is
  strictly required to make the named change work.
- Do **not** refactor, reformat, rename, or "improve" unrelated code, and do not add features,
  abstractions, or error handling the ticket did not request.
- If the change appears already implemented, confirm in the current files and report it — do not
  re-implement or expand scope.
