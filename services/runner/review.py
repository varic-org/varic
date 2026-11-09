"""The structured sherlock->worker handoff contract, and the two review personas that
read a run: sherlock's pre-map and the architect's review.

Lifted verbatim out of `main.py`; a sibling of it (see `main._seam_module` for why the
import below is indirect). Anything this module needs from main is reached as
`main.<name>` rather than imported by value: `main` stays the namespace of record, so
`runner.main.<name>` keeps resolving for every importer, and every monkeypatch the tests
apply to `main` still reaches this code. That is also why a few names DEFINED here are
still called as `main.<name>` — the tests patch them on `main`, and a bare reference
would bypass that seam.
"""

import dataclasses
import json
import os
import re
import subprocess
import sys

# The one live `main` module object, whichever spelling loaded it first — `runner.main`,
# a flat `import main`, or `__main__`. main.py registers all three up front. Same argument
# as `main._seam_module`: two copies would be two namespaces with two sets of state.
main = sys.modules['runner.main']
# The credential belt both review sites now go through. Reached via the seam so the
# module has ONE identity whichever spelling loaded the runner.
review_gate = main._seam_module('review_gate')
# The dark owned-loop path for the read-only stages (premap here, the rulebook scan
# in scan.py) — same seam argument, one module identity.
review_vendor = main._seam_module('review_vendor')


# ─── Structured sherlock→worker handoff (Enhancement #4) ─────────────────────
#
# Sherlock's pre-map is unstructured prose where facts leak. So sherlock ALSO emits
# a machine-readable contract (a fenced ```json block) which we parse into a
# PreMapHandoff and render deterministically ON TOP of the prose map. Purely additive
# and fail-soft: if the structured part is missing/garbage, the worker gets exactly
# today's prose CODEBASE MAP — never worse than before.
@dataclasses.dataclass
class PreMapHandoff:
    relevant_files: list = dataclasses.field(default_factory=list)
    where_to_change: str = ''
    conventions: list = dataclasses.field(default_factory=list)
    risks: list = dataclasses.field(default_factory=list)
    notes: str = ''


def render_premap_handoff(h: PreMapHandoff) -> str:
    """Format a PreMapHandoff as a compact labeled block, omitting empty fields."""
    lines = ['PRE-MAP (structured handoff from Sherlock — honor these):']
    if h.where_to_change:
        lines.append(f'• Where the change goes: {h.where_to_change}')
    if h.relevant_files:
        lines.append(f'• Relevant files: {", ".join(h.relevant_files)}')
    if h.conventions:
        lines.append(f'• Conventions to follow: {", ".join(h.conventions)}')
    if h.risks:
        lines.append(f'• Risks/gotchas: {", ".join(h.risks)}')
    if h.notes:
        lines.append(f'• Notes: {h.notes}')
    return '\n'.join(lines)


def _handoff_has_content(h: PreMapHandoff) -> bool:
    return any((h.relevant_files, h.where_to_change, h.conventions, h.risks, h.notes))


def _coerce_handoff(data: dict) -> PreMapHandoff:
    """Defensively coerce a parsed dict to PreMapHandoff. Per-field: a missing or
    wrong-typed field becomes empty for THAT field only — never raises, never discards
    the whole object over one bad field."""
    try:

        def _slist(key):
            v = data.get(key)
            return (
                [s.strip() for s in v if isinstance(s, str) and s.strip()]
                if isinstance(v, list)
                else []
            )

        def _sstr(key):
            v = data.get(key)
            return v.strip() if isinstance(v, str) else ''

        return PreMapHandoff(
            relevant_files=_slist('relevant_files'),
            where_to_change=_sstr('where_to_change'),
            conventions=_slist('conventions'),
            risks=_slist('risks'),
            notes=_sstr('notes'),
        )
    except Exception:
        return PreMapHandoff()


