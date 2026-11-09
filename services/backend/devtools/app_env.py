"""A project's app-env, merged: the one writer behind the env editor and setup's saved secrets.

Encrypted at rest on `ProjectCredential.app_env`, never echoed. Every incoming key is validated
(malformed / forbidden / reserved-prefix raise `AppEnvRefused` naming it), values are
dotenv-normalised, and a change of key SET is audited by names only -- a value never reaches the
audit trail. A plain module, so the box's H4 (`setup_inbox`) and the ninja route share it.
"""

from __future__ import annotations

from .models import ProjectCredential, ProjectSettingChange


class AppEnvRefused(ValueError):
    """The message is user-facing: it names the key and why."""


def merge(project, env: dict, remove=(), *, changed_by=None) -> dict:
    """Upsert `env`, delete `remove`, leave every other stored key alone. The merged dict."""
    from .cage.scrubbed_env import strip_env_quotes, user_env_rejection

    # Dotenv-normalize on save: users paste `KEY="value"` lines verbatim; a stored
    # literal quote crashes the booting app's own config (cal.com 'Invalid rewrites').
    env = {str(k): strip_env_quotes(str(v)) for k, v in (env or {}).items()}
    for k in env:
        reason = user_env_rejection(k)
        if reason:
            raise AppEnvRefused(f'Env var {k!r}: {reason}.')
    cred, _ = ProjectCredential.objects.get_or_create(project=project)
    stored = cred.app_env
    old_keys = sorted(stored.keys())
    merged = {**stored, **env}
    for k in remove or ():
        merged.pop(str(k), None)
    cred.app_env = merged
    cred.save(update_fields=['app_env_enc', 'updated_at'])
    new_keys = sorted(merged.keys())
    if new_keys != old_keys:
        ProjectSettingChange.objects.create(
            project=project,
            field='app_env',
            old_value=','.join(old_keys)[:200],
            new_value=','.join(new_keys)[:200],
            changed_by=changed_by,
        )
    return merged
