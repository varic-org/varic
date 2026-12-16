"""Per-project credentials and app-env (write-only, encrypted at rest).

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from django.conf import settings
from django.http import HttpResponse
from ninja.errors import HttpError

from credentials_core import (
    ANTHROPIC,
    ANTHROPIC_API_KEY,
    ANTHROPIC_SUBSCRIPTION,
    GITHUB,
    vendor_keys,
)

from .. import api, app_env, box_move, providers, workspace_keys
from ..credresolve import (
    SUBSCRIPTION_FIELD,
    TEAM,
    WRITABLE,
    anthropic_key_for,
    clear_one_secret,
    clear_secret,
    has_github,
    own_keys,
    resolved_keys,
    subscription_token_for,
    team_workspace,
    use_own_keys,
    write_secret,
)
from ..credresolve.write import GITHUB_IS_THE_WORKSPACES
from ..harness.autopick import after_connect
from ..models import Project, ProjectCredential
from ..schemas import (
    AppEnvStatusOut,
    AppEnvWriteIn,
    CredentialCheckIn,
    CredentialStatusOut,
    CredentialWriteIn,
    ModelAccessOptionsOut,
)
from . import core_credentials

router = api.router


def refuse_github_token(data) -> None:
    """A project never writes the workspace's GitHub (R617): refused before anything is
    written, on this route and on project create."""
    if str(getattr(data, WRITABLE[GITHUB], None) or '').strip():
        raise HttpError(422, GITHUB_IS_THE_WORKSPACES)


#: The `clear` name for the Claude subscription token.
_CLEAR_SUBSCRIPTION = 'subscription'


def _apply_clears(project, names) -> None:
    """Revoke every identity the caller named — on the ONE record that holds it.

    A whole revocation now, where it used to be half of one. Both halves existed because
    there were two records: the legacy column and the connection row adoption made from it,
    each individually satisfiable while the credential went on acting. There is one record,
    so there is one deletion, and *"I removed my credential and it kept working"* — the
    sentence R292 exists to make impossible — has nowhere left to come from.

    `clear` stays an EXPLICIT opt-in beside the non-blank guard on the writes below, not a
    relaxation of it: the UI cannot echo a secret back, so a blank field is the normal state
    of a form nobody is editing and can never be read as "remove this".

    Checked against `WRITABLE`, the same table the writes use. GitHub is in it only so its
    field and its clear are refused by name: it is the workspace's (R617).

    Anthropic holds two secrets on one record, so each is revoked without the other:
    `subscription` takes the Claude subscription token, and `anthropic` takes the API key
    and leaves a stored token where it is.
    """
    for name in names:
        integration = str(name).strip().lower()
        if integration == _CLEAR_SUBSCRIPTION:
            clear_one_secret(project, ANTHROPIC, ANTHROPIC_SUBSCRIPTION)
        elif integration not in WRITABLE:
            raise HttpError(422, f'Cannot clear {name!r}: not a credential this project holds.')
        elif integration == GITHUB:
            # GitHub is the workspace's (R617): a project never removes the team's connection.
            raise HttpError(422, GITHUB_IS_THE_WORKSPACES)
        elif integration == ANTHROPIC and subscription_token_for(project) is not None:
            clear_one_secret(project, ANTHROPIC, ANTHROPIC_API_KEY)
        else:
            clear_secret(project, integration)


@router.get('/projects/{project_id}/credentials/', response=CredentialStatusOut)
def get_credential_status(request, project_id: int):
    project = api.get_owned_project_or_404(request, project_id)
    return api._credential_status_out(project)


@router.get('/model-access/options/', response=ModelAccessOptionsOut)
def model_access_options(request, execution_mode: str):
    """Whether a NEW project of this kind could run on a Claude subscription, for the
    create dialog: `GET credentials/`'s two capability fields before there is a project.
    Says nothing else about this server.

    `execution_mode` is the whole question. `cloud` is never; `local` is a project made
    from a folder on this computer, which is what a local create is where this backend
    reads folders (the in-process box transport)."""
    if execution_mode not in Project.ExecutionMode.values:
        raise HttpError(400, f'Invalid execution_mode: {execution_mode}')
    here = execution_mode == Project.ExecutionMode.LOCAL and settings.BOX_RPC_TRANSPORT == 'inproc'
    reason = core_credentials._subscription_unavailable(execution_mode, here)
    return ModelAccessOptionsOut(
        subscription_available=not reason, subscription_unavailable_reason=reason
    )


def _refuse_refused_gateway_keys(provider_keys) -> None:
    """A gateway's key (`live_models`) is asked of the gateway before it is kept, exactly as a
    workspace's is (`workspace_keys._check`): refused there, refused here; unreachable, kept."""
    for name, value in (provider_keys or {}).items():
        name, value = str(name).strip().lower(), str(value or '').strip()
        if value and (providers.BY_ID.get(name) or {}).get('live_models'):
            try:
                workspace_keys._check(name, value)
            except ValueError as exc:
                raise HttpError(400, str(exc)) from None


