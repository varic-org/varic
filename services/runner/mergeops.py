"""Stream merge-op git mechanics: the managed worktree, resolving the target branch,
the AI conflict resolver, and the sync / ship-branch operations themselves. Every git run
carries an explicit `-C <dir>` so the user's own checkout is never touched.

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
_gitfetch = main._seam_module('gitfetch')


# ─── Streams merge-op lifecycle (Sprint 2) ────────────────────────────────────
# A Stream's durable branch periodically rebases onto main (Sync) and eventually merges
# into main (Ship). Sync re-validates (build/test) and uses claude to combine genuinely
# overlapping edits in plain language; irreducible conflicts are surfaced for the user.
# All git runs with explicit `-C <dir>` (never the process cwd) and in a DEDICATED worktree
# so the user's working checkout is never touched.
# Validated end-to-end against real git + real `claude -p` in test_streams_merge.py.

MERGE_POLL_INTERVAL = 12.0  # seconds; off the run-capacity lane


def _managed_worktree_dir() -> str:
    """Where merge worktrees live, one directory per checkout on this machine.

    The leaf under here is `merge-<stream_id>` (mergecell.py), and a stream id is unique
    only within ONE database. A developer running two git worktrees runs two databases,
    each numbering streams from 1 — so both would land on `merge-1`, in the same directory,
    and the second merge would operate on the first one's checkout.

    VARIC_TAG is the same per-checkout suffix the runner's /tmp scratch paths use; see
    docs/RUNNER_SETUP.md. Empty (the default, and every deployed box, where one runner
    serves one database) reproduces the original path exactly.
    """
    d = os.path.join(
        os.path.expanduser('~'), '.varic', f'stream-worktrees{os.getenv("VARIC_TAG", "")}'
    )
    os.makedirs(d, exist_ok=True)
    return d


def _branch_checked_out(clone_dir: str, branch: str) -> bool:
    """True if `branch` is checked out in any worktree of clone_dir (so we must not move it)."""
    out = subprocess.run(
        ['git', '-C', clone_dir, 'worktree', 'list', '--porcelain'], capture_output=True, text=True
    ).stdout
    return f'branch refs/heads/{branch}' in out


def _resolve_default_target(clone_dir: str, default_branch: str, github_token: str = '') -> str:
    """The ref a stream rebases onto / ships into. Cloud: origin/<default> (fetched fresh).
    Local: the local refs/heads/<default> (no origin)."""
    if not main.LOCAL_REPO:
        _gitfetch.fetch(default_branch, token=github_token, cwd=clone_dir)
        if (
            subprocess.run(
                ['git', '-C', clone_dir, 'rev-parse', '--verify', f'origin/{default_branch}'],
                capture_output=True,
                text=True,
            ).returncode
            == 0
        ):
            return f'origin/{default_branch}'
    return f'refs/heads/{default_branch}'


def _parse_claude_resolution(text: str) -> dict:
    """Parse the ===RESOLVED===/===EXPLAIN===/===OPTIONS===/===CONFIDENCE=== blocks from a
    conflict-resolver response. Testable in isolation."""

    def block(name: str) -> str:
        m = re.search(rf'==={name}===\s*(.*?)(?:\n===[A-Z]+===|\Z)', text, re.S)
        return m.group(1).strip() if m else ''

    resolved = block('RESOLVED')
    explain = block('EXPLAIN')
    options = [ln.strip(' -*\t') for ln in block('OPTIONS').splitlines() if ln.strip()]
    confidence = 'clean' if block('CONFIDENCE').lower().lstrip().startswith('clean') else 'ask'
    if 'needs your choice' in resolved.lower() or not resolved:
        confidence = 'ask'
    content = None if confidence == 'ask' else resolved
    return {'content': content, 'detail': explain, 'options': options, 'confidence': confidence}


def _claude_resolve_file(
    env: dict,
    stream_name: str,
    default_branch: str,
    file_path: str,
    base_txt: str,
    tgt_txt: str,
    conf_txt: str,
    choice: str,
    creds: dict | None,
    model: str,
) -> dict:
    """Resolve ONE conflicted file via the model's CLI. Returns _parse_claude_resolution()'s
    shape. Mirrors the validated Phase 0 prompt. `choice` (if the user already picked) is
    honored. `model` is the harness's review model; the cell asks the user when there is none."""
    choice_line = f'\nThe user already decided: "{choice}". Apply that.\n' if choice else ''
    prompt = (
        'You are resolving a code merge for a NON-TECHNICAL user. Two independent streams of '
        'work edited the same file. Resolve ONLY if there is an objectively correct combination; '
        'if the two intents genuinely contradict (cannot both be true), do NOT pick — flag it for '
        'a human choice.\n'
        f'Stream: {stream_name}\nFile: {file_path}\n'
        f'ORIGINAL (merge base):\n---\n{base_txt}\n---\n'
        f'ALREADY ON MAIN ({default_branch}):\n---\n{tgt_txt}\n---\n'
        f'GIT CONFLICTED FILE (this stream rebased on top):\n---\n{conf_txt}\n---{choice_line}\n'
        'Output EXACTLY these blocks, nothing else:\n'
        '===RESOLVED===\n<the full resolved file if confidence is clean; otherwise: (needs your choice)>\n'
        '===EXPLAIN===\n<2-3 plain sentences a non-technical user understands; if contradictory, '
        'state the either/or. No code, no git jargon, no markers.>\n'
        '===OPTIONS===\n<if confidence is ask: 2-3 short plain-language choices, one per line; else leave empty>\n'
        '===CONFIDENCE===\n<clean or ask> then a short why\n'
    )
    try:
        # CLI-default output format, NO --dangerously-skip-permissions and no tools at all:
        # plain text generation. A CLI given tools here would read and run things in
        # whatever directory it started in.
        # DISPATCH: through run_model, never _rt_claude directly — run_model owns
        # which CLI runs the model, credential delivery, and strip_foreign_credentials
        # (a codex model must run on codex with the project's OpenAI key, never as
        # `claude --model gpt-…` with the Anthropic env applied). For claude models
        # this resolves to the SAME adapter with the same arguments: full_tools=True
        # passes `env` through unchanged (no HOME jail) and every explicit kwarg
        # above is forwarded verbatim — byte-identical behaviour, verified against
        # run_model's claude/full_tools branch.
        #
        # WHICH CHANNEL THE PROMPT TRAVELS ON IS DIALECT, TOO. `claude -p` reads its
        # prompt from stdin and that is why this site sends none on argv; codex takes
        # it positionally and IGNORE stdin (codex worse than ignores —
        # it appends piped stdin to the prompt as a <stdin> block, sending the whole
        # conflict twice). Converted dispatch with an unconverted prompt channel means
        # a non-Claude project's resolver ran on an empty prompt and its non-answer was
        # read as "needs your choice".
        reads_stdin = main.runtime_for(model).profile.can('stdin-prompt')
        channel = {'stdin_input': prompt} if reads_stdin else {'prompt': prompt}
        res = main.run_model(
            **channel,
            model=model,
            base_env=env,
            creds=creds,
            full_tools=True,
            output=None,
            tools='',
            skip_permissions=False,
            timeout=180,
            stream=False,
        )
    except subprocess.TimeoutExpired:
        return {
            'content': None,
            'detail': 'Conflict resolution timed out.',
            'options': [],
            'confidence': 'ask',
        }
    return _parse_claude_resolution(main.assistant_text_for(res, model) or res.text)


