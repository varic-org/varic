"""Delivering a finished cell: push the branch, open the PR, or refuse in words.

Lifted verbatim out of `main._run_cell`, which was 782 lines. This is the delivery
half — everything that happens once the work is done and has to reach GitHub.

A sibling of main (see `main._seam_module` for why the import below is indirect).
Anything this module needs from main is reached as `main.<name>` rather than imported
by value: `main` stays the namespace of record, so every monkeypatch the tests apply
to `main` still reaches this code. `_write_askpass_script`, `_repo_path` and
`_pr_naming` are all patched that way somewhere in the suite.

`status` goes in and comes back out because delivery can DEMOTE a finished cell: a
push that fails, or a PR that never materialises, is not a done ticket however well
the code ran. 'done' is artifact-based — PR mode requires a pr_url, branch mode a
pushed branch — which is the whole reason this returns four values instead of none.
"""

import os
import shutil
import subprocess
import sys

# The one live `main` module object, whichever spelling loaded it first. Same argument
# as `main._seam_module`: two copies would be two namespaces with two sets of state.
main = sys.modules['runner.main']
_push_failure = main._seam_module('push_failure')

#: Goes before the subcommand of every git call that authenticates with the project's
#: connected token. git asks each configured credential helper BEFORE `GIT_ASKPASS`, so in
#: a person's own folder a stale keychain entry answered first: the push was refused, or
#: went out as another account. An empty value clears the helpers from every config scope
#: (the URL-scoped spelling `gh auth setup-git` writes included), which leaves the askpass
#: script — and the token in this process's environment — as the only answer. Nothing is
#: written to `.git/config` and the token is never in argv.
TOKEN_ONLY = ['-c', 'credential.helper=']


def _taken_on_github(remote_url, branch, remote_branch, env, cwd) -> bool:
    """Does GitHub already hold `remote_branch` with other commits than `branch`'s? Pushing
    would then be refused, or worse fast-forward a stranger's branch and adopt their pull
    request. The same commits (an earlier attempt that pushed) are ours to go on with."""
    ls = subprocess.run(
        ['git', *TOKEN_ONLY, 'ls-remote', '--heads', remote_url, f'refs/heads/{remote_branch}'],
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
    )
    there = ls.stdout.split()[0] if ls.returncode == 0 and ls.stdout.strip() else ''
    if not there:
        return False
    tip = subprocess.run(
        ['git', 'rev-parse', branch], capture_output=True, text=True, cwd=cwd
    ).stdout.strip()
    return there != tip


