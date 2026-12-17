"""The fast path: decide whether a ticket is a single one-shot edit rather than a
full agent loop, and run it if it is.

Lifted verbatim out of `main.py`; a sibling of it (see `main._seam_module` for why the
import below is indirect). Anything this module needs from main is reached as
`main.<name>` rather than imported by value: `main` stays the namespace of record, so
`runner.main.<name>` keeps resolving for every importer, and every monkeypatch the tests
apply to `main` still reaches this code. That is also why a few names DEFINED here are
still called as `main.<name>` — the tests patch them on `main`, and a bare reference
would bypass that seam.
"""

import os
import re
import subprocess
import sys

# The one live `main` module object, whichever spelling loaded it first — `runner.main`,
# a flat `import main`, or `__main__`. main.py registers all three up front. Same argument
# as `main._seam_module`: two copies would be two namespaces with two sets of state.
main = sys.modules['runner.main']


# ─── Fast path: one-shot edit for simple tickets (skips the agent loop) ───────

# Tickets that scaffold/create new code or do design-heavy multi-point work need the
# agent loop — the single-shot fast path can't reliably create-a-file-and-wire-it
# (GE-121 proved this: the one-shot left the modal un-rendered). A small edit to
# EXISTING code (disable a button, add a guard, remove an element) is fast-path-safe.
_COMPLEX_SIGNALS = (
    'create a new',
    'create new',
    'build a new',
    'new component',
    'new modal',
    'new page',
    'new file',
    'scaffold',
    'from scratch',  # scaffolding
    'redesign',
    'refactor',
    'rework',
    'overhaul',
    'rebuild',  # design-heavy
    'multiple files',
    'end-to-end',
    'wire it',
    'wire up',  # multi-point
)


def _route_ticket(ticket: dict, ranked_files: list) -> str:
    """Return 'simple' (fast-path eligible) or 'complex' (needs the agent loop).

    Intent-based: route by what the ticket DOES, not by how many files mention its
    terms. The old 'matched >3 files → complex' rule mis-sent small edits to the loop
    (GE-124 'disable a button' matched 'Edit' everywhere → 41-turn loop). A small,
    well-scoped edit to existing code is fast-path-safe; create/scaffold/redesign
    work stays on the loop, which can iterate + self-verify the wiring."""
    raw = (ticket.get('raw_markdown', '') or '').lower()
    if ticket.get('type') == 'fullstack':
        return 'complex'  # usually spans files and may need a migration
    if any(sig in raw for sig in _COMPLEX_SIGNALS):
        return 'complex'
    if not ranked_files:
        return 'complex'  # nothing located → let the loop explore (no target to hand the one-shot)
    return 'simple'


def _fast_path_prompt(ticket: dict, files: list[tuple[str, str]]) -> str:
    tid = ticket['id']
    raw = ticket.get('raw_markdown', '')
    file_blocks = '\n\n'.join(f'### FILE: {path}\n```\n{content}\n```' for path, content in files)
    return (
        f'You are implementing ONE well-scoped ticket in a single shot. You have NO tools — '
        f'you cannot read or edit files. The relevant files are given below IN FULL. Output ONLY '
        f'the changes in the exact format specified — no explanation, no prose.\n\n'
        f'TICKET {tid}:\n{raw}\n\n'
        f'{main._worker_context_text()}\n\n'
        f'CURRENT FILES:\n{file_blocks}\n\n'
        'OUTPUT FORMAT — emit one or more operations and nothing else:\n\n'
        'To create a new file:\n'
        '###CREATE### <path>\n<full file content>\n###ENDFILE###\n\n'
        'To edit an existing file (the OLD block must be copied EXACTLY from the file above, '
        'including indentation, and must appear exactly once in that file):\n'
        '###EDIT### <path>\n###OLD###\n<exact existing snippet>\n###NEW###\n<replacement>\n###ENDFILE###\n\n'
        'Rules:\n'
        '- Make the SMALLEST change that satisfies the ticket. Touch only what the ticket needs.\n'
        '- Follow the project rules above (colors via tokens, no direct @chakra-ui in pages, etc.).\n'
        '- If you genuinely cannot complete this without exploring files not shown, output exactly '
        '###CANNOT### and nothing else.'
    )