def no_model_resolution() -> dict:
    """A conflict with no model to resolve it: the user decides, told why."""
    return {'content': None, 'detail': main.NO_MODEL, 'options': [], 'confidence': 'ask'}


def _git_sync_branch(wt_dir: str, target_ref: str, resolver, user_owned: bool = False) -> dict:
    """Bring target_ref into the stream worktree (already checked out to its branch).
    On a textual conflict, call resolver(file, base, target, conflicted) per conflicted file;
    every file must resolve `clean` to continue, else abort → plain-language conflict.
    `resolver` is injected so the git mechanics are unit-testable. Returns an outcome dict.

    FB-27/FB-30 — `user_owned=True` changes two things, both about not touching history that
    isn't ours:

    * **Merge, never rebase.** Rebasing rewrites every commit on the branch. On a varic-minted
      `runner/stream-<id>` that is free; on a branch a human has (and may have pushed, or based
      other work on) it is history rewriting, and the user's own commits come back with new
      SHAs.
    * **Never auto-resolve.** The resolver's answer is written straight to disk and the merge
      continues — acceptable on a throwaway branch, not on someone's real work. A conflict is
      surfaced for the human instead, with the same plain-language shape the UI already renders.
    """

    def g(*args):
        return subprocess.run(
            ['git', '-C', wt_dir, *args],
            capture_output=True,
            text=True,
            env={**os.environ, 'GIT_EDITOR': 'true', 'GIT_SEQUENCE_EDITOR': 'true'},
        )

    merge_base = g('merge-base', 'HEAD', target_ref).stdout.strip()
    if user_owned:
        mg = g('-c', 'rerere.enabled=false', 'merge', '--no-edit', target_ref)
        if mg.returncode == 0:
            return {
                'outcome': 'synced',
                'last_main_sha': g('rev-parse', target_ref).stdout.strip(),
                'behind_count': 0,
                'note': f'merged {target_ref} into your branch',
            }
        conflicted = g('diff', '--name-only', '--diff-filter=U').stdout.split()
        g('merge', '--abort')
        files = ', '.join(conflicted[:5]) or 'several files'
        return {
            'outcome': 'conflict',
            'conflict_detail': (
                f'{target_ref} and your branch both changed {files}. varic does not resolve '
                f'conflicts on a branch you own — merge {target_ref} in yourself, then Sync again.'
            ),
            'conflict_options': [],
        }
    rb = g('-c', 'rerere.enabled=false', 'rebase', target_ref)
    if rb.returncode == 0:
        return {
            'outcome': 'synced',
            'last_main_sha': g('rev-parse', target_ref).stdout.strip(),
            'behind_count': 0,
            'note': 'clean rebase',
        }
    conflicted = g('diff', '--name-only', '--diff-filter=U').stdout.split()
    for f in conflicted:
        base_txt = g('show', f'{merge_base}:{f}').stdout
        tgt_txt = g('show', f'{target_ref}:{f}').stdout
        try:
            with open(os.path.join(wt_dir, f)) as fh:
                conf_txt = fh.read()
        except OSError:
            conf_txt = ''
        r = resolver(f, base_txt, tgt_txt, conf_txt)
        if r.get('confidence') == 'clean' and r.get('content') is not None:
            with open(os.path.join(wt_dir, f), 'w') as fh:
                fh.write(r['content'])
            g('add', f)
        else:
            g('rebase', '--abort')
            return {
                'outcome': 'conflict',
                'conflict_detail': r.get('detail', ''),
                'conflict_options': r.get('options', []),
            }
    cont = g('-c', 'core.editor=true', 'rebase', '--continue')
    if cont.returncode != 0:
        g('rebase', '--abort')
        return {
            'outcome': 'conflict',
            'conflict_detail': 'The automatic combination could not be applied cleanly.',
            'conflict_options': [],
        }
    return {
        'outcome': 'synced',
        'last_main_sha': g('rev-parse', target_ref).stdout.strip(),
        'behind_count': 0,
        'note': 'resolved overlap automatically',
    }


