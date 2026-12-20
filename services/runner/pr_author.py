"""Opening a pull request as Varic, or from the connected account with the reason said.

The one place `gh pr create` runs; every delivery goes through `create`. Varic's token is
asked for right before the pull request opens, lives in that one command's environment and is
used for nothing else.

A sibling of `main` (see `main._seam_module`): names from main are reached as `main.<name>`.
"""

import os
import subprocess
import sys

import requests

main = sys.modules['runner.main']

#: Opens every note below, so a note can be told from the other lines of a delivery.
LEAD = 'Opened from the connected account. '
NO_ANSWER = 'Varic’s server didn’t answer.'
REFUSED = 'GitHub didn’t let Varic open the pull request.'


def _ask(server, data: dict) -> tuple[str, str]:
    """`(token, why not)` from the control plane. Both empty: the project chose the connected
    account, or the control plane predates the choice (404)."""
    if not server:
        return '', ''
    base_url, headers = server
    scope = {k: data[k] for k in ('job_id', 'stream_id') if data.get(k) is not None}
    try:
        r = requests.post(
            f'{base_url}/api/devtools/runner/pull-request-token/',
            json=scope,
            headers=headers,
            timeout=45,
        )
        if r.status_code == 404:
            return '', ''
        said = r.json() if r.status_code == 200 else {'note': NO_ANSWER}
        token, note = str(said.get('token') or ''), str(said.get('note') or '')
    except (requests.RequestException, ValueError, AttributeError):
        return '', NO_ANSWER
    main._creds.remember({'github_token': token})
    return token, note


def _gh(args: list, token: str):
    return subprocess.run(
        ['gh', 'pr', *args],
        capture_output=True,
        text=True,
        env={**os.environ, 'GH_TOKEN': token},
    )


def find(head: str, repo: str, token: str) -> str:
    """The url of the pull request already open from `head`, or ''."""
    seen = _gh(['view', head, '--repo', repo, '--json', 'url', '--jq', '.url'], token)
    return seen.stdout.strip() if seen.returncode == 0 else ''


def create(*, repo, title, body, head, base, token, server, data) -> tuple[str, str, str]:
    """Open the pull request: `(url, note, stderr)`. `url` '' = none opened, and `stderr` says
    why. `note` is set when Varic was chosen and the connected account (`token`) opened it.

    A refusal as Varic may still have opened one (the answer was lost), so GitHub is asked
    before and after the one retry, and never for a second pull request from the same branch."""
    args = ['create', '--repo', repo, '--title', title, '--body', body, '--head', head]
    args += ['--base', base]
    varic, why = _ask(server, data)
    if varic:
        made = _gh(args, varic)
        url = made.stdout.strip() if made.returncode == 0 else ''
        url = url or find(head, repo, token)
        if url:
            return url, '', ''
        why = REFUSED
        print(f'[varic-runner] As Varic: {main._redact_secrets(made.stderr.strip())}', flush=True)
    made = _gh(args, token)
    url = made.stdout.strip() if made.returncode == 0 else ''
    if not url and varic:
        url = find(head, repo, token)
        why = '' if url else why
    return url, LEAD + why if url and why else '', made.stderr


def note_in(notes: list) -> str:
    """The note among a delivery's lines that says why Varic did not open the pull request."""
    return next((n for n in notes if n.startswith(LEAD)), '')
