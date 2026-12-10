"""The merge-op job cell: deliver a shipped stream (a pull request, or a direct push
on cloud), report the outcome, and the poll/dispatch loop that claims the work.

Lifted verbatim out of `main.py`; a sibling of it (see `main._seam_module` for why the
import below is indirect). Anything this module needs from main is reached as
`main.<name>` rather than imported by value: `main` stays the namespace of record, so
`runner.main.<name>` keeps resolving for every importer, and every monkeypatch the tests
apply to `main` still reaches this code. That is also why a few names DEFINED here are
still called as `main.<name>` — the tests patch them on `main`, and a bare reference
would bypass that seam.
"""

import os
import shutil
import subprocess
import sys
import tempfile

import requests

# The one live `main` module object, whichever spelling loaded it first — `runner.main`,
# a flat `import main`, or `__main__`. main.py registers all three up front. Same argument
# as `main._seam_module`: two copies would be two namespaces with two sets of state.
main = sys.modules['runner.main']


def _ship_pull_request(clone_dir: str, stream_branch: str, target: str, creds: dict | None) -> dict:
    """FB-27/FB-30: ship a USER-OWNED branch by opening a pull request into `target`.

    This is the whole reason attach mode does not reuse `_git_ship_branch`. That function
    fast-forwards `target` onto the stream tip, which requires the stream to already contain
    target's tip and MOVES a ref the user (and their teammates) may share. Neither is acceptable
    here: the branch is a human's, it may have diverged, and "deliver" for someone else's branch
    means "ask to merge", not "move their ref".

    Non-force push of the user's own branch to origin, then `gh pr create` (or the existing PR).
    Reports `shipped` only when a PR URL actually exists — never "shipped" with nothing to show.
    """

    def g(*args, env=None):
        return subprocess.run(
            ['git', '-C', clone_dir, *args], capture_output=True, text=True, env=env
        )

    github_token = (creds or {}).get('github_token') or ''
    github_repo = (creds or {}).get('github_repo') or ''
    if not github_token or not github_repo:
        return {
            'outcome': 'failed',
            'note': 'no GitHub credentials — cannot open a pull request for this branch',
        }
    if not shutil.which('gh'):
        return {
            'outcome': 'failed',
            'note': 'the gh CLI is unavailable, so no pull request could be opened',
        }
    askpass = main._write_askpass_script(clone_dir)
    push_env = {
        **os.environ,
        'GIT_ASKPASS': askpass,
        'VARIC_GIT_TOKEN': github_token,
        'GIT_TERMINAL_PROMPT': '0',
    }
    https_url = f'https://github.com/{main._repo_path(github_repo)}.git'
    try:
        # Non-force, same-name push. A rejection here means someone else pushed to the branch —
        # say so plainly rather than force-moving a ref we do not own.
        push = g(
            *main._delivery_mod.TOKEN_ONLY,
            'push',
            https_url,
            f'{stream_branch}:refs/heads/{stream_branch}',
            env=push_env,
        )
        if push.returncode != 0:
            return {
                'outcome': 'failed',
                'note': (
                    f'could not push {stream_branch} to origin — someone else may have '
                    f'pushed to it: {main._sanitize(push.stderr)}'[:300]
                ),
            }
        gh_env = {**os.environ, 'GH_TOKEN': github_token}
        repo_args = ['--repo', github_repo]
        existing = subprocess.run(
            ['gh', 'pr', 'view', stream_branch, *repo_args, '--json', 'url', '--jq', '.url'],
            capture_output=True,
            text=True,
            env=gh_env,
        )
        if existing.returncode == 0 and existing.stdout.strip():
            url = existing.stdout.strip()
            return {
                'outcome': 'shipped',
                'note': f'Pull request already open — updated with this work: {url}',
            }
        pr = subprocess.run(
            [
                'gh',
                'pr',
                'create',
                *repo_args,
                '--title',
                f'{stream_branch} → {target}',
                '--body',
                (
                    'Opened by varic for a stream working on this branch.\n\n'
                    f'Merging this brings the work into `{target}`.'
                ),
                '--head',
                stream_branch,
                '--base',
                target,
            ],
            capture_output=True,
            text=True,
            env=gh_env,
        )
        if pr.returncode != 0 or not pr.stdout.strip():
            return {
                'outcome': 'failed',
                'note': f'gh pr create failed: {main._sanitize(pr.stderr)[:300]}',
            }
        return {
            'outcome': 'shipped',
            'note': (
                f'Pull request opened into {target}: {pr.stdout.strip()} — nothing is in '
                f'{target} until you merge it.'
            ),
        }
    finally:
        try:
            os.remove(askpass)
        except OSError:
            pass