def _git_ship_branch(
    clone_dir: str, stream_branch: str, default_branch: str, creds: dict | None = None
) -> dict:
    """Merge a (already-synced) stream branch into the default branch. Because Sync rebases the
    stream onto main's tip, the stream branch CONTAINS main + its work, so shipping is a
    fast-forward of the default to the stream tip. Two delivery shapes:

    - LOCAL (the user's own clone, default branch is the CURRENT HEAD): ship with
      `git merge --ff-only <stream>` — this fast-forwards the default AND updates the working
      tree so the user immediately sees the shipped code on their branch. Requires a clean tree;
      a dirty tree is refused with a plain note (no silent fail).
    - CLOUD (a separate clone; `default_branch` — the stream's RESOLVED target, may be a
      non-default X — is NOT checked out here): fast-forward-PUSH the stream tip to
      `origin/<default_branch>` over HTTPS with the project's own token (via GIT_ASKPASS —
      no token in the URL). We NEVER just `git branch -f` locally and call it shipped: cloud
      ship must actually move origin, or downstream (the user's remote) never sees the work.
      Non-force only — if origin/<target> has moved under us we refuse (sync-before-ship), the
      cloud analog of the local "don't move X under a checked-out worktree" guard.

    Refuses (never silently) if the stream is behind (not synced). The caller logs the outcome
    and posts it back so merge_state always leaves 'shipping'."""

    def g(*args):
        return subprocess.run(['git', '-C', clone_dir, *args], capture_output=True, text=True)

    # F17: a missing / empty / unrelated stream branch must surface the REAL reason, never
    # "behind main — sync before ship" (sync cannot conjure a branch that never received work).
    # Check the branch resolves to a commit BEFORE the behind-check, which keys off the
    # merge-base and would otherwise read an empty (=behind) base for a branch that doesn't exist.
    if g('rev-parse', '--verify', '--quiet', f'{stream_branch}^{{commit}}').returncode != 0:
        return {
            'outcome': 'failed',
            'note': f'stream branch {stream_branch} is missing or has no commits — the stream '
            f'produced no work to ship (nothing was committed on its branch)',
        }
    if not main.LOCAL_REPO:
        # CLOUD: the shipped ref lives on origin, not this throwaway clone's working tree.
        # Skip every local-checkout guard below — a push needs no local checkout — and let
        # _cloud_ship_push do the authoritative origin fetch + ff-check + non-force push.
        # (Without this, a stream targeting the DEFAULT branch matches head==default_branch
        # below and git-merges locally in the throwaway clone, reporting 'shipped' while origin
        # never moves = silent work loss. The persistent cloud clone has main checked out, so
        # the HEAD-merge AND _branch_checked_out guards would both fire wrongly here.)
        return main._cloud_ship_push(clone_dir, stream_branch, default_branch, creds)
    default_tip = g('rev-parse', '--verify', '--quiet', default_branch).stdout.strip()
    if not default_tip:
        return {
            'outcome': 'failed',
            'note': f'default branch {default_branch} not found in this clone — cannot ship',
        }
    base = g('merge-base', default_branch, stream_branch).stdout.strip()
    if not base:
        return {
            'outcome': 'failed',
            'note': f'stream branch {stream_branch} shares no history with {default_branch} — '
            f'cannot ship (unrelated branches)',
        }
    if base != default_tip:
        return {'outcome': 'failed', 'note': 'stream is behind main — sync before ship'}
    head = g('symbolic-ref', '--quiet', '--short', 'HEAD')
    if head.returncode == 0 and head.stdout.strip() == default_branch:
        if g('status', '--porcelain').stdout.strip():
            return {
                'outcome': 'failed',
                'note': 'Your working changes block the ship — commit or stash them first, '
                'then Ship again.',
            }
        mg = g('merge', '--ff-only', stream_branch)
        if mg.returncode != 0:
            return {
                'outcome': 'failed',
                'note': mg.stderr.strip()[:300] or 'fast-forward ship failed',
            }
        return _shipped_here(g, default_branch)
    if _branch_checked_out(clone_dir, default_branch):
        return {
            'outcome': 'failed',
            'note': f'{default_branch} is checked out — cannot ship while it is in use',
        }
    # LOCAL, target X not checked out: move the local ref only (byte-identical to the pre-cloud-push
    # behavior). The user's own clone is the source of truth locally. (Cloud already returned above.)
    ff = g('branch', '-f', default_branch, stream_branch)
    if ff.returncode != 0:
        return {'outcome': 'failed', 'note': ff.stderr.strip()[:300] or 'ship failed'}
    return _shipped_here(g, default_branch)


