"""Why GitHub refused a push, as one word the UI switches on, plus GitHub's own words.

Pure: no git, no network, no `main`. The control plane stores the kind and the trimmed text
on the job; the board chooses its one primary action from the kind and never reads the text
for meaning. A hook refusal is only called the BRANCH NAME's fault when GitHub's text says
so in words about naming — hooks also refuse commit messages and file sizes, and a "push under a different name"
offered as the fix for those would send someone round in circles.
"""

import re

#: The kinds, closed. '' never comes from here; it is what a legacy job carries.
#: `name_taken` is the runner's own finding before it pushes (`delivery.deliver_to_github`).
#: `commit_refused`: a rule about commit MESSAGES — no rename or retry changes a commit.
KINDS = (
    'branch_refused',
    'commit_refused',
    'push_refused',
    'name_taken',
    'auth',
    'network',
    'pull_request',
    'other',
)

_REFUSED = (
    '[remote rejected]',
    'pre-receive hook declined',
    'GH013',
    'protected branch hook declined',
)
_AUTH = re.compile(
    # A bare "403" is no evidence: hooks print ticket numbers. Only git's HTTP status counts.
    r'Authentication failed|could not read Username|Permission to \S+ denied'
    r'|(?:HTTP/?[\d.]*|returned error:|status(?: code)?:?)\s*403\b',
    re.I,
)
_NETWORK = re.compile(r'Could not resolve host|timed out|Connection reset|unable to access', re.I)
# A rule about the NAME says so in words. The branch's own name is no evidence: GH013 prints
# `refs/heads/<branch>` above every ruleset refusal, secrets and commit messages included.
_NAMING = re.compile(
    r'\b(?:branch|ref)[ -]?names?\b|\bnaming\b|creations? being restricted|cannot create ref',
    re.I,
)
# A rule about commit MESSAGES says so: "commit message", "in its message", a commit-msg
# hook, or a commit that "must reference" something. A secret found in a commit is none.
_COMMIT_MSG = re.compile(
    r'\bcommit[ -]?messages?\b|\bcommit-msg\b|\bin (?:its|the|their) messages?\b'
    r'|\bcommits? \S+ must reference\b',
    re.I,
)
_REJECT_LINE = re.compile(r'^\s*!\s*\[remote rejected\][^(]*(\(.*\))?\s*$')
_DECORATION = re.compile(r'^[\s\-=*_#>|—–]+$')
_PROGRESS = (
    'Resolving deltas',
    'Counting objects',
    'Compressing objects',
    'Writing objects',
    'Enumerating objects',
    'Total ',
    'To https://',
    'error: failed to push some refs',
)
MAX_LINES = 12
MAX_LINE = 200
MAX_TOTAL = 1200


def _remote_lines(stderr: str) -> list[str]:
    return [ln[len('remote:') :] for ln in (stderr or '').splitlines() if ln.startswith('remote:')]


def trim_server_text(stderr: str, remote_only: bool = True) -> str:
    """What GitHub said, fit to read: `remote:` lines without the prefix (every line, for
    gh's own output, which has none), git's progress and the hook's banner rules dropped,
    whitespace collapsed, and the reason from `! [remote rejected] … (reason)` last.
    At most 12 lines of 200 characters, 1,200 in all. Line breaks are kept."""
    raw = _remote_lines(stderr) if remote_only else (stderr or '').splitlines()
    lines = []
    for ln in raw:
        ln = ' '.join(ln.split())
        if not ln or _DECORATION.match(ln) or ln.startswith(_PROGRESS):
            continue
        lines.append(ln if len(ln) <= MAX_LINE else ln[: MAX_LINE - 1] + '…')
    reason = next(
        (
            m.group(1)
            for m in map(_REJECT_LINE.match, (stderr or '').splitlines())
            if m and m.group(1)
        ),
        None,
    )
    tail = [reason] if reason else []
    body = lines[: MAX_LINES - len(tail)]
    while body and len('\n'.join(body + tail)) > MAX_TOTAL:
        body.pop()
    return '\n'.join(body + tail)


def classify_push_failure(stderr: str, branch: str) -> tuple[str, str]:
    """`(kind, server_text)` for a failed `git push`. server_text is '' for the kinds whose
    output is git's, not GitHub's (sign-in, network, anything else)."""
    text = stderr or ''
    if any(marker in text for marker in _REFUSED):
        said = ' '.join(_remote_lines(text))
        if _NAMING.search(said):
            return 'branch_refused', trim_server_text(text)
        kind = 'commit_refused' if _COMMIT_MSG.search(said) else 'push_refused'
        return kind, trim_server_text(text)
    if _AUTH.search(text):
        return 'auth', ''
    if _NETWORK.search(text):
        return 'network', ''
    return 'other', ''
