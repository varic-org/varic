"""The codebase-rulebook scan job (M2): claim a scan, run the auditor over the whole
repo, parse its markdown and report. Posting the terminal result is
`main._post_scan_result` (`post_retry.py`: retried like a job completion).

Lifted verbatim out of `main.py`; a sibling of it (see `main._seam_module` for why the
import below is indirect). Anything this module needs from main is reached as
`main.<name>` rather than imported by value: `main` stays the namespace of record, so
`runner.main.<name>` keeps resolving for every importer, and every monkeypatch the tests
apply to `main` still reaches this code. That is also why a few names DEFINED here are
still called as `main.<name>` — the tests patch them on `main`, and a bare reference
would bypass that seam.
"""

import json
import os
import re
import subprocess
import sys
import threading

import requests

# The one live `main` module object, whichever spelling loaded it first — `runner.main`,
# a flat `import main`, or `__main__`. main.py registers all three up front. Same argument
# as `main._seam_module`: two copies would be two namespaces with two sets of state.
main = sys.modules['runner.main']
_gitfetch = main._seam_module('gitfetch')


# ─── Codebase-rulebook scan (M2) ─────────────────────────────────────────────
# Allowed sections, derived from the auditor.md taxonomy. The scan output is rejected
# if a rule's section is not one of these (keeps the rule set canonical/queryable).
_SCAN_SECTIONS = [
    'stack',
    'file-size',
    'linting',
    'type-checking',
    'tests',
    'components',
    'api',
    'database',
    'assets',
    'commits',
    'ci',
    'naming',
    'imports',
    'error-handling',
    'custom',
]

# Cadence (seconds) for polling /runner/next-scan/. Scans are infrequent and off the
# run-capacity lane, so we poll far slower than the 5s job loop to avoid hammering.
SCAN_POLL_INTERVAL = 30


def _scan_heartbeat_loop(
    scan_id: str, base_url: str, headers: dict, stop_event: threading.Event
) -> None:
    """Bump the scan's heartbeat/lease every 5 minutes while a scan cell runs. Mirrors
    _heartbeat_loop. Best-effort — a failed beat just means the lease may expire and the
    scan gets reclaimed, which is the designed safety net."""
    while not stop_event.wait(timeout=300):
        try:
            requests.post(
                f'{base_url}/api/devtools/runner/scan-heartbeat/',
                headers=headers,
                json={'scan_id': scan_id},
                timeout=10,
            )
        except Exception:
            pass