def _parse_premap_handoff(out: str) -> PreMapHandoff:
    """Extract the LAST JSON object from sherlock's text output (prefer a fenced ```json
    block; else the last bare {...}) and coerce it. Mirrors _distill_lessons' regex+json
    fail-soft pattern: any error → empty PreMapHandoff(), never raises."""
    try:
        fenced = re.findall(r'```json\s*(\{[\s\S]*?\})\s*```', out)
        if fenced:
            data = json.loads(fenced[-1])
        else:
            objs = re.findall(r'\{[\s\S]*?\}', out)
            if not objs:
                return PreMapHandoff()
            data = json.loads(objs[-1])
        if not isinstance(data, dict):
            return PreMapHandoff()
        return _coerce_handoff(data)
    except Exception:
        return PreMapHandoff()


def assistant_text_for(res, model=None) -> str:
    """THE one way to read a model's prose out of a run_model result, whatever ran it: the
    runtime that ran it reads its own stream (`assistant_text` on every adapter). Dispatch
    was made vendor-aware before parsing was, and each miss looked different -- the fast path
    discarded a paid one-shot, the scan posted JSON-escaped markdown, the pre-map handed the
    worker raw events. '' when nothing parses, so callers keep their raw fallback."""
    lines = getattr(res, 'lines', None)
    if lines is None:
        lines = [getattr(res, 'text', '') or '']
    return main.stream_reader_for(model).assistant_text(lines)


def _assistant_text_from_stream_json(raw_out: str) -> str:
    """Claude's stream-json reader, for callers that hold only the joined text."""
    return main._rt_claude.extract_claude_text([raw_out or ''])


