"""The runner's credential fetch.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from django.conf import settings
from django.http import HttpResponse
from ninja.errors import HttpError

from .. import agents_chatgpt, api, branch_truth, runner_endpoint
from ..api import RunnerTokenAuth
from ..credresolve import (
    POST_REVIEW,
    PROJECT,
    github_token_for,
    resolved_github,
    resolved_keys,
    subscription_token_for,
)
from ..models import Project
from ..schemas import RunnerCredentialsOut

router = api.router


@router.get('/runner/credentials/', auth=RunnerTokenAuth(), response=RunnerCredentialsOut)
def runner_credentials(request, response: HttpResponse):
    """Decrypted credentials for the project tied to the runner token. The project
    is derived SOLELY from the token — there is no project_id parameter, so one
    runner token can never read another project's secrets. Never logged."""
    rt = request.auth  # RunnerToken (select_related project__owner)
    project = rt.project
    # NO `purpose` HERE, EVER — this is the one endpoint that copies a secret off the box, to
    # whoever holds a runner token, and the resolver's default is the project's own credential.
    # The shared varic-bot PAT was reachable from this line: `review_identity` is an
    # owner-settable enum, a project create in local mode makes its own personal workspace, the
    # owner mints their own runner token, and so any tenant could name any repository the bot
    # can see and read the platform's PAT out of this response. The gate is the default rather
    # than a check bolted on here, so the next endpoint that forgets to ask is safe too.
    github_token = github_token_for(project)
    work = _box_unit(project)
    # Hosted with no box unit to scope a job token: the workspace's keys are the TEAM's, and a
    # team key never leaves the server. Only what the project holds itself is handed over.
    own_only = work is None and not getattr(settings, 'VARIC_HOST_TOKEN', '')
    found = resolved_keys(project)
    provider_keys = {p: k for p, (k, whose) in found.items() if not own_only or whose == PROJECT}
    # auth_mode IS the project's choice (`Project.model_access`), or on workspace AI what the
    # workspace holds (`credresolve.model_access_of`). Rows that predate the column hold what
    # the old derivation gave them (local => subscription, cloud => api_key).
    auth_mode = api._model_access_of(project)
    oauth_token = None
    if auth_mode == Project.ModelAccess.SUBSCRIPTION:
        if work is not None or not api._spends_subscription(project):
            # A box runs this project, so its model calls go through the proxy on job
            # tokens and no vendor credential is placed on the machine (R435) -- whatever
            # was chosen or stored before the workspace cut over. Saying 'subscription'
            # here makes the runner drop the API key and skip the proxy: a job with no auth.
            auth_mode = Project.ModelAccess.API_KEY
        else:
            # None where nothing is stored, and always where this server keeps no
            # subscription tokens (`MODEL_ACCESS_SUBSCRIPTION_STORE` off): a local project
            # then runs on the Claude login of the machine it is on, as it always has.
            oauth_token = subscription_token_for(project)
    # THE 404 IS SEMANTIC, and has to be: it used to fire when the `ProjectCredential`
    # ROW was missing, but that row now survives the consolidation (it still carries
    # `app_env` and the non-Anthropic provider keys), so a row-shaped test would have
    # turned "this project has no credentials" into a 200 full of nulls. The runner's
    # tested handling is of the 404, and a 200-with-nulls reaches it as a run that
    # starts and then cannot push. The question the endpoint answers is therefore
    # "is there anything resolvable here at all", not "is there a row".
    # A ChatGPT sign-in is the one credential OpenAI models spend where it is used, so the
    # OpenAI key is not handed over beside it: the runner can never quietly bill the key.
    codex_auth = agents_chatgpt.fresh(project) if agents_chatgpt.spends(project) else ''
    if codex_auth:
        provider_keys = {k: v for k, v in provider_keys.items() if k != 'openai'}
    server = runner_endpoint.for_runner(project, own_only=own_only)
    if not (github_token or provider_keys or oauth_token or codex_auth or server):
        raise HttpError(404, _no_credentials_detail(project))
    response['Cache-Control'] = 'no-store'
    provider_keys, llm_base_urls, token = _through_the_proxy(work, provider_keys, bool(server))
    if auth_mode == Project.ModelAccess.SUBSCRIPTION and llm_base_urls.pop('anthropic', None):
        # A Claude sign-in is spent at Anthropic: the team pass and its proxy address beside it
        # would point the CLI at the proxy with a token the proxy cannot read (401).
        provider_keys.pop('anthropic')
    if server and token:
        server = runner_endpoint.for_runner(project, (llm_base_urls['endpoint'], token))
    return RunnerCredentialsOut(
        endpoint=server,
        github_token=github_token,
        anthropic_key=provider_keys.get('anthropic'),
        # Every provider the project holds a key for, anthropic included. The runner
        # picks per stage from this, so a mixed-vendor harness needs nothing more.
        provider_keys=provider_keys,
        llm_base_urls=llm_base_urls,
        github_repo=project.github_repo or '',
        default_branch=branch_truth.of(project),
        auth_mode=auth_mode,
        oauth_token=oauth_token,
        codex_auth=codex_auth,
    )


