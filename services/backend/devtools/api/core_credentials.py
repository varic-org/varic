"""Credential validation and the status projection.

Lifted verbatim out of `api.py`, which re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

import logging

from django.conf import settings
from django.utils import timezone
from ninja.errors import HttpError

from credentials_core import (
    ANTHROPIC,
    ANTHROPIC_API_KEY,
    GITHUB,
    GITHUB_PAT,
    TOKEN_SCOPES,
    VALIDATED_AT,
    VALIDATION_ERROR,
    row_state,
    unasked,
    usable,
    validate,
    vendor_keys,
)

from .. import agents_chatgpt, api
from ..credresolve import (
    TEAM,
    model_access_of,
    own_keys,
    resolved_anthropic,
    resolved_github,
    resolved_keys,
    scope_q,
    subscription_token_for,
)
from ..model_catalog_gen import ENDPOINT_PROVIDER
from ..model_catalog_gen import provider_for as _catalog_provider_for
from ..models import Project
from ..schemas import CredentialStatusOut
from .core_harness import _endpoint_ready

log = logging.getLogger('varic.devtools')


def _chatgpt_account(project) -> str:
    """The ChatGPT account agents sign in as ('signed in' when it names none), '' when none."""
    text = agents_chatgpt.stored(project)
    return (agents_chatgpt.account(text) or 'signed in') if text else ''


def _credentials_valid(project, harness_override=None) -> bool:
    """True if the project's stored credentials are usable for a run: a valid
    GitHub token PLUS a credential for EVERY provider the project's resolved
    harness actually bills to — Claude models need the validated Anthropic key,
    any other provider needs its key stored (extra provider keys have no
    validator yet, so presence is the gate). Single source of truth shared by
    the UI run gate (_assert_run_allowed) and the runner claim gates
    (next_job*/next_scan). Widened with RUNNABLE_RUNTIMES (2026-08-06): a
    project connected only to OpenAI running a GPT-only harness must be
    executable — demanding an Anthropic key it never uses made that a
    configuration that could never run.

    `status` reads `credresolve`, so this answers for whichever credential acts: an
    Integrations GitHub connection, a workspace key, the team pass."""
    from .. import local_box

    status = _credential_status_out(project)
    on_subscription = _spends_subscription(project)
    if local_box.runs_here(project):
        # The runner beside this backend is handed its credentials from this database
        # (C4) and delivers a branch in the folder: no GitHub is needed, and the model
        # credential is, for every provider the harness bills -- the same test the
        # checklist's first step and the scan gate apply. A key whose check failed is not
        # one (`credentials_core.state`: a recorded error refuses, as it does on hosted).
        providers = api._harness_providers(project, override=harness_override)
        return bool(providers) and all(
            _provider_credential_ok(project, status, p, harness_override) for p in providers
        )
    if project.execution_mode == project.ExecutionMode.LOCAL:
        # Local execution: GitHub is all delivery needs, and a local run with none still
        # leaves a branch on the machine — so a project that chose its Claude subscription
        # and stored the token can run without GitHub. A local project on an API key keeps
        # the old answer: the backend vouches for the GitHub credential only.
        return status.github_valid or (on_subscription and status.subscription_set)
    if not status.github_valid:
        return False
    providers = api._harness_providers(project, override=harness_override)
    if not providers:
        return False
    for provider in providers:
        if provider == ENDPOINT_PROVIDER:
            if not _endpoint_ready(project, harness_override):
                return False
        elif provider == 'anthropic':
            # The credential the project CHOSE: a subscription project spends its token on
            # Claude models, so demanding an API key it will never use would refuse it.
            if not (status.subscription_set if on_subscription else status.anthropic_valid):
                return False
        elif provider not in status.provider_keys_set:
            return False
    return True


def _provider_credential_ok(project, status, provider, harness_override=None) -> bool:
    """Whether the credential this project would spend on `provider` is there: for Claude the
    one it CHOSE (subscription token or validated key), for its own server a stored server whose
    models tested ready, else its stored key (OpenAI: or a ChatGPT sign-in it spends here)."""
    if provider == ENDPOINT_PROVIDER:
        return _endpoint_ready(project, harness_override)
    if provider == 'anthropic':
        on_subscription = api._spends_subscription(project)
        return status.subscription_set if on_subscription else status.anthropic_valid
    return provider in status.provider_keys_set or (
        provider == 'openai' and agents_chatgpt.spends(project)
    )


def scan_claimable(project) -> bool:
    """THE credential gate for a rulebook scan: the claim (`next_scan`), the rescan route,
    the create/credential-write nudge, the box's derived scan unit and the status sentences
    all read it, so none can queue or promise a scan the claim would refuse.

    A scan of a folder on this computer (`local_box.runs_here`) clones nothing, so it needs
    no GitHub at all -- only the credential for the model the auditor runs on, and that one
    for real: a local run's "GitHub is enough" would claim a scan with no model to run it.
    Everywhere else it is the run gate, unchanged.

    No auditor (no AI selected) is never claimable. One on the project's own server is, once
    that model passed Test server (`_provider_credential_ok`): it runs on pi."""
    from .. import local_box

    if api._scan_refusal(project):
        return False
    if not local_box.runs_here(project):
        return api._credentials_valid(project)
    provider = _catalog_provider_for(api._scan_agent_models(project)['auditor'])
    return _provider_credential_ok(project, api._credential_status_out(project), provider)


def _on_llm_proxy(project) -> bool:
    """Whether this project's model calls go through Varic's LLM proxy (R435): the proxy is
    on, the project is assigned to a box, and its workspace runs on boxes. Those are the
    projects whose runner a box supervises, which is who `runner_host._through_the_proxy`
    hands job tokens to instead of keys."""
    boxed = project.box_id is not None
    return bool(settings.VARIC_BOX_LLM_PROXY and boxed and api._runs_on_box(project))


#: The one sentence a Claude subscription is refused with.
SUBSCRIPTION_ONLY_HERE = (
    'A cloud project uses an Anthropic API key. A Claude subscription can only be used by '
    'a project that runs on your computer.'
)


def _subscription_allowed(execution_mode, here) -> bool:
    """THE rule for who may use a Claude subscription, asked by every route that offers,
    accepts, stores or spends one: never a cloud project, and where this backend stores
    subscription tokens (the desktop profile) only a project that runs on this computer
    (`here`: `local_box.runs_here`, or at a create a folder to attach).

    Where no token is stored (hosted) nothing runs here, and a LOCAL record's `subscription`
    is the Claude login of the machine that runs it: no token is accepted or served, and
    the record keeps the answer it has always had."""
    if execution_mode == Project.ExecutionMode.CLOUD:
        return False
    return here or not settings.MODEL_ACCESS_SUBSCRIPTION_STORE


def _may_use_subscription(project) -> bool:
    from .. import local_box

    return _subscription_allowed(project.execution_mode, local_box.runs_here(project))


def _spends_subscription(project) -> bool:
    """Whether this project's runs spend its Claude subscription: it chose that, it may
    (`_subscription_allowed`), and no box runs it. A row that says `subscription` where it
    may not -- a cloud project from before the rule -- spends nothing, whatever token is
    stored: it is a project with no credential until it is switched to an API key. A box
    project is on API keys through the proxy whatever it chose before its workspace cut
    over -- the one rule the runner's credential fetch and the run gate share, so the gate
    never vouches for a credential the runner will not be handed."""
    chose = model_access_of(project) == Project.ModelAccess.SUBSCRIPTION
    return chose and _may_use_subscription(project) and not _on_llm_proxy(project)


def _refuse_subscription_on_proxy(project) -> None:
    """A subscription token is a raw vendor credential on the machine that runs the job; a
    box project is promised that none ever is."""
    if _on_llm_proxy(project):
        raise HttpError(
            409,
            "This project runs on your workspace's worker, where model calls go through Varic "
            'and no Claude credential is placed on the machine. It can only use an API key.',
        )


def _refuse_subscription_elsewhere(execution_mode, here) -> None:
    """Before a project is put on the subscription, at a create or a switch."""
    if not _subscription_allowed(execution_mode, here):
        raise HttpError(409, SUBSCRIPTION_ONLY_HERE)


def _refuse_storing_subscription(project) -> None:
    """Before a Claude subscription token is written. Where the store is off (hosted, until
    the owner turns `MODEL_ACCESS_SUBSCRIPTION_STORE` on) no token is accepted at all."""
    from .. import local_box

    if not settings.MODEL_ACCESS_SUBSCRIPTION_STORE:
        raise HttpError(
            409,
            'This server does not store Claude subscription tokens. Use an API key here, or '
            "run the project on your own computer, where it uses that computer's Claude login.",
        )
    _refuse_subscription_elsewhere(project.execution_mode, local_box.runs_here(project))
    _refuse_subscription_on_proxy(project)


def _subscription_unavailable(execution_mode, here, project=None) -> str:
    """'' when switching to the Claude subscription would be accepted, else the sentence
    the switch is refused with -- the SAME refusals `_set_model_access` and a create raise,
    asked up front so a screen can say so before anyone presses."""
    try:
        _refuse_subscription_elsewhere(execution_mode, here)
        if project is not None:
            _refuse_subscription_on_proxy(project)
    except HttpError as refusal:
        return str(refusal.message)
    return ''


def _model_access_for(value, execution_mode, here=False, claude=True) -> str:
    """The `model_access` a create stores. Unnamed, it is what the plane used to imply --
    a local project on the subscription -- wherever that is allowed, so a client that
    predates the field gets the project it always got and is never refused for a choice
    it did not make. `claude` is whether the project's AI runs any Claude model: one that
    runs none has no Claude subscription to be on, and is never defaulted onto it."""
    if value is None:
        local = execution_mode == Project.ExecutionMode.LOCAL
        if local and claude and _subscription_allowed(execution_mode, here):
            return Project.ModelAccess.SUBSCRIPTION
        return Project.ModelAccess.API_KEY
    if value not in Project.ModelAccess.values:
        raise HttpError(400, f'Invalid model_access: {value}')
    return value


def _set_model_access(project, value) -> None:
    """PATCH: switch how the project pays for Claude. The caller saves."""
    from .. import local_box

    value = _model_access_for(value, project.execution_mode)
    if value == project.model_access:
        return
    if value == Project.ModelAccess.SUBSCRIPTION:
        _refuse_subscription_elsewhere(project.execution_mode, local_box.runs_here(project))
        _refuse_subscription_on_proxy(project)
    project.model_access = value


def _run_gate_enforced(project=None) -> bool:
    """Whether a run of `project` must pass `_credentials_valid` first: where the setting
    says so (hosted production), and always for a project that runs on this computer. Its
    checklist says "connect model access" and its scan refuses without it; a ticket that
    started anyway was the third answer to one question."""
    from .. import local_box

    # getattr fallback is purely defensive — the setting is always defined in settings.py.
    if getattr(settings, 'CREDENTIAL_RUN_GATE_ENFORCED', False):
        return True
    return project is not None and local_box.runs_here(project)


# ── Per-project credentials (MULTI_TENANT_CREDENTIALS_PLAN.md) ──────────────────
# Secrets are write-only and Fernet-encrypted at rest (see devtools.crypto). They
# are NEVER echoed in any response, logged, or written to RunJob.log_text.
# github_repo is NOT stored on ProjectCredential — Project.github_repo is the
# single source of truth (returned in status, used by the runner).


def _validate_github_token(token: str, github_repo: str = '') -> tuple[bool | None, list, str]:
    """The vendor's verdict on a GitHub PAT, in this module's historical tuple shape.

    THE CHECK ITSELF MOVED to `credentials_core.validate` (2026-09-07) and this is now a
    thin adapter. It moved because the local orchestrator cannot import a Django module and
    therefore had no GitHub check at all, while both planes read the stamps it writes — a
    validator on one plane feeding a reader on two is the two-store defect in the validation
    layer. The classic-scope-then-fine-grained-repo-probe logic is unchanged; only its
    address is.

    The tuple stays because ~30 patch sites name this symbol (`devtools.api.
    _validate_github_token`): a shape change would rewrite them all for no behavioural gain.

    The first value is None when GitHub could not be reached: nothing was said about the
    token (`_stamp`), the same answer `_validate_anthropic_key` gives.
    """
    verdict = validate(GITHUB_PAT, token, github_repo=github_repo)
    ok = None if verdict.unreached else verdict.ok
    return ok, list(verdict.scopes or []), verdict.error


def _validate_anthropic_key(key: str) -> tuple[bool | None, str]:
    """Zero-token, unbilled auth check. Adapter over `credentials_core.validate` — see
    `_validate_github_token` for why it moved.

    The first value is None when Anthropic could not be reached: nothing was said about the
    key, which is neither of the other two answers (`_stamp`)."""
    verdict = validate(ANTHROPIC_API_KEY, key)
    return (None if verdict.unreached else verdict.ok), verdict.error


def _connection_row(project, connection_id):
    """The `Connection` a resolution came out of: the project's own row or its workspace's, the
    two rungs the resolver reads (D3). Imported per-call: `agentbuilder` imports `devtools`
    freely, so a module-level import the other way closes the loop."""
    from agentbuilder.models import Connection

    rungs = Connection.objects.filter(scope_q(project) | scope_q(None, project.workspace))
    return rungs.filter(pk=connection_id).first()


def _validation_state(project, resolved) -> tuple:
    """What the record that ACTS says about its own validation.

    Returns `(valid, validated_at_iso, scopes, error)`.

    The record is found through `Resolved.connection_id` and never re-derived: a projection
    that guessed which row acted could disagree with the resolver that spent the secret,
    which is the class of defect this phase deletes.

    THE VERDICT IS `credentials_core.state`'s, NOT THIS MODULE'S, and that is the 2026-09-08
    change. The rule was written here AND, separately, in `credentialState.ts` — and the two
    disagreed about the most common row in the product: an unstamped connection read VALID
    here and let the claim gate spend it, while the screen read the same row as `unchecked`
    and warned the user it was unverified. Two readers disagreeing about one credential is
    the defect this phase exists to delete, arriving in the reader layer; both now read one
    answer, and the surface is SERVED it (`ConnectionRow.state`) rather than deriving a
    second one. The answer itself is unchanged — silence is still not a refusal, for the
    reason `state.py` records — so nothing that ran before refuses now.

    The shared varic-bot has no per-project record at all, and never had one to validate: a
    project that chose it is vouched for by the server operator who provisioned it.
    """
    if resolved is None:
        return False, None, [], ''
    if resolved.connection_id is None:
        # The shared bot acted — `resolve` hands out the shared identity for 'bot' and for
        # nothing else, and it already returned None above if the bot is unprovisioned.
        return True, None, [], ''
    row = _connection_row(project, resolved.connection_id)
    config = getattr(row, 'public_config', None) or {}
    return (
        usable(row_state(config, getattr(row, 'integration', ''), project.execution_mode)),
        config.get(VALIDATED_AT),
        list(config.get(TOKEN_SCOPES) or []),
        config.get(VALIDATION_ERROR) or '',
    )


def _stamp(project, integration, resolved, ok, scopes, error) -> None:
    """Record one validation outcome, on the connection that ACTS.

    One record, one stamp. It used to write the `ProjectCredential` columns too, so that a
    Step-4 revert found current values and so that adoption — which re-ran on every save —
    could not overwrite a fresh result with a stale one. Both reasons died with the columns
    (Step 6b): there is nothing to revert to and nothing that mirrors.

    A resolution with no row is the shared bot, which has no per-project record to stamp.

    `ok is None`: the vendor could not be reached, so there is no outcome. The record goes
    back to not checked -- usable, as a key nobody has asked about is -- rather than to
    refused: a network failure at save time is not Anthropic rejecting the key. What an
    earlier check said goes too; it may have been about a different secret.
    """
    now = timezone.now() if ok else None
    if resolved is None or resolved.connection_id is None:
        return
    row = _connection_row(project, resolved.connection_id)
    if row is None:
        return
    if ok is None:
        log.warning(
            'project %s: %s could not be reached to check its credential (%s)',
            project.pk, integration, error,
        )  # fmt: skip
        row.public_config = unasked(row.public_config)
        row.save(update_fields=['public_config'])
        return
    stamps = {
        VALIDATED_AT: now.isoformat() if now else None,
        VALIDATION_ERROR: '' if ok else error,
    }
    if integration == GITHUB:
        stamps[TOKEN_SCOPES] = list(scopes)
    row.public_config = {**(row.public_config or {}), **stamps}
    row.save(update_fields=['public_config'])


def _revalidate_credential(project) -> None:
    """Validate the credentials that ACT for this project and stamp the records holding them.

    BEHAVIOUR CHANGE (Step 4): the secrets validated are the RESOLVED ones, not
    `cred.github_token` / `cred.anthropic_key`. On a project whose token lives in an
    Integrations connection this used to validate a column the run would never spend —
    reporting a stale Settings token as the project's health while the connection did the
    work. Validating anything other than the credential that acts is a status that cannot be
    trusted, which is worse than no status.

    A credential is 'valid' iff it resolves AND its stamp is non-null (D1 store-but-flag:
    validation only FLAGS status, it never rejects the write or discards the secret).

    TAKES THE PROJECT, not a `ProjectCredential`. It used to take the row because the row
    held the stamps; the stamps live on the connection that acts (Step 6b), so a caller that
    had to conjure an empty row first was conjuring it for nothing — and `revalidate` did
    exactly that for a project whose credentials are all connections.
    """
    for integration, resolved, validate_one in (
        (GITHUB, resolved_github(project), _github_verdict),
        (ANTHROPIC, resolved_anthropic(project), _anthropic_verdict),
    ):
        if resolved is None:
            continue
        ok, scopes, err = validate_one(project, resolved.value)
        _stamp(project, integration, resolved, ok, scopes, err)


def _github_verdict(project, token):
    return api._validate_github_token(token, project.github_repo)


def _anthropic_verdict(project, key):
    ok, err = api._validate_anthropic_key(key)
    return ok, [], err


def _credential_status_out(project) -> CredentialStatusOut:
    """The project's credential health, read off whichever records actually act.

    Sourced from `credresolve` rather than from `ProjectCredential`'s columns, so a project
    with NO credential row at all still reports `github_set=True` when an Integrations
    connection holds its token — the eight health chips, the run gate and the claim gate all
    read this one projection, and every one of them used to say "Not set" about a token the
    workflow nodes were already spending.

    `provider_keys_set` names every other vendor whose key acts -- project, workspace or team
    pass (`resolved_keys`, R635); `key_tails` only the project's own. A team pass is a Claude key
    the hosted side vouches for.
    """
    from .. import local_box
    from . import core_token_run as token_run

    github = resolved_github(project)
    anthropic = resolved_anthropic(project)
    gh_valid, gh_at, gh_scopes, gh_error = _validation_state(project, github)
    an_valid, an_at, _scopes, an_error = _validation_state(project, anthropic)
    keys = resolved_keys(project)
    team_claude = anthropic is None and keys.get(ANTHROPIC, ('', ''))[1] == TEAM
    if anthropic is None:
        # No API key to speak of: what the last run said about the subscription token.
        token_config = getattr(token_run._token_record(project)[1], 'public_config', None) or {}
        an_at = token_config.get(VALIDATED_AT)
        an_error = token_config.get(VALIDATION_ERROR) or ''
    cred = getattr(project, 'credential', None)
    unavailable = _subscription_unavailable(
        project.execution_mode, local_box.runs_here(project), project
    )
    token_at, token_error = token_run._token_verdict(project)
    return CredentialStatusOut(
        github_set=github is not None,
        anthropic_set=anthropic is not None or team_claude,
        github_valid=github is not None and gh_valid,
        anthropic_valid=(anthropic is not None and an_valid) or team_claude,
        github_validated_at=gh_at,
        github_token_scopes=gh_scopes,
        anthropic_validated_at=an_at,
        # De-duplicated: the two stamps are independent now, but a project whose GitHub and
        # Anthropic failed for the same reason (an unreadable key, say) would otherwise be
        # told about it twice.
        last_validation_error=' | '.join(dict.fromkeys(e for e in (gh_error, an_error) if e)),
        github_repo=project.github_repo or '',
        # names only, never values
        provider_keys_set=sorted(p for p in keys if p != ANTHROPIC),
        key_tails={v: vendor_keys.tail(k) for v, k in own_keys(project).items()},
        chatgpt_account=_chatgpt_account(project),
        provider_checks=dict(cred.provider_checks) if cred is not None else {},
        model_access=project.model_access,
        # Presence only. The token itself is never in any read response.
        subscription_set=subscription_token_for(project) is not None,
        endpoint_ready=_endpoint_ready(project),
        harness_providers=sorted(api._harness_providers(project)),
        subscription_validated_at=token_at,
        subscription_error=token_error,
        subscription_available=not unavailable,
        subscription_unavailable_reason=unavailable,
    )