def _strip_code_fence(text: str) -> str:
    """Remove a single wrapping markdown code fence (```lang … ```) if the model
    wrapped the whole block in one. Only strips when the first non-blank line is an
    opening fence AND the last non-blank line is a closing fence — otherwise a no-op,
    so legitimate content is never mangled. (Models sometimes emit ```tsx … ``` around
    a CREATE body, which then lands verbatim in the file and breaks the build.)"""
    lines = text.split('\n')
    i = 0
    while i < len(lines) and lines[i].strip() == '':
        i += 1
    j = len(lines) - 1
    while j >= 0 and lines[j].strip() == '':
        j -= 1
    if i < j and re.match(r'^```[\w-]*$', lines[i].strip()) and lines[j].strip() == '```':
        return '\n'.join(lines[i + 1 : j])
    return text


def _parse_fast_path_ops(text: str) -> list[dict] | None:
    """Parse ###CREATE###/###EDIT### blocks. Returns None to signal fallback
    (explicit ###CANNOT###, or no parseable ops)."""
    if '###CANNOT###' in text:
        return None
    ops = []
    for m in re.finditer(r'###CREATE###[ \t]*(\S+)\n(.*?)\n###ENDFILE###', text, re.DOTALL):
        ops.append(
            {'kind': 'create', 'path': m.group(1).strip(), 'content': _strip_code_fence(m.group(2))}
        )
    for m in re.finditer(
        r'###EDIT###[ \t]*(\S+)\n###OLD###\n(.*?)\n###NEW###\n(.*?)\n###ENDFILE###', text, re.DOTALL
    ):
        ops.append(
            {
                'kind': 'edit',
                'path': m.group(1).strip(),
                'old': m.group(2),
                'new': _strip_code_fence(m.group(3)),
            }
        )
    return ops or None


def _apply_fast_path_ops(ops: list[dict], cwd: str) -> bool:
    """Validate ALL ops, then apply atomically. Returns False (→ fallback) if any
    op can't be applied cleanly; on False, no files are modified."""
    # Validate first (no writes yet). Build the final content for each file in memory.
    edits_by_file: dict[str, str] = {}
    creates: list[tuple[str, str]] = []
    for op in ops:
        abspath = os.path.join(cwd, op['path'])
        if op['kind'] == 'create':
            if os.path.exists(abspath):
                return False  # "create" but file exists → ambiguous, fall back
            creates.append((abspath, op['content']))
        else:  # edit
            if abspath not in edits_by_file:
                if not os.path.isfile(abspath):
                    return False
                with open(abspath) as f:
                    edits_by_file[abspath] = f.read()
            content = edits_by_file[abspath]
            if content.count(op['old']) != 1:
                return False  # not found, or ambiguous → fall back
            edits_by_file[abspath] = content.replace(op['old'], op['new'], 1)

    # All valid → write.
    for abspath, content in edits_by_file.items():
        with open(abspath, 'w') as f:
            f.write(content)
    for abspath, content in creates:
        os.makedirs(os.path.dirname(abspath), exist_ok=True)
        with open(abspath, 'w') as f:
            f.write(content)
    return True