#: A project whose model calls go through the relay, asked for credentials with no box unit
#: running to scope a job token to.
NO_BOX_UNIT = (
    'No worker job is running for this project, so no model credentials are handed out. '
    'Start the run from Varic.'
)


def _box_unit(project):
    """The box unit this runner is running under, or None when the project is not on the relay
    and is served its own credentials. The PLANE decides, not whether a unit happens to be
    running: a relayed project with none is refused (409), never handed the raw keys (R435)."""
    from .. import llm_tokens

    if not api._on_llm_proxy(project):
        return None
    work = llm_tokens.box_unit_for(project)
    if work is None:
        raise HttpError(409, NO_BOX_UNIT)
    return work


def _through_the_proxy(work, provider_keys: dict, server: bool) -> tuple[dict, dict, str]:
    """R435: a runner a box supervises gets job tokens for the vendors the proxy carries and
    the project holds a key for (and its own server, when it has one) -- never the keys --
    plus the base URLs to reach them, and the token itself. Any other vendor is dropped: the
    box must not hold its key, and a stage on it refuses by name. A runner not under a box
    (the fleet) is served exactly as before, with no token."""
    from .. import llm_tokens
    from ..credresolve import route_for

    if work is None:
        # On the desktop a team-sourced vendor is the team pass, spent at the hosted proxy.
        routed = {v: route_for(v, key) for v, key in provider_keys.items()}
        return provider_keys, {v: url for v, url in routed.items() if url}, ''
    vendors = [v for v in llm_tokens.PROXIED if provider_keys.get(v)]
    token = llm_tokens.mint(work, vendors + (['endpoint'] if server else []))
    return {v: token for v in vendors}, llm_tokens.base_urls(), token


def _no_credentials_detail(project) -> str:
    """WHICH refusal the runner is handed. One extra sentence for the case that is otherwise
    unexplainable: the project has GitHub set up — it posts reviews as varic-bot — and is told
    it has no credentials, because a coding run pushes branches and the shared bot is a byline
    the platform lends, never a token it hands out. Without this the owner sees "no
    credentials configured" about a project whose GitHub screen says connected.

    The wording is the whole message, not a code: `_fetch_credentials` currently prints its own
    fixed line and discards this body, so today the sentence lands in the API response and the
    server log rather than in the runner's console. Making the runner echo it is a
    `services/runner/main.py` change and belongs with whoever owns that file."""
    chose_bot = (getattr(project, 'review_identity', '') or 'account') == 'bot'
    if chose_bot and resolved_github(project, purpose=POST_REVIEW) is not None:
        return (
            'This project posts reviews as varic-bot, but a coding run pushes branches and '
            "opens PRs as the project itself. Connect this project's own GitHub credential "
            'in Integrations.'
        )
    return 'No credentials configured for this project'