def _build_scan_prompt() -> str:
    """Compose the auditor scan prompt: the auditor persona body + an instruction to emit
    Markdown rulebook instead of writing CODEBASE_RULEBOOK.md. The auditor.md file is NOT
    modified (the review flow still uses it as-is) — the Markdown contract is layered on top
    here."""
    sections = ', '.join(_SCAN_SECTIONS)
    persona = main._AUDITOR_PERSONA or ''
    return (
        f'{persona}\n\n'
        '=== OUTPUT OVERRIDE FOR THIS RUN (codebase-rulebook auto-generation) ===\n'
        'You are running headless. Do NOT write, create, or edit ANY file — in particular do '
        'NOT write CODEBASE_RULEBOOK.md. You are READ-ONLY. Your ONLY output is a single '
        'Markdown rulebook, emitted as the LAST thing you print, wrapped EXACTLY in these '
        'markers:\n\n'
        '<<<RULEBOOK>>>\n'
        '## section-name\n\n'
        '### rule-key\n\n'
        'Rule description (prescriptive, checkable). Evidence: path/to/file or config key.\n'
        '<<<END>>>\n\n'
        'Markdown format:\n'
        f'- Sections MUST be one of EXACTLY these: {sections}. Use ## headings.\n'
        "- Under each section, list rules as ### headings (kebab-case slug, e.g. 'max-lines').\n"
        "- Each rule body is prescriptive and checkable (e.g. 'Max 300 lines per file' — not "
        "'files should be small'). No essays.\n"
        '- Cite evidence (file path or config key you actually observed) in the rule body.\n'
        '- Be CONSERVATIVE: only emit a rule with real evidence. Drop sections with no rules.\n'
        '- RESPONSIVE IDIOM: if this is a frontend repo, add a `responsive` rule under the '
        '`components` section using these EXACT machine-parsed labels (one per line; cite real '
        'evidence or OMIT the rule entirely):\n'
        '    Styling-stack: <tailwind|shadcn|css-modules|css-in-js|component-lib|vanilla|bespoke-ds> '
        '(from config/deps, not filenames)\n'
        '    Responsive-mechanism: <css-toggle|component-swap|container-query|rn-platform>\n'
        "    Breakpoints: <names+values LIFTED FROM CONFIG, e.g. sm=640px, md=768px; or 'unknown'>\n"
        '    Confidence: <HIGH|MEDIUM|LOW>  (LOW if bespoke/conflicting, or if NO responsive code exists)\n'
        '    Evidence: <config/dep line AND an example file:line you observed>\n'
        '  Do NOT emit a responsive method / how-to-write instruction — the tool derives the method '
        'from the detected stack. Detection ONLY.\n'
        '- Output ONLY the Markdown inside the markers. No prose, no JSON, no trailing '
        'content after <<<END>>>.\n'
        'First explore the repo (configs, then a sample of representative files), then emit the '
        'block. Begin.\n'
    )


_OPEN = r'<{2,3}\s*RULEBOOK\s*>{2,3}'
_SCAN_BLOCK = re.compile(rf'{_OPEN}((?:(?!{_OPEN}).)*?)<{{2,3}}\s*END\s*>{{2,3}}', re.DOTALL)


def _parse_scan_markdown(text: str) -> str | None:
    """Extract the <<<RULEBOOK>>>...<<<END>>> Markdown block.
    Returns the Markdown content (str) on success, or None if the block is missing or garbled.
    Models drop a bracket (`<<<RULEBOOK>>`) and echo the prompt's marker before the block, so
    the brackets are 2-3 each and the LAST non-empty block wins."""
    return next((m.strip() for m in reversed(_SCAN_BLOCK.findall(text)) if m.strip()), None)


def _scan_failure(text: str) -> str:
    """Why a scan saved nothing. An EMPTY block is an answer, not garble (seen: an empty folder
    scanned on OpenAI): it still saves nothing -- a flaky empty answer must never wipe a good
    rulebook -- but the person is told the auditor found nothing, not that it was unreadable."""
    if _SCAN_BLOCK.findall(text):
        return 'the auditor found nothing to write: the repository may have too little code yet'
    return 'could not parse rulebook markdown from auditor output'


def _git(*args: str) -> str:
    return subprocess.run(
        ['git', '-C', main.REPO_ROOT, *args], capture_output=True, text=True, check=False
    ).stdout.strip()


def _scan_baseline(default_branch: str, github_token: str = '') -> str:
    """Settle what the scan reads and return the revision to report for it.

    A clone the runner owns is brought to the default branch's HEAD. Under VARIC_LOCAL_REPO
    the root is the USER'S OWN FOLDER, with their branch and their uncommitted work in it:
    nothing is fetched, checked out or merged there -- ever -- and the scan reads the tree
    as it stands. Both commands below only read (`--no-optional-locks` stops `status` from
    rewriting `.git/index`).

    The local revision is HEAD, with git's own `-dirty` suffix when the tree holds changes
    HEAD does not: the rulebook was learned from files that commit does not contain, and
    stamping it with the bare sha would say otherwise."""
    if main.LOCAL_REPO:
        head = _git('rev-parse', '--verify', '--quiet', 'HEAD')
        if head and _git('--no-optional-locks', 'status', '--porcelain'):
            # 58: the suffix still fits the backend's 64-char column on a sha256 repo.
            return f'{head[:58]}-dirty'
        return head
    _gitfetch.fetch(default_branch, token=github_token, cwd=main.REPO_ROOT)
    for args in (
        ('checkout', default_branch),
        ('merge', '--ff-only', f'origin/{default_branch}'),
    ):
        _git(*args)
    return _git('rev-parse', 'HEAD')