def _sherlock_premap(
    ticket: dict,
    cwd: str,
    model: str,
    base_url: str,
    token: str,
    extra_env: dict | None = None,
    creds: dict | None = None,
    effort: str | None = None,
) -> str:
    """Read-only codebase pre-map (PR 2b). Spawns the sherlock persona to map the parts
    of THIS worktree relevant to the ticket, and returns a concise context pack that the
    caller prepends to the worker prompt. Advisory: any failure/timeout returns '' so the
    run never wedges. Caller guards on _SHERLOCK_PERSONA being non-None.

    Enhancement #4: sherlock is also asked to end with a fenced json handoff; if it parses
    with content we render a structured summary ABOVE the prose map. If not, the worker
    gets exactly today's prose block."""
    raw = ticket.get('raw_markdown', '')
    prompt = (
        f'{main._SHERLOCK_PERSONA}\n\n'
        f'You are pre-mapping the codebase for ticket {ticket.get("id", "?")} before another '
        'agent implements it. You are running headless.\n'
        'Do a READ-ONLY map of the parts of THIS worktree relevant to the ticket below: the key '
        'files involved, where the change belongs, and the existing patterns/conventions the '
        'implementer should follow. Output a concise context pack — no fluff. Do NOT edit any '
        'files. Output ONLY the map.\n\n'
        f'TICKET:\n{raw}\n\n'
        'AFTER the prose map, end your output with a SINGLE fenced ```json block that '
        'summarizes the handoff for the implementer, with EXACTLY these keys:\n'
        '{"relevant_files": ["path", ...], "where_to_change": "<short>", '
        '"conventions": ["...", ...], "risks": ["...", ...], "notes": "<short>"}\n'
        'Use [] / "" for anything you don\'t know. This block must be the LAST thing you print.\n'
    )
    env = {
        **os.environ,
        'NO_COLOR': '1',
        'TERM': 'dumb',
        'DEVTOOLS_URL': base_url,
        'VARIC_RUNNER_TOKEN': token,
        **(extra_env or {}),
    }
    # Read-only allowlist: sherlock maps the worktree but must NOT be able to edit or commit
    # (it runs under --dangerously-skip-permissions; the prompt's "do not edit" is not an
    # enforcement boundary). Read/Grep/Glob let it explore; no Bash/Edit/Write means it
    # cannot mutate the tree and pollute the worker/review diffs.
    # Dark owned-loop path: when this model's provider is proven (enabled_providers)
    # AND the premap surface is switched on (http_surfaces), drive the vendor's HTTP
    # tool loop ourselves with jailed read tools over THIS worktree — the parity fix
    # for the codex dialect, where the Read/Grep/Glob allowlist maps onto nothing but
    # a read-only sandbox. Dark default: exactly today's CLI path.
    vendor = review_vendor.lit_provider_for(model, creds)
    res = None
    try:
        if vendor:
            raw_out, _cost = review_vendor.run_readonly_stage(
                prompt, model, vendor, cwd, creds, main._own_server_mod.call_timeout(model, 180)
            )
            text = raw_out
        else:
            res = main.run_model(
                prompt=prompt,
                model=model,
                base_env=env,
                cwd=cwd,
                creds=creds,
                full_tools=True,
                tools='Read,Grep,Glob',
                timeout=main._own_server_mod.call_timeout(model, 180),
                effort=effort,
            )
            raw_out = res.text
            # Prefer clean assistant prose over the raw stream-json scaffolding; fall
            # back to the raw join if extraction yields nothing (fail-soft — never
            # worse than the historical behavior).
            text = assistant_text_for(res, model)
    except subprocess.TimeoutExpired:
        print(
            f'[varic-runner] Sherlock pre-map: timed out on {ticket.get("id", "?")} — skipping.',
            flush=True,
        )
        return ''
    except Exception as exc:
        # VendorRefused from the owned loop lands here too — advisory stage, same
        # skip surface, and the refusal message names the vendor and the fix.
        print(f'[varic-runner] Sherlock pre-map: errored ({exc!r}) — skipping.', flush=True)
        return ''
    if not text and raw_out.strip():
        runtime = main._runtime_seam.get_runtime(main._catalog.dialect_for(model))
        why = main._runtime_seam.explain_no_text(runtime, getattr(res, 'lines', None))
        if why:
            # The stream is the runtime's own and says why there is no prose: the vendor
            # refused, or the model ended without writing. The raw events are not a map.
            print(f'[varic-runner] Sherlock pre-map: no map — {why} — skipping.', flush=True)
            return ''
        # Extraction yielded nothing from non-empty output. For claude that means a
        # stream-json schema shift; for codex, an event vocabulary change. Either way
        # we fall back to the raw map (never worse than before) but make the silent
        # revert VISIBLE: in this state the structured #4 handoff also won't fire.
        print(
            f'[varic-runner] Sherlock pre-map: could not extract assistant text from '
            f'{main._catalog.dialect_for(model)} output (schema shift?) — using raw map; '
            f'structured handoff disabled.',
            flush=True,
        )
    body = (text or raw_out).strip()
    if not body:
        return ''
    if len(body) > 20000:
        body = body[:20000] + '\n\n[... map truncated at 20k chars ...]'
    prose = (
        'CODEBASE MAP (read-only, from Sherlock — use this to place your change correctly):\n'
        + body
        + '\n\n'
    )
    # Enhancement #4: try the structured handoff. Parse the raw (un-truncated) output so a
    # trailing json block isn't lost to the 20k cut. If it parses with at least one non-empty
    # field, put the deterministic contract on top of the prose map; else return prose as-is.
    try:
        handoff = _parse_premap_handoff(text or raw_out)
        if _handoff_has_content(handoff):
            return render_premap_handoff(handoff) + '\n\n' + prose
    except Exception as exc:
        print(
            f'[varic-runner] Sherlock handoff parse failed ({exc!r}) — using prose map.', flush=True
        )
    return prose