def _shipped_here(g, branch: str) -> dict:
    """A ship into the person's own folder, saying where it stopped: this never pushes, so
    a branch now ahead of the `origin` the folder last saw is reported as exactly that.
    A folder with no such remote branch has nothing to be ahead of, and no note."""
    shipped = {'outcome': 'shipped', 'last_main_sha': g('rev-parse', branch).stdout.strip()}
    ahead = g('rev-list', '--count', f'refs/remotes/origin/{branch}..{branch}')
    n = int(ahead.stdout.strip() or 0) if ahead.returncode == 0 else 0
    if n:
        shipped['note'] = (
            f'Shipped on this computer only: {branch} is {n} commit{"s" if n != 1 else ""} '
            f'ahead of origin/{branch} and was not pushed.'
        )
    return shipped


def _attach_user_branch_worktree(
    branch: str,
    worktree_path: str,
    is_local_delivery: bool,
    cwd: str | None = None,
    github_token: str = '',
):
    """FB-27/FB-30: put a worktree on a branch the USER owns. Returns
    (CompletedProcess, refusal_message_or_None).

    NEVER `-B` here. `-B` RESETS the branch to the base point, so the ordinary stream path
    would rewind the user's branch to the fork base and orphan exactly the commits the stream
    was asked to build on. Only two safe shapes exist:

      * the ref exists locally  → attach a worktree to it as it stands (no reset)
      * only origin/<branch>    → `-b` CREATES the local ref at the remote tip (no reset, and
                                  `-b` fails if the ref already exists, the safe direction)

    Anything else is a REFUSAL, never a fallback: a missing branch means the user deleted or
    renamed it, and inventing one off the default branch would silently produce work on a
    branch they never asked for.

    CLOUD STALENESS (fixed after review): the cloud clone at REPOS_DIR/<slug> is persistent and
    its refresh fetches only the DEFAULT branch, so on the second run `refs/heads/<branch>` is
    whatever run 1 left — not what the user has since pushed. The pre-existing varic-branch path
    sidesteps this by preferring `origin/<branch>` with `-B`; that is not available here because
    `-B` is the hazard. So the local ref is fast-forwarded first with `fetch origin <b>:<b>`,
    which updates it ONLY when the update is a fast-forward and fails otherwise — refusing to
    rewind is precisely the behaviour we want on a ref we do not own. A refusal here is
    non-fatal: we then attach to the local ref, and the non-force push at Ship fails loudly if
    origin really has diverged.
    """

    def g(*args):
        return (
            main._git(['-C', cwd, *args], check=False)
            if cwd
            else main._git(list(args), check=False)
        )

    if _branch_checked_out(cwd or '.', branch):
        refusal = (
            f"REFUSED: '{branch}' is checked out in your repo, so varic cannot work on it "
            f'without disturbing your working tree. Switch to another branch and re-run, or '
            f"create a stream that uses varic's own branch."
        )
        return subprocess.CompletedProcess([], 1, '', refusal), refusal

    if not is_local_delivery:
        # Fast-forward-only refresh of the local ref. Non-ff → non-zero → deliberately ignored.
        ff = _gitfetch.fetch(f'{branch}:{branch}', token=github_token, cwd=cwd)
        if ff.returncode != 0:
            print(
                f"[varic-runner] Note: could not fast-forward local '{branch}' from origin "
                f'(it may have diverged); using the local ref. Ship will refuse if origin '
                f'really moved.',
                flush=True,
            )

    if g('rev-parse', '--verify', f'refs/heads/{branch}').returncode == 0:
        print(
            f"[varic-runner] Working on your branch '{branch}' (attaching, not resetting).",
            flush=True,
        )
        return g('worktree', 'add', worktree_path, branch), None

    if not is_local_delivery:
        _gitfetch.fetch(branch, token=github_token, cwd=cwd)
    if g('rev-parse', '--verify', f'origin/{branch}').returncode == 0:
        print(
            f"[varic-runner] Working on your branch '{branch}' from origin "
            f'(creating the local ref at its tip).',
            flush=True,
        )
        return g('worktree', 'add', '-b', branch, worktree_path, f'origin/{branch}'), None

    refusal = (
        f"REFUSED: branch '{branch}' no longer exists locally or on origin — it may have been "
        f'deleted or renamed. varic will not invent a branch in its place.'
    )
    return subprocess.CompletedProcess([], 1, '', refusal), refusal