def _run_scan_cell(scan_data: dict, token: str, base_url: str, headers: dict) -> None:
    """Run the codebase-rulebook auditor scan for a claimed scan job (M2). Read-only:
    settles the baseline (`_scan_baseline`: the default branch's HEAD in a clone the runner
    owns, the tree as it stands in the user's own folder), runs the auditor (Read/Grep/Glob
    only), parses the marker-Markdown block, and POSTs system_md. ANY failure POSTs ok:false
    so the backend marks the scan failed (never leaves it 'scanning')."""
    scan_id = scan_data.get('scan_id', '')
    default_branch = main._creds.default_branch(scan_data, main.LOCAL_REPO or main.REPO_ROOT)
    if not scan_id:
        return
    if main._AUDITOR_PERSONA is None:
        main._post_scan_result(
            base_url, headers, scan_id, ok=False, error='auditor persona unavailable'
        )
        return
    # The harness's `auditor` slot is the scan's model; none is a scan nobody chose a model
    # for, refused rather than run on Claude (R577).
    scan_model = (scan_data.get('agent_models') or {}).get('auditor') or ''
    if not scan_model:
        main._post_scan_result(
            base_url, headers, scan_id, ok=False, error='no model is selected for this scan'
        )
        return

    stop_event = threading.Event()
    hb = threading.Thread(
        target=_scan_heartbeat_loop,
        args=(scan_id, base_url, headers, stop_event),
        daemon=True,
    )
    hb.start()
    try:
        env = {
            **os.environ,
            'NO_COLOR': '1',
            'TERM': 'dumb',
            'DEVTOOLS_URL': base_url,
            'VARIC_RUNNER_TOKEN': token,
        }
        # The auditor runs `claude -p`, which needs the project's Claude credential
        # in its env exactly like the job worker. Centralized in apply_claude_auth:
        # subscription→CLAUDE_CODE_OAUTH_TOKEN (no api key), api_key→ANTHROPIC_API_KEY.
        # Without this the scan dies instantly with apiKeySource:none / "Not logged in".
        try:
            creds = main._fetch_credentials(base_url, headers)
        except main._creds.Refused as exc:
            main._post_scan_result(base_url, headers, scan_id, ok=False, error=str(exc)[:500])
            return
        main.apply_claude_auth(env, creds)
        head_commit = _scan_baseline(default_branch, (creds or {}).get('github_token') or '')
        # The scan reads the WHOLE repo, and until now it was the one stage whose
        # model nobody could choose — hardcoded SONNET, straight to the Claude
        # adapter, bypassing the catalog entirely. So a project connected only to
        # OpenAI still reached for Anthropic here.
        #
        # It now takes its model from the harness's `auditor` slot (the persona this
        # stage has always used, read above) and dispatches like every other stage.
        # Dark owned-loop path (see review_vendor.py): a proven provider plus the lit
        # premap surface runs the scan through the vendor's HTTP tool loop with jailed
        # read tools over REPO_ROOT. Dark default: exactly today's CLI path.
        review_vendor = main._seam_module('review_vendor')
        vendor = review_vendor.lit_provider_for(scan_model, creds)
        try:
            if vendor:
                assistant_text, loop_cost = review_vendor.run_readonly_stage(
                    _build_scan_prompt(), scan_model, vendor, main.REPO_ROOT, creds, 900
                )
                cost = loop_cost or 0.0
            else:
                # In the user's own folder the repo's hooks, MCP servers and plugins are
                # live config that can write there; a scan that only reads loads none.
                quiet = {'ambient_flag': main.bare_mode_flag(env)} if main.LOCAL_REPO else {}
                res = main.run_model(
                    prompt=_build_scan_prompt(),
                    model=scan_model,
                    cwd=main.REPO_ROOT,
                    base_env=env,
                    creds=creds,
                    full_tools=True,
                    tools='Read,Grep,Glob',
                    timeout=900,  # 15 min — matches the backend scan lease
                    **quiet,
                )
                out = res.text
                # The auditor's emitted text rides inside the runtime's OWN event
                # stream — Claude's stream-json 'assistant' events, codex's
                # item.completed agent_message items. Decode per dialect so the marker
                # regex sees the real output: running the Claude decoder over codex
                # JSONL returns '' and the raw-stream fallback would match the marker
                # INSIDE the JSON string value, posting backslash-escaped markdown as
                # the rulebook. Metrics likewise go through the dialect-aware
                # _metrics_for (the Claude parser reads codex output as a fabricated
                # $0.00). Fall back to the raw stream if no events parse.
                assistant_text = main.assistant_text_for(res, scan_model) or out
                metrics = main._metrics_for(res.lines, scan_model)
                cost = metrics.get('cost_usd') or 0.0
        except subprocess.TimeoutExpired:
            main._post_scan_result(base_url, headers, scan_id, ok=False, error='scan timed out')
            return
        except main._stop_mod.RunInterrupted as exc:
            # The CLI was ended (silent for too long, or a vendor error that will not heal).
            main._post_scan_result(base_url, headers, scan_id, ok=False, error=exc.message)
            return

        system_md = _parse_scan_markdown(assistant_text)
        if system_md is None:
            main._post_scan_result(
                base_url,
                headers,
                scan_id,
                ok=False,
                cost_usd=cost,
                error=_scan_failure(assistant_text),
            )
            return
        main._post_scan_result(
            base_url,
            headers,
            scan_id,
            ok=True,
            head_commit=head_commit,
            system_md=system_md,
            cost_usd=cost,
        )
    except Exception as exc:
        main._post_scan_result(base_url, headers, scan_id, ok=False, error=f'{exc!r}'[:500])
    finally:
        stop_event.set()