def _cloud_ship_push(clone_dir: str, stream_branch: str, target: str, creds: dict | None) -> dict:
    """Fast-forward-push the stream tip to origin/<target> using the project's token (GIT_ASKPASS,
    no token in URL). Fail-loud on: no creds, target moved on origin (non-ff), or push reject.
    Only reports 'shipped' when origin actually advanced to the stream tip."""

    def g(*args, env=None):
        return subprocess.run(
            ['git', '-C', clone_dir, *args], capture_output=True, text=True, env=env
        )

    github_token = (creds or {}).get('github_token') or ''
    github_repo = (creds or {}).get('github_repo') or ''
    if not github_token or not github_repo:
        return {
            'outcome': 'failed',
            'note': 'no GitHub credentials to push the shipped branch to origin',
        }
    askpass = main._write_askpass_script(clone_dir)
    push_env = {
        **os.environ,
        'GIT_ASKPASS': askpass,
        'VARIC_GIT_TOKEN': github_token,
        'GIT_TERMINAL_PROMPT': '0',
    }
    https_url = f'https://github.com/{main._repo_path(github_repo)}.git'
    try:
        # 1. Fetch the current origin/<target> so the ff-check reflects the remote, not a stale ref.
        fetch = g('fetch', 'origin', target, env=push_env)
        if fetch.returncode != 0:
            return {
                'outcome': 'failed',
                'note': f'could not fetch origin/{target}: {main._sanitize(fetch.stderr)}',
            }
        origin_tip = g('rev-parse', '--verify', '--quiet', f'origin/{target}').stdout.strip()
        # 2. Fast-forward-only: the stream must sit ON TOP of origin/<target> (its merge-base must
        #    equal origin's tip). If origin moved under us, refuse — don't force-push over it.
        #    A brand-new target (no origin ref yet) is a trivially-ff create.
        if origin_tip:
            base = g('merge-base', f'origin/{target}', stream_branch).stdout.strip()
            if base != origin_tip:
                return {
                    'outcome': 'failed',
                    'note': f'{target} on origin has moved — sync before shipping',
                }
        # 3. Non-force push of the stream tip onto refs/heads/<target> (token via askpass, not URL).
        push = g('push', https_url, f'{stream_branch}:refs/heads/{target}', env=push_env)
        if push.returncode != 0:
            return {
                'outcome': 'failed',
                'note': main._sanitize(push.stderr) or 'push to origin failed',
            }
        # 4. Confirm origin advanced; report its post-push tip as the shipped sha.
        g('fetch', 'origin', target, env=push_env)
        new_tip = g('rev-parse', '--verify', '--quiet', f'origin/{target}').stdout.strip()
        if not new_tip:
            return {
                'outcome': 'failed',
                'note': f'push reported success but origin/{target} is absent',
            }
        return {'outcome': 'shipped', 'last_main_sha': new_tip}
    finally:
        try:
            os.remove(askpass)
        except OSError:
            pass


def _post_merge_op_result(
    base_url: str, headers: dict, stream_id: int, op: str, result: dict
) -> None:
    """Report a merge-op's outcome, retried like a job completion: the git work is done
    by now (a ship has moved the target branch), and an outcome sent once and unchecked
    left the stream `syncing`/`shipping` for the 15-minute lease and the op was run again.
    A repeat the backend already took is harmless there (`merge_op_result`)."""
    delivered = main._post_with_retry(
        f'{base_url}/api/devtools/runner/merge-op-result/',
        json={
            'stream_id': stream_id,
            'op': op,
            'outcome': result.get('outcome', 'failed'),
            'behind_count': result.get('behind_count', 0),
            'last_main_sha': result.get('last_main_sha', ''),
            'conflict_detail': result.get('conflict_detail', ''),
            'conflict_options': result.get('conflict_options', []),
            'note': result.get('note', ''),
            'pr_url': result.get('pr_url', ''),
        },
        headers=headers,
        base_timeout=30,
    )
    if not delivered:
        print(
            f'[varic-runner] merge-op-result for stream {stream_id} was not confirmed',
            flush=True,
        )


