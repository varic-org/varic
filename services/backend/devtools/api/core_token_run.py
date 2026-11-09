"""What a finished run says about a project's Claude subscription token.

Nothing can ask the vendor about a subscription token, so a run is the only check it ever
gets. Split from `core_credentials.py` (the 500-line wall), which holds everything about
the credentials a vendor CAN be asked about.
"""

from django.utils import timezone

from credentials_core import ANTHROPIC, VALIDATED_AT, VALIDATION_ERROR

from ..credresolve import resolved_anthropic, resolved_subscription
from .core_credentials import (
    _catalog_provider_for,
    _connection_row,
    _spends_subscription,
    _stamp,
)

#: How the runner's Claude classifier opens the message of a run the vendor refused to
#: authenticate (`runner/runtime/claude.py`: an explicit 401/403, and a refusal the CLI
#: printed as its answer). The completion carries a kind and a message; the kind for both is
#: `infra`, shared with every other infrastructure failure, so the message is where the
#: runner keeps the difference. `devtools/tests/test_run_vouches_for_token.py` builds both
#: from the runner's own classifier, so a reworded sentence there fails here.
RUN_AUTH_REFUSED = (
    'Anthropic rejected the API key',
    'the model answered with a credential failure',
)
TOKEN_REFUSED = 'Claude did not accept this subscription token on the last run. Add a new token.'


def _token_record(project):
    """The record a run's outcome may speak for: the Claude subscription token of a project
    that runs on this computer and spends it, on a row that holds no API key.

    Nothing can ask the vendor about a subscription token, so a run is the only check it
    ever gets. Everywhere else the stamps keep the one meaning they have: the vendor's
    answer about the API key, written by `_revalidate_credential`. A row holding both
    secrets is left to that check, or a working token would vouch for a key nobody asked
    about."""
    from .. import local_box

    if not (local_box.runs_here(project) and _spends_subscription(project)):
        return None, None
    if resolved_anthropic(project) is not None:
        return None, None
    resolved = resolved_subscription(project)
    if resolved is None or resolved.connection_id is None:
        return None, None
    return resolved, _connection_row(project, resolved.connection_id)


#: What the last run said about the subscription TOKEN, on the record that holds it. Its own
#: two keys: the shared stamps above are rewritten by every check of an API key saved beside
#: it, and a token that worked still works when the project is switched away and back.
TOKEN_RUN_AT = 'subscription_validated_at'
TOKEN_RUN_ERROR = 'subscription_validation_error'


def _token_row(project):
    """The record holding the subscription token of a project that runs on this computer,
    whatever else that record holds."""
    from .. import local_box

    if not local_box.runs_here(project):
        return None
    resolved = resolved_subscription(project)
    if resolved is None or resolved.connection_id is None:
        return None
    return _connection_row(project, resolved.connection_id)


def _token_verdict(project) -> tuple:
    """`(checked at | None, refusal sentence)` for the stored subscription token."""
    config = getattr(_token_row(project), 'public_config', None) or {}
    return config.get(TOKEN_RUN_AT), config.get(TOKEN_RUN_ERROR) or ''


def _vouch_from_run(project, *, ok, since, model, error_kind='', error_message='') -> None:
    """Record what a finished run proved about the project's Claude subscription token.

    `ok`: the run did its work, so its model calls authenticated -> working, as of now.
    Failed with the runner's credential-refused message -> needs attention, with a sentence.
    Any other failure says nothing about the token and changes nothing.

    `model` is the model the run worked on: a run on another vendor's model never used the
    token. `since` is when the run was claimed: a token saved after that is not the one the
    run was handed, and is left alone."""
    refused = error_kind == 'infra' and (error_message or '').startswith(RUN_AUTH_REFUSED)
    if not (ok or refused):
        return
    if _catalog_provider_for(model) != 'anthropic':
        return
    token_row = _token_row(project) if _spends_subscription(project) else None
    if token_row is not None and not (since is not None and token_row.updated_at > since):
        token_row.public_config = {
            **(token_row.public_config or {}),
            TOKEN_RUN_AT: timezone.now().isoformat() if ok else None,
            TOKEN_RUN_ERROR: '' if ok else TOKEN_REFUSED,
        }
        token_row.save(update_fields=['public_config'])
    resolved, row = _token_record(project)
    if row is None or (since is not None and row.updated_at > since):
        return
    _stamp(project, ANTHROPIC, resolved, ok, [], '' if ok else TOKEN_REFUSED)


def _forget_run_verdict(project) -> None:
    """A subscription token was just saved: what the last run said was about the old one."""
    _resolved, row = _token_record(project)
    config = dict(getattr(row, 'public_config', None) or {})
    if VALIDATED_AT in config or VALIDATION_ERROR in config:
        config.pop(VALIDATED_AT, None)
        config.pop(VALIDATION_ERROR, None)
        row.public_config = config
        row.save(update_fields=['public_config'])
    # The token's own stamps go whenever the token changes, key beside it or not.
    row = _token_row(project)
    config = dict(getattr(row, 'public_config', None) or {})
    if TOKEN_RUN_AT in config or TOKEN_RUN_ERROR in config:
        config.pop(TOKEN_RUN_AT, None)
        config.pop(TOKEN_RUN_ERROR, None)
        row.public_config = config
        row.save(update_fields=['public_config'])