def _scan_assistant_text(stream_json: str) -> str:
    """Concatenate the assistant text from a claude stream-json transcript so marker blocks
    that were JSON-escaped inside 'assistant' events are recovered as plain text. Returns ''
    if nothing parses (caller falls back to the raw stream)."""
    parts = []
    for line in stream_json.splitlines():
        line = line.strip()
        if not line.startswith('{'):
            continue
        try:
            evt = json.loads(line)
        except (ValueError, json.JSONDecodeError):
            continue
        if evt.get('type') != 'assistant':
            continue
        content = (evt.get('message') or {}).get('content') or []
        for block in content:
            if isinstance(block, dict) and block.get('type') == 'text':
                parts.append(block.get('text', ''))
    return ''.join(parts)


def _poll_and_dispatch_scan(executor, token: str, base_url: str, headers: dict):
    """Poll /runner/next-scan/; if a scan is claimed, submit _run_scan_cell to the scan
    executor and return the Future. Returns None when there's nothing to do (204) or the
    poll fails. Never raises — a scan must never take down the job loop."""
    if main._AUDITOR_PERSONA is None:
        return None
    try:
        r = requests.get(
            f'{base_url}/api/devtools/runner/next-scan/',
            headers=headers,
            timeout=10,
        )
    except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
        return None
    if r.status_code != 200:
        return None
    try:
        data = r.json()
    except ValueError:
        return None
    if not data.get('scan_id'):
        return None
    print(f'[varic-runner] Claimed rulebook scan {data["scan_id"]} — dispatching.', flush=True)
    return executor.submit(_run_scan_cell, data, token, base_url, headers)