@router.put('/projects/{project_id}/credentials/', response=CredentialStatusOut)
def put_credentials(request, project_id: int, data: CredentialWriteIn):
    project = api.get_owned_project_or_404(request, project_id)
    refuse_github_token(data)
    subscription_token = str(getattr(data, SUBSCRIPTION_FIELD, None) or '').strip()
    if subscription_token:
        # Before anything is written: a refused request changes nothing.
        api._refuse_storing_subscription(project)
    _refuse_refused_gateway_keys(data.provider_keys)
    cred, _ = ProjectCredential.objects.get_or_create(project=project)

    if data.github_repo is not None:
        project.github_repo = data.github_repo
        project.save(update_fields=['github_repo'])

    # Revocation runs BEFORE the partial writes, so a request that both clears and sets the
    # same credential ends up SET. That is the honest reading of "clear this, and here is the
    # new one"; the reverse order would silently discard a secret the user just typed.
    _apply_clears(project, data.clear or [])
    # Partial write: only overwrite a key that was actually provided (non-blank), onto the
    # project's Connection — the record every reader resolves.
    value = str(getattr(data, WRITABLE[ANTHROPIC], None) or '').strip()
    if value:
        write_secret(project, ANTHROPIC, value)
    if subscription_token:
        write_secret(project, ANTHROPIC, subscription_token, kind=ANTHROPIC_SUBSCRIPTION)
        api._forget_run_verdict(project)
    if data.provider_keys is not None:
        # Partial, per provider: a key present and non-blank sets it, a key present
        # and BLANK clears that provider, and a provider absent from the dict is
        # left alone — so the UI can drop one vendor without resending the others.
        merged = dict(cred.extra_provider_keys)
        for name, value in data.provider_keys.items():
            name = str(name).strip().lower()
            if not name or name == 'anthropic':
                continue  # anthropic has its own field; never shadow it
            if str(value or '').strip():
                merged[name] = str(value).strip()
            else:
                merged.pop(name, None)
        cred.extra_provider_keys = merged
    if (
        subscription_token
        or str(getattr(data, WRITABLE[ANTHROPIC], None) or '').strip()
        or any(str(v or '').strip() for v in (data.provider_keys or {}).values())
    ):
        use_own_keys(project)
    # A key or a plan, one or the other, is what Connect Claude offers. With no plan held the
    # key is the project's only Claude connection, and the switch between the two (shown
    # only while both are held) is not on screen: a project left on `subscription` would
    # refuse every chat turn with "connect your subscription" beside an accepted key.
    if (
        (
            str(getattr(data, WRITABLE[ANTHROPIC], None) or '').strip()
            or _CLEAR_SUBSCRIPTION in (data.clear or [])
        )
        and project.model_access == Project.ModelAccess.SUBSCRIPTION
        and subscription_token_for(project) is None
        and ANTHROPIC in own_keys(project)
    ):
        core_credentials._set_model_access(project, Project.ModelAccess.API_KEY)
        project.save(update_fields=['model_access'])
    # A Check now stamp speaks for the key it checked: a new or removed key has none yet.
    touched = {*(data.clear or []), *(str(n).strip().lower() for n in data.provider_keys or {})}
    touched |= {i for i, f in WRITABLE.items() if str(getattr(data, f, None) or '').strip()}
    cred.provider_checks = {k: v for k, v in cred.provider_checks.items() if k not in touched}
    cred.save()

    # D1: secrets are already persisted above; validation only flags status, it
    # never rejects the write or discards the secret.
    api._revalidate_credential(project)
    api._maybe_enqueue_rulebook_scan(project)
    box_move.retry_copy(project)
    # What was stored: `provider_keys` never carries anthropic (it has its own field, above).
    connected = [
        p for p, v in (data.provider_keys or {}).items()
        if str(v or '').strip() and str(p).strip().lower() not in ('', ANTHROPIC)
    ]  # fmt: skip
    if str(getattr(data, WRITABLE[ANTHROPIC], None) or '').strip() or subscription_token:
        connected.insert(0, ANTHROPIC)
    if connected:
        after_connect(request, str(connected[0]).strip().lower(), project=project)
    return api._credential_status_out(project)