def _deliver_again(data: dict, clone_dir: str, creds: dict | None) -> dict:
    """The `deliver` op: a run finished its work but its push or pull request was refused,
    and the person asked for the delivery again. Exactly the delivery a finished run makes
    (`deliver_to_github`), on the branch as it stands — nothing is checked out, no model runs."""
    token = (creds or {}).get('github_token') or ''
    repo = (creds or {}).get('github_repo') or ''
    if not (token and repo):
        return {
            'outcome': 'failed',
            'note': 'GitHub is not connected for this project, so there is nowhere to deliver to.',
        }
    scratch = tempfile.mkdtemp(prefix='varic-deliver-')  # holds the askpass script only
    try:
        status, notes, error, pr_url = main._delivery_mod.deliver_to_github(
            status='done',
            branch=data['base_branch'],
            worktree_path=scratch,
            data=data,
            ticket_ids=data.get('ticket_ids') or [],
            delivery_mode=data.get('delivery_mode') or 'pr',
            is_local_delivery=bool(main.LOCAL_REPO),
            pr_base=main._creds.default_branch(data, clone_dir),
            has_github_creds=True,
            cred_github_token=token,
            cred_github_repo=repo,
            cred_default_branch=main._creds.default_branch(creds, clone_dir),
            cwd=clone_dir,
        )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if status != 'done':
        return {'outcome': 'failed', 'note': main._sanitize(error[1] if error else notes[-1])}
    return {'outcome': 'delivered', 'pr_url': pr_url}