def _architect_review(
    ticket: dict,
    cwd: str,
    diff_base: str,
    model: str,
    base_url: str,
    token: str,
    extra_env: dict | None = None,
    lessons: str = '',
    creds: dict | None = None,
    effort: str | None = None,
    knowledge: str = '',
) -> list[str]:
    """Tier-gated architectural review (PR 2b). Mirrors _bughunter_review but looks for
    ARCHITECTURAL problems — bad boundaries/coupling, broken or inconsistent contracts,
    cross-cutting regressions, scalability/maintainability red flags, violations of
    existing patterns — NOT line-level correctness (bughunter) or style (lint). Advisory:
    any failure/timeout returns []. Caller guards on _ARCHITECT_PERSONA being non-None."""
    diff = subprocess.run(
        ['git', '-C', cwd, 'diff', diff_base, 'HEAD'],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    if not diff.strip():
        return []
    if len(diff) > 60000:
        diff = diff[:60000] + '\n\n[... diff truncated at 60k chars — review the rest later ...]'

    raw = ticket.get('raw_markdown', '')
    accept_raw = ticket.get('acceptance_criteria') or ''
    accept = (
        '\n'.join(f'- {c}' for c in accept_raw) if isinstance(accept_raw, list) else str(accept_raw)
    )
    prompt = (
        f'{main._ARCHITECT_PERSONA}\n\n'
        f'You are reviewing the diff for ticket {ticket.get("id", "?")}. You are running headless.\n'
        'Find ARCHITECTURAL problems ONLY — bad module boundaries or coupling, broken or '
        'inconsistent contracts/interfaces, cross-cutting regressions, scalability or '
        "maintainability red flags, and violations of the codebase's existing patterns. Do NOT "
        'report line-level correctness bugs (a separate reviewer covers those) and do NOT report '
        'style, naming, or formatting — automated lint covers those. Be specific: name the file '
        'and what is structurally wrong, so it can be fixed directly. If you find no real '
        'architectural problem, say so.\n\n'
        + (f'{knowledge}\n\n' if knowledge else '')
        + f'TICKET:\n{raw}\n\n'
        + (f'ACCEPTANCE CRITERIA:\n{accept}\n\n' if accept else '')
        + (
            f'KNOWN RECURRING ISSUES ON THIS PROJECT (check for these):\n{lessons}\n\n'
            if lessons
            else ''
        )
        + 'DIFF UNDER REVIEW:\n```diff\n'
        + diff
        + '\n```\n\n'
        'When done, output EXACTLY this block as the LAST thing you print (machine-parsed):\n'
        '<<<ISSUES>>>\n'
        '<one concrete issue per line, or the single word NONE if there are no architectural problems>\n'
        '<<<END>>>'
    )
    env = {
        **os.environ,
        'NO_COLOR': '1',
        'TERM': 'dumb',
        'DEVTOOLS_URL': base_url,
        'VARIC_RUNNER_TOKEN': token,
        **(extra_env or {}),
    }
    try:
        res = main.run_model(
            prompt=prompt,
            model=model,
            base_env=env,
            cwd=cwd,
            creds=creds,
            full_tools=True,
            timeout=main._own_server_mod.call_timeout(model, 180),
            effort=effort,
        )
    except subprocess.TimeoutExpired as exc:
        # NOT `return []`: an empty list is the reviewer saying it found nothing, and a
        # stage that never answered must not be able to spell that (review_gate's
        # ReviewUnavailable). The caller still proceeds — advisory is advisory — but the
        # run now knows it was UNVERIFIED, which is what the lesson credit turns on.
        raise review_gate.ReviewUnavailable(
            f'architect review timed out on {ticket.get("id", "?")}'
        ) from exc
    except Exception as exc:
        raise review_gate.ReviewUnavailable(f'architect review errored: {exc!r}') from exc
    return review_gate.review_issues(res, model)


def _bughunter_review(
    ticket: dict,
    cwd: str,
    diff_base: str,
    model: str,
    base_url: str,
    token: str,
    extra_env: dict | None = None,
    lessons: str = '',
    creds: dict | None = None,
    effort: str | None = None,
    knowledge: str = '',
) -> list[str]:
    """Tier-gated adversarial review (PR 2a). Spawns the bughunter persona on the
    review model against this ticket's diff and returns concrete correctness issues
    for the existing _fix_attempt loop. Advisory: any failure/timeout returns [] so the
    run never wedges. Caller guards on _BUGHUNTER_PERSONA being non-None.

    `knowledge` is the claim's product-intent block: "does this change fit the product"
    is unanswerable without it. Injected verbatim (it carries its own heading).

    Lives HERE, beside its architect twin, because they drifted once already: the two are
    line-for-line the same shape, and a fix applied to one and not the other is invisible
    while they sit in different files. `main._bughunter_review` still resolves — the seam
    block at the bottom of main.py re-exports it, as it does the twin."""
    diff = subprocess.run(
        ['git', '-C', cwd, 'diff', diff_base, 'HEAD'],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    if not diff.strip():
        return []
    if len(diff) > 60000:
        diff = diff[:60000] + '\n\n[... diff truncated at 60k chars — review the rest later ...]'

    raw = ticket.get('raw_markdown', '')
    accept_raw = ticket.get('acceptance_criteria') or ''
    # acceptance_criteria is a list[str] from the API — render as lines, not a Python repr.
    accept = (
        '\n'.join(f'- {c}' for c in accept_raw) if isinstance(accept_raw, list) else str(accept_raw)
    )
    prompt = (
        f'{main._BUGHUNTER_PERSONA}\n\n'
        f'You are reviewing the diff for ticket {ticket.get("id", "?")}. You are running headless.\n'
        'Find CONCRETE CORRECTNESS bugs ONLY — logic errors, wrong conditions, off-by-one, '
        'missing/unhandled cases, broken contracts, resource leaks, races. Do NOT report style, '
        'naming, formatting, or nits — automated lint already covers those. Be specific: name the '
        'file and what is wrong, so it can be fixed directly. If you find no real correctness bug, '
        'say so.\n\n'
        + (f'{knowledge}\n\n' if knowledge else '')
        + f'TICKET:\n{raw}\n\n'
        + (f'ACCEPTANCE CRITERIA:\n{accept}\n\n' if accept else '')
        + (
            f'KNOWN RECURRING ISSUES ON THIS PROJECT (check for these):\n{lessons}\n\n'
            if lessons
            else ''
        )
        + 'DIFF UNDER REVIEW:\n```diff\n'
        + diff
        + '\n```\n\n'
        'When done, output EXACTLY this block as the LAST thing you print (machine-parsed):\n'
        '<<<ISSUES>>>\n'
        '<one concrete issue per line, or the single word NONE if there are no correctness bugs>\n'
        '<<<END>>>'
    )
    env = {
        **os.environ,
        'NO_COLOR': '1',
        'TERM': 'dumb',
        'DEVTOOLS_URL': base_url,
        'VARIC_RUNNER_TOKEN': token,
        **(extra_env or {}),
    }
    try:
        res = main.run_model(
            prompt=prompt,
            model=model,
            base_env=env,
            cwd=cwd,
            creds=creds,
            full_tools=True,
            timeout=main._own_server_mod.call_timeout(model, 180),
            effort=effort,
        )
    except subprocess.TimeoutExpired as exc:
        # NOT `return []`: an empty list is the reviewer saying it found nothing, and a
        # stage that never answered must not be able to spell that (review_gate's
        # ReviewUnavailable). The caller still proceeds — advisory is advisory — but the
        # run now knows it was UNVERIFIED, which is what the lesson credit turns on.
        raise review_gate.ReviewUnavailable(
            f'bughunter review timed out on {ticket.get("id", "?")}'
        ) from exc
    except Exception as exc:
        raise review_gate.ReviewUnavailable(f'bughunter review errored: {exc!r}') from exc
    return review_gate.review_issues(res, model)