@router.post('/projects/{project_id}/credentials/revalidate/', response=CredentialStatusOut)
def revalidate_credentials(request, project_id: int):
    project = api.get_owned_project_or_404(request, project_id)
    # SEMANTIC, like the runner's: the 404 means "nothing to validate", and a project can
    # have plenty to validate and no `ProjectCredential` row at all — its identities live on
    # connections. A row check here would 404 the Revalidate button for exactly the projects
    # this phase creates. Nothing is created either: the stamps go on the connection that
    # acts, so there is no row to conjure.
    if not (has_github(project) or anthropic_key_for(project)):
        raise HttpError(404, 'No credentials to validate')
    api._revalidate_credential(project)
    api._maybe_enqueue_rulebook_scan(project)
    box_move.retry_copy(project)
    return api._credential_status_out(project)


@router.post('/projects/{project_id}/credentials/check/', response=CredentialStatusOut)
def check_credential(request, project_id: int, data: CredentialCheckIn):
    """AI providers → Check now: ask the vendor whether one API key works, and keep the answer."""
    project = api.get_owned_project_or_404(request, project_id)
    vendor = data.vendor.strip().lower()
    if vendor not in vendor_keys.VENDORS:
        raise HttpError(422, f'No check for {vendor!r}.')
    key, whose = resolved_keys(project).get(vendor, ('', ''))
    if not key:
        raise HttpError(404, f'This project holds no {vendor} key.')
    if whose == TEAM:
        # The pass is not a key, and a vendor must never see it: the team checks its own key.
        team = (team_workspace() or {}).get('name', 'the')
        raise HttpError(409, f"This project uses {team}'s team key through Varic.")
    # The instance the status below reads (the reverse one-to-one is cached on `project`),
    # not a second copy of the row — a fresh `get_or_create` here answered with the old stamp.
    cred = getattr(project, 'credential', None) or ProjectCredential.objects.create(project=project)
    cred.provider_checks = {**cred.provider_checks, vendor: vendor_keys.check(vendor, key)}
    cred.save(update_fields=['provider_checks'])
    return api._credential_status_out(project)


# ── Per-project app-env (user-supplied env vars for the booting app) ───────────
# Encrypted at rest on ProjectCredential.app_env, write-only, NEVER echoed. Merged
# UNDER the cage control layer at boot (build_scrubbed_env) so a user var can never
# clobber a control var or reintroduce a forbidden secret key. Status returns KEY
# NAMES only — values never leave the box.


def _app_env_status_out(project) -> AppEnvStatusOut:
    cred = getattr(project, 'credential', None)
    env = cred.app_env if cred is not None else {}
    keys = sorted(env.keys())
    return AppEnvStatusOut(keys=keys, count=len(keys))


@router.get('/projects/{project_id}/app-env/', response=AppEnvStatusOut)
def get_app_env_status(request, project_id: int, response: HttpResponse):
    """Status only: the KEY NAMES that are set + their count. Values NEVER returned."""
    project = api.get_owned_project_or_404(request, project_id)
    response['Cache-Control'] = 'no-store'
    return _app_env_status_out(project)


@router.put('/projects/{project_id}/app-env/', response=AppEnvStatusOut)
def put_app_env(request, project_id: int, data: AppEnvWriteIn, response: HttpResponse):
    """MERGE/UPSERT the project's app-env: `env` keys are added/overwritten, `remove` keys
    are deleted, every other stored key is left untouched. The backend merges server-side so
    a caller can change ONE var without reading back (values never leave the box). Every
    incoming key is validated (malformed / forbidden / reserved-prefix → 422 naming it). The
    audit row records key names only, NEVER values."""
    project = api.get_owned_project_or_404(request, project_id)
    try:
        app_env.merge(project, data.env, data.remove, changed_by=request.user)
    except app_env.AppEnvRefused as exc:
        raise HttpError(422, str(exc))
    response['Cache-Control'] = 'no-store'
    return _app_env_status_out(project)
