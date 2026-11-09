"""The identity a worker's own `git commit` is made under when the machine has none.

The agent commits by itself, on whichever CLI runs the model. With no `user.name` /
`user.email` anywhere git invents `<login>@<hostname>`, and that went into a real
ticket's history. The runner's own commits already fill a missing half with its own
identity (`_ensure_repo_has_commit`, `_commit_uncommitted_work`); this is the same rule
for the child, as environment, because the child's argv is the CLI's and not ours.

A configured person still authors their own commit: only a missing half is filled.
"""

import subprocess

FALLBACK = {'NAME': ('user.name', 'varic-runner'), 'EMAIL': ('user.email', 'runner@varic.ai')}


def missing_identity_env(cwd: str) -> dict:
    """GIT_AUTHOR_* / GIT_COMMITTER_* for each half git has no value for in `cwd`."""
    env = {}
    for half, (key, fallback) in FALLBACK.items():
        have = subprocess.run(
            ['git', '-C', cwd, 'config', key], capture_output=True, text=True, check=False
        )
        if not have.stdout.strip():
            env[f'GIT_AUTHOR_{half}'] = env[f'GIT_COMMITTER_{half}'] = fallback
    return env