def deliver_to_github(
    *,
    status: str,
    branch: str,
    worktree_path: str,
    data: dict,
    ticket_ids: list,
    delivery_mode: str,
    is_local_delivery: bool,
    pr_base: str,
    has_github_creds: bool,
    cred_github_token: str,
    cred_github_repo: str,
    cred_default_branch: str,
    cwd: str | None = None,
    review_notes: dict | None = None,
    nothing_to_deliver: bool = False,
    remote_branch: str = '',
) -> tuple[str, list[str], tuple | None, str]:
    """Push the branch and open a PR, returning (status, notes, error, pr_url).

    Every argument was a local of `_run_cell`; nothing else is read from the caller's
    frame. `status` may come back demoted to 'failed' — see the module docstring.
    `cwd` is the repository git runs in, for the one caller that is not a run's cell
    (`redeliver.deliver_again`); None is the process's own, as it always was.
    `review_notes` is `{ticket id: why it was not reviewed}`, for the pull request's body.
    `nothing_to_deliver`: a done job with no commits (its tickets needed no change). There is
    no branch worth pushing and no PR to open -- one with no commits fails and would demote
    the job -- so it stays done with nothing delivered.
    `remote_branch`: push the local `branch` to GitHub under THIS name (Push under a different
    name), and open/find the pull request from it. '' = the same name. A name GitHub already
    holds for other commits is not pushed at all (kind `name_taken`).
    A failure's error is `('delivery', message, kind, server_text)` for a push or a pull
    request GitHub refused (`push_failure`), else `(kind, message)` as before.
    """
    if nothing_to_deliver:
        return status, ['nothing to change, nothing delivered'], None, ''
    head = remote_branch or branch
    # Delivery failures that must reach the job's server-visible log (appended to job
    # 0's log upload below as '[delivery] …'), not just runner stdout.
    delivery_notes: list[str] = []
    # Structured delivery failure → the completion payload's error_kind/error_message.
    # 'done' is ARTIFACT-based: PR mode requires a pr_url, branch mode a pushed branch.
    delivery_error: tuple[str, str] | None = None
    # Structural PR link, sent with the Phase-1 completion POST (CompleteJobRequest.pr_url)
    # so the control plane never has to scrape it from logs. Stays '' in branch
    # delivery-mode, on failure, and when no PR gets created.
    pr_url = ''
    pr_said = ''
    if status == 'done' and has_github_creds:
        # Per-project push: HTTPS + GIT_ASKPASS with the owner's token (no token in URL,
        # so it never lands in logs/reflog).
        askpass = main._write_askpass_script(worktree_path)
        push_env = {
            **os.environ,
            'GIT_ASKPASS': askpass,
            'VARIC_GIT_TOKEN': cred_github_token,
            'GIT_TERMINAL_PROMPT': '0',
        }
        remote_url = f'https://github.com/{main._repo_path(cred_github_repo)}.git'
        try:
            taken = remote_branch and _taken_on_github(
                remote_url, branch, remote_branch, push_env, cwd
            )
            push = (
                None
                if taken
                else subprocess.run(
                    [
                        'git',
                        *TOKEN_ONLY,
                        'push',
                        remote_url,
                        f'{branch}:refs/heads/{remote_branch}' if remote_branch else branch,
                    ],
                    capture_output=True,
                    text=True,
                    env=push_env,
                    cwd=cwd,
                )
            )
            if (
                push is not None
                and push.returncode == 0
                and delivery_mode != 'branch'
                and pr_base == cred_default_branch
            ):
                # From-scratch guard: `gh pr create --base X` fails when X was never
                # pushed (seeded empty repo). Ensure the base exists on the remote,
                # inside the same askpass session as the branch push.
                # The `pr_base == cred_default_branch` gate is load-bearing: post-seed the base
                # is ALWAYS the default branch, so this is true in the intended from-scratch case
                # and never for a user's private WIP branch on a repo with history — pushing that
                # would publish their unpushed commits (pre-change it failed loudly at
                # `gh pr create`). A coding-agent node's non-default PR base is NOT auto-pushed
                # here: it's a branch the user picked from the live branch list, so it exists;
                # gh fails loudly if it somehow doesn't.
                ls = subprocess.run(
                    ['git', *TOKEN_ONLY, 'ls-remote', '--heads', remote_url, pr_base],
                    capture_output=True,
                    text=True,
                    env=push_env,
                    cwd=cwd,
                )
                if ls.returncode == 0 and not ls.stdout.strip():
                    print(
                        f'[varic-runner] PR base {pr_base} missing on remote — pushing it first.',
                        flush=True,
                    )
                    base_push = subprocess.run(
                        ['git', *TOKEN_ONLY, 'push', remote_url, pr_base],
                        capture_output=True,
                        text=True,
                        env=push_env,
                        cwd=cwd,
                    )
                    if base_push.returncode != 0:
                        delivery_notes.append(
                            f'PR base {pr_base} missing on remote and push failed: {base_push.stderr.strip()}'
                        )
                        print(f'[varic-runner] Warning: {delivery_notes[-1]}', flush=True)
        finally:
            try:
                os.remove(askpass)
            except OSError:
                pass

        if taken:
            said = f'GitHub already has a branch named {remote_branch}. Pick another name.'
            delivery_notes.append(said)
            delivery_error = ('delivery', said, 'name_taken', '')
            status = 'failed'
        elif push.returncode != 0:
            # The silent push bug: a failed work-branch push used to be print-warned while
            # status stayed 'done' — the run read as delivered with nothing on the remote.
            stderr_tail = push.stderr.strip()[-400:]
            kind, said = _push_failure.classify_push_failure(push.stderr, head)
            delivery_notes.append(f'git push of {head} failed: {stderr_tail}')
            delivery_error = (
                'delivery',
                f'git push of {head} failed: {stderr_tail}',
                kind,
                main._redact_secrets(said),
            )
            status = 'failed'
            print(
                f'[varic-runner] ERROR: push failed — marking the run failed: {stderr_tail}',
                flush=True,
            )
        elif delivery_mode == 'branch':
            # Branch-only delivery: the work is pushed and the branch name is stamped on the
            # tickets below (same as PR mode), but we deliberately open no PR. For teams that
            # run their own review / PR process off the branch.
            print(f'[varic-runner] Branch pushed: {head} (delivery_mode=branch — no PR opened)')
        else:
            print(f'[varic-runner] Branch pushed: {head}')

            # Create GitHub PR (requires gh CLI). With per-project creds, authenticate gh
            # via GH_TOKEN and target the project's own repo with --repo.
            # SAFETY (M2): gh MUST always receive --repo cred_github_repo. has_github_creds
            # above already guarantees a non-empty cred_github_repo, so a bare `gh pr create`
            # (which would resolve the ambient varic repo) is unreachable here.
            if shutil.which('gh'):
                # Conventional PR title/body from the claim's ticket_titles; legacy
                # plain-title fallback pairs with the legacy branch (see _pr_naming).
                # `audit_body` is the control plane's own description, appended after the
                # runner's bullets. SKEW, both directions: a claim without the key (an
                # older control plane, or any ordinary ticket) yields None and a
                # byte-identical body — which is why this is .get() and why _pr_naming
                # defaults it. The other direction — an older RUNNER against a newer
                # control plane — needs nothing: it never reads the key, so the extension
                # arc simply keeps its pre-existing behaviour (body on the build row and
                # the first ticket's notes) instead of breaking.
                # `pr_title` is the project's own title, already RENDERED by the control
                # plane (FB-5 Phase 3 D5) — same .get() skew posture as audit_body: absent
                # on an older control plane, or on any project that never set a template,
                # and the title is byte-identical to what this runner always produced.
                pr_title, pr_body = main._pr_naming(
                    ticket_ids,
                    data.get('ticket_titles'),
                    branch,
                    data.get('audit_body'),
                    data.get('pr_title'),
                    review_notes=review_notes,
                    issue_lines=data.get('issue_lines'),
                )
                gh_env = {**os.environ, 'GH_TOKEN': cred_github_token}
                gh_repo_args = ['--repo', cred_github_repo]
                # Guard: check if a PR already exists for this branch before creating one.
                existing_pr = subprocess.run(
                    ['gh', 'pr', 'view', head, *gh_repo_args, '--json', 'url', '--jq', '.url'],
                    capture_output=True,
                    text=True,
                    env=gh_env,
                )
                if existing_pr.returncode == 0 and existing_pr.stdout.strip():
                    pr_url = existing_pr.stdout.strip()
                    print(f'[varic-runner] PR already exists: {pr_url}')
                else:
                    pr = subprocess.run(
                        [
                            'gh',
                            'pr',
                            'create',
                            *gh_repo_args,
                            '--title',
                            pr_title,
                            '--body',
                            pr_body,
                            '--head',
                            head,
                            '--base',
                            pr_base,
                        ],
                        capture_output=True,
                        text=True,
                        env=gh_env,
                    )
                    if pr.returncode == 0:
                        pr_url = pr.stdout.strip()
                        print(f'[varic-runner] PR created: {pr_url}')
                    else:
                        delivery_notes.append(f'gh pr create failed: {pr.stderr.strip()}')
                        pr_said = _push_failure.trim_server_text(pr.stderr, remote_only=False)
                        print(f'[varic-runner] Warning: {delivery_notes[-1]}')

        # Artifact check: PR delivery-mode promised a PR — no pr_url (gh create failed,
        # or gh missing entirely) means the work is NOT delivered as promised. Fail
        # honestly instead of reporting 'done' with nothing to show.
        if status == 'done' and delivery_mode == 'pr' and not pr_url:
            reason = delivery_notes[-1] if delivery_notes else 'gh CLI unavailable — no PR created'
            delivery_error = (
                'delivery',
                f'PR delivery produced no PR: {reason[:400]}',
                'pull_request',
                main._redact_secrets(pr_said),
            )
            status = 'failed'
            print(
                f'[varic-runner] ERROR: {delivery_error[1]} — marking the run failed.', flush=True
            )
    elif status == 'done' and not is_local_delivery:
        # M2 safety: cloud delivery with NO per-project credentials. There is NO fallback to
        # the ambient varic remote — a creds-less cloud run must never land a branch/PR on
        # the shared varic repo. Hard-fail so no work is silently lost in a throwaway clone.
        # (Local + no creds falls through silently: its branch already exists = success.)
        print(
            '[varic-runner] No per-project credentials — refusing to push to the '
            'ambient remote. Marking the run as failed; no PR will be created.'
        )
        delivery_error = (
            'delivery',
            'No per-project GitHub credentials — the work was implemented but '
            'could not be pushed anywhere. Add GitHub credentials in project settings.',
        )
        status = 'failed'
    return status, delivery_notes, delivery_error, pr_url