def _run_merge_op_cell(data: dict, token: str, base_url: str, headers: dict) -> None:
    """Execute one claimed Stream merge-op (sync or ship in a dedicated worktree, or a
    delivery retry), then report. Never raises out (a merge-op must never take down the loop)."""
    stream_id = data.get('stream_id')
    op = data.get('op')
    stream_branch = data.get('base_branch') or ''
    default_branch = main._creds.default_branch(data, main.LOCAL_REPO or main.REPO_ROOT)
    choice = data.get('conflict_choice') or ''
    # FB-27/FB-30: the stream works on a ref the user owns — merge instead of rebase, deliver by
    # PR instead of moving their target ref. Only ever set for a claimant advertising the
    # `user-branch` capability (see RUNNER_CAPS).
    user_owned = bool(data.get('base_branch_is_user_owned'))
    if not stream_id or op not in ('sync', 'ship', 'deliver') or not stream_branch:
        return
    clone_dir = main.LOCAL_REPO or main.REPO_ROOT
    env = {**os.environ, 'NO_COLOR': '1', 'TERM': 'dumb'}
    try:
        creds = main._fetch_credentials(base_url, headers)
    except main._creds.Refused as exc:
        # Refused in words (HTTP 409): reported as the op's outcome, never left claimed.
        main._post_merge_op_result(
            base_url, headers, stream_id, op, {'outcome': 'failed', 'note': str(exc)[:300]}
        )
        return
    main.apply_claude_auth(env, creds)
    wt_dir = os.path.join(main._managed_worktree_dir(), f'merge-{stream_id}')
    try:
        if op == 'deliver':
            result = _deliver_again(data, clone_dir, creds)
            print(
                f'[varic-runner] deliver stream {stream_id} {stream_branch}: '
                f'{result["outcome"]}' + (f' — {result["note"]}' if result.get('note') else ''),
                flush=True,
            )
            main._post_merge_op_result(base_url, headers, stream_id, op, result)
            return
        if op == 'ship':
            # FB-27/FB-30: a user-owned branch delivers by pull request. Never the ff-ship path —
            # that moves the target ref and demands the stream already contain its tip.
            # Cloud ship needs the project token to push the shipped ref to origin/<target>.
            # Local ship (LOCAL_REPO set) ignores creds and keeps the ff-only worktree flow.
            ship = (
                _ship_pull_request(clone_dir, stream_branch, default_branch, creds)
                if user_owned
                else main._git_ship_branch(clone_dir, stream_branch, default_branch, creds)
            )
            print(
                f'[varic-runner] ship stream {stream_id} {stream_branch} -> {default_branch} '
                f'in {clone_dir}: {ship.get("outcome")}'
                + (f' — {ship["note"]}' if ship.get('note') else ''),
                flush=True,
            )
            main._post_merge_op_result(base_url, headers, stream_id, op, ship)
            return
        # sync: rebase onto the target branch in a dedicated worktree, resolve, build/test
        target = main._resolve_default_target(clone_dir, default_branch)
        # FB-3 Sync guard: never rebase onto a missing/absent target. A non-default target branch
        # (X) can be deleted or never pushed to the remote; fail loud instead of silently rebasing
        # onto nothing or a stale ref. (`default_branch` here is the stream's resolved target.)
        if (
            subprocess.run(
                [
                    'git',
                    '-C',
                    clone_dir,
                    'rev-parse',
                    '--verify',
                    '--quiet',
                    f'{target}^{{commit}}',
                ],
                capture_output=True,
                text=True,
            ).returncode
            != 0
        ):
            main._post_merge_op_result(
                base_url,
                headers,
                stream_id,
                op,
                {
                    'outcome': 'failed',
                    'note': f'target branch {default_branch} not found — cannot sync '
                    f'(it may have been deleted, or never pushed to the remote)',
                },
            )
            return
        subprocess.run(
            ['git', '-C', clone_dir, 'worktree', 'prune'], capture_output=True, text=True
        )
        subprocess.run(['rm', '-rf', wt_dir], capture_output=True, text=True)
        add = subprocess.run(
            ['git', '-C', clone_dir, 'worktree', 'add', wt_dir, stream_branch],
            capture_output=True,
            text=True,
        )
        if add.returncode != 0:
            main._post_merge_op_result(
                base_url,
                headers,
                stream_id,
                op,
                {'outcome': 'failed', 'note': add.stderr.strip()[:300]},
            )
            return

        # WHICH MODEL RESOLVES A CONFLICT IS THE PROJECT'S CHOICE: the harness's review
        # model. A claim with none has chosen nothing, so a conflict goes to the user.
        resolve_model = (data.get('harness') or {}).get('review_model') or ''

        def resolver(f, base_txt, tgt_txt, conf_txt):
            if not resolve_model:
                return main.no_model_resolution()
            # Same creds the whole merge-op already runs on — run_model needs them
            # to deliver a per-project key when the resolver model is non-Claude.
            return main._claude_resolve_file(
                env,
                stream_branch,
                default_branch,
                f,
                base_txt,
                tgt_txt,
                conf_txt,
                choice,
                creds=creds,
                model=resolve_model,
            )

        result = main._git_sync_branch(wt_dir, target, resolver, user_owned=user_owned)
        if result.get('outcome') == 'synced':
            ok, note = main._build_test_gate(wt_dir, clone_dir)
            if not ok:
                result = {'outcome': 'failed', 'note': f'build/test failed after rebase: {note}'}
        main._post_merge_op_result(base_url, headers, stream_id, op, result)
    except main.NoProjectCredential as exc:
        # A REFUSAL, not a merge failure. The message already names the missing vendor
        # and says where to connect it; the blanket handler below turned that into a
        # repr of an exception class attached to "the merge failed", so a project whose
        # only fault was an unconnected credential was told its merge broke.
        main._post_merge_op_result(
            base_url, headers, stream_id, op, {'outcome': 'failed', 'note': str(exc)[:300]}
        )
    except Exception as exc:
        main._post_merge_op_result(
            base_url, headers, stream_id, op, {'outcome': 'failed', 'note': f'{exc!r}'[:300]}
        )
    finally:
        subprocess.run(
            ['git', '-C', clone_dir, 'worktree', 'remove', '--force', wt_dir],
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ['git', '-C', clone_dir, 'worktree', 'prune'], capture_output=True, text=True
        )


def _poll_and_dispatch_merge_op(executor, token: str, base_url: str, headers: dict):
    """Poll /runner/next-merge-op/; dispatch a claimed sync/ship to its executor. Returns the
    Future, or None on 204/error. Never raises — a merge-op must never take down the job loop."""
    try:
        r = requests.get(
            f'{base_url}/api/devtools/runner/next-merge-op/',
            headers=headers,
            params=main.CAPS_PARAM,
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
    if not data.get('stream_id'):
        return None
    print(
        f'[varic-runner] Claimed merge-op {data.get("op")} for stream {data["stream_id"]} — dispatching.',
        flush=True,
    )
    return executor.submit(_run_merge_op_cell, data, token, base_url, headers)