def _run_fast_path(
    ticket: dict,
    cwd: str,
    files: list[tuple[str, str]],
    model: str,
    extra_env: dict | None = None,
    creds: dict | None = None,
    effort: str | None = None,
) -> main.WorkerResult | None:
    """Single-shot edit for a simple ticket. Returns a WorkerResult on success, a BLOCKED
    one when the model is stuck (a loop, or the bare placeholder `<reason>`), or None to
    signal the caller should fall back to the full agent loop.

    extra_env is the caller's already-auth-injected child env (apply_claude_auth
    ran on it upstream). It MATTERS: on desktop/local the Claude credential
    arrives per-run in that dict, never in os.environ, so a fast path reading
    only os.environ had no credential at all — and then picked its ambient-config
    flag off an env with no credential in it. Passing it through is what makes
    "the one-shot path works under subscription auth" (R82) true off the cloud
    box, where the key happens to be in the process env."""
    tid = ticket['id']
    # An extension ENVELOPE never one-shots. The fast path makes one `git add -A` commit
    # with no Varic-Mark trailer, and the envelope's whole contract is one trailered
    # commit per mark (EVIDENCE_THROUGH_PLAN §4) — a fused commit strands every mark's
    # attribution at once. Reaching here means the full agent already produced no
    # changes; the honest outcome for an envelope is "no commits, ledger says so",
    # never a mystery commit.
    if str(tid).startswith('EXT-'):
        return None
    prompt = _fast_path_prompt(ticket, files)
    # Jailed env (Slice 2, QM_SLICE_2_AUTH_AND_JAIL.md): no tools ⟹ no git/npm in the
    # child, so the full HOME jail is safe here. bare_mode_flag picks --bare only when
    # an API key is in the child env — hardcoded --bare silently failed every
    # subscription-auth fast path (--bare never reads OAuth; MULTI_RUNTIME §8).
    # DISPATCH: the model here comes straight off the HARNESS (worker_model /
    # review_model), so calling the Claude adapter directly meant a GPT worker
    # would have run `claude --model gpt-6.2-sol`. Latent only because
    # RUNNABLE_RUNTIMES still blocks GPT harnesses — it goes live the moment that
    # gate widens, which is exactly when nobody would be looking for it.
    #
    # The ambient flag is computed from the SOURCE env rather than the jailed one:
    # claude_child_env passes ANTHROPIC_API_KEY through, so the answer is identical,
    # and it lets run_model own the jail. (run_model drops the flag for codex, which
    # has no equivalent.)
    try:
        res = main.run_model(
            prompt=prompt,
            model=model,
            cwd=cwd,
            tools='',
            creds=creds,
            extra_env=extra_env,
            timeout=180,
            stream=False,
            effort=effort,
            ambient_flag=main.bare_mode_flag({**os.environ, **(extra_env or {})}),
        )
    except subprocess.TimeoutExpired:
        print(f'[varic-runner] Ticket {tid}: fast-path timed out → fallback.', flush=True)
        return None

    # Pull the assistant text AND the run metrics out of the stream events, PER
    # DIALECT — the model here comes off the harness, so this may be a codex run
    # whose output is `item.completed`/`agent_message` JSONL, not Claude's
    # stream-json. Parsing one runtime's output with the other's regex silently
    # yields empty text (→ a full one-shot spent, then always discarded) and a
    # fabricated $0.0000. The fast path captures output (it isn't streamed to the
    # journal like the agent loop), so we surface the cost here.
    out_text = main.assistant_text_for(res, model)
    metrics = main._metrics_for(res.lines, model)
    metrics['route'] = 'fast-path'
    cost = metrics.get('cost_usd')
    cost_str = f'${cost:.4f}' if cost is not None else 'unreported'

    stuck = main._degenerate.answer_failure(out_text)
    if stuck:
        print(f'[varic-runner] Ticket {tid}: fast-path answer was not one — {stuck}', flush=True)
        return main.WorkerResult(
            ticket=ticket,
            status='BLOCKED',
            files=[],
            notes=stuck,
            metrics=metrics,
            error_kind='infra',
            error_message=stuck,
        )
    ops = _parse_fast_path_ops(out_text)
    if not ops:
        print(
            f'[varic-runner] Ticket {tid}: fast-path declined/unparseable (cost {cost_str}) → fallback.',
            flush=True,
        )
        return None
    if not _apply_fast_path_ops(ops, cwd):
        print(
            f'[varic-runner] Ticket {tid}: fast-path edits did not apply cleanly (cost {cost_str}) → fallback.',
            flush=True,
        )
        return None
    if not main._git(['-C', cwd, 'status', '--porcelain'], check=False).stdout.strip():
        print(
            f'[varic-runner] Ticket {tid}: fast-path edits changed nothing → fallback.', flush=True
        )
        return None
    base = main._git(['-C', cwd, 'rev-parse', 'HEAD'], check=False).stdout.strip()
    msg = main._pr_naming_mod.commit_message(ticket, ticket.get('agent') or 'fast-path')
    key = main._pr_naming_mod.ticket_key(ticket)
    head, kind, hook, out = main._worktree_home.commit(cwd, [msg], key)
    if not head:
        # Never IMPLEMENTED over a refused commit: HEAD~1..HEAD would list the PREVIOUS
        # commit's files. A hook's rejection is the AI's to fix ('agent'); else 'infra'.
        kind, note = main._nochange.commit_failed(kind, hook, out)
        print(f'[varic-runner] Ticket {tid}: fast-path commit failed — {note}', flush=True)
        return main.WorkerResult(ticket=ticket, status='BLOCKED', files=[], notes=note,
                                 metrics=metrics, error_kind=kind, error_message=note)  # fmt: skip
    changed = subprocess.run(
        ['git', '-C', cwd, 'diff', '--name-only', base, 'HEAD'],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.split()
    if not changed:
        print(
            f'[varic-runner] Ticket {tid}: fast-path produced no commit (cost {cost_str}) → fallback.',
            flush=True,
        )
        return None
    print(
        f'[varic-runner] Ticket {tid}: fast-path DONE ({len(ops)} op(s), {len(changed)} file(s), cost {cost_str}).',
        flush=True,
    )
    return main.WorkerResult(
        ticket=ticket, status='IMPLEMENTED', files=changed, notes='fast-path', metrics=metrics
    )
