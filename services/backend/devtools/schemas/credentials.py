"""Per-project credentials and the app-env the booting app receives.

Moved verbatim out of devtools/api/__init__.py; re-exported from devtools.schemas.
"""

from ninja import Schema


class CredentialWriteIn(Schema):
    github_token: str | None = None
    anthropic_key: str | None = None
    # The project's Claude SUBSCRIPTION token. Write-only like the two above: no response
    # ever carries it, and status says `subscription_set` only. Storing one does not switch
    # the project to it — that is `model_access` on the project. `clear: ['subscription']`
    # removes it. Refused with a 409 where `MODEL_ACCESS_SUBSCRIPTION_STORE` is off (hosted),
    # and for a project that does not run on this computer.
    claude_oauth_token: str | None = None
    github_repo: str | None = None
    # Non-Anthropic provider API keys, {provider: key} — 'openai' today. Omitted
    # entirely = unchanged; an empty string for a provider CLEARS that key. Cloud
    # is API keys only; subscriptions are the desktop path (D2).
    provider_keys: dict | None = None
    # EXPLICIT revocation, and the only way there is one. Every writer on both planes is
    # guarded on non-blank (`credentials.py`, `projects.py`, `web_credentials.py`) so a blank
    # means "leave this alone" — which is right, and is why until now NO endpoint could clear
    # a credential at all. Naming an integration here ('github' / 'anthropic') is the opt-in
    # beside that guard. Clearing nulls the legacy column AND runs the adoption mirror, which
    # revokes the row adoption made from it (R292) — one half without the other leaves the
    # credential acting from a record the user cannot see.
    clear: list[str] = []


class CredentialStatusOut(Schema):
    github_set: bool
    anthropic_set: bool
    github_valid: bool
    anthropic_valid: bool
    github_validated_at: str | None = None
    github_token_scopes: list[str] = []
    anthropic_validated_at: str | None = None
    last_validation_error: str = ''
    github_repo: str = ''
    # WHICH non-Anthropic providers have a key — names only, never the values.
    provider_keys_set: list[str] = []
    # How the project pays for Claude ('api_key' | 'subscription'), and whether a
    # subscription token is stored. Never the token.
    model_access: str = 'api_key'
    subscription_set: bool = False
    # The project's own server, as a credential: stored, and every model its AI names there
    # passed Test server. No deployment key ever stands in for a project's own (R577).
    endpoint_ready: bool = False
    # The providers the project's resolved AI runs on (the run gate's own set; `endpoint` is
    # its own server). Empty: no AI selected. The room bar draws one chip per entry.
    harness_providers: list[str] = []
    # What the last run on this computer said about that token: when it worked, or the
    # sentence it was refused with. Its own two fields, so a check of an API key saved
    # beside it says nothing about the token. Both empty until a run has used it.
    subscription_validated_at: str | None = None
    subscription_error: str = ''
    # Whether this project may be switched to the Claude subscription, and the sentence
    # the switch would be refused with when it may not.
    subscription_available: bool = True
    subscription_unavailable_reason: str = ''
    # AI providers settings: each API key's recognisable ending ({"openai": "sk-…a3f9"}, anthropic
    # included) and its last vendor check ({vendor: {ok, at, error}}).
    key_tails: dict = {}
    provider_checks: dict = {}
    # The ChatGPT account agents sign in as, '' when none. Never the sign-in itself.
    chatgpt_account: str = ''


class CredentialCheckIn(Schema):
    # 'anthropic' | 'openai' | 'google' | 'openrouter'
    vendor: str


class ModelAccessOptionsOut(Schema):
    """The same two answers before a project exists, for the create dialog."""

    subscription_available: bool
    subscription_unavailable_reason: str = ''


class RunnerCredentialsOut(Schema):
    github_token: str | None = None
    anthropic_key: str | None = None
    # Every provider key, {provider: key}, INCLUDING anthropic — the shape the
    # runner picks a per-stage credential from, so a mixed harness (codezilla on
    # Claude, bughunter on GPT) resolves without a per-vendor field here.
    # `anthropic_key` above stays for older runners; both carry the same value.
    provider_keys: dict = {}
    github_repo: str = ''
    # '' when nobody could learn it: the runner takes its clone's `origin/HEAD`.
    default_branch: str = ''
    # v2: auth_mode is the project's stored `model_access`; oauth_token is its Claude
    # subscription token when that is 'subscription' and one is stored, else None.
    auth_mode: str = 'api_key'
    oauth_token: str | None = None
    # A runner a box supervises: the keys above are job tokens good only at Varic's /llm/
    # proxy, and these are the {vendor: base URL} its CLIs point at. Empty everywhere else.
    llm_base_urls: dict = {}
    # The project's own server for a model on it (`runner_endpoint.for_runner`): `base_url`
    # (pi's base on `wire`), `token`, `wire`, `windows` {model: tokens}. Under a box, Varic's
    # relay and a job token. {} when the AI names no model on a server.
    endpoint: dict = {}
    # A project on this computer signed in with ChatGPT: codex's whole `auth.json`, which its
    # OpenAI models spend in place of the key (then absent from `provider_keys`). '' elsewhere.
    codex_auth: str = ''


class AppEnvStatusOut(Schema):
    keys: list[str] = []
    count: int = 0


class AppEnvWriteIn(Schema):
    # MERGE/UPSERT semantics: `env` keys are added/overwritten over the stored set; every
    # other stored key is left untouched. `remove` deletes specific keys. The backend merges
    # server-side (decrypt → merge → re-encrypt) so a caller can add/edit/remove ONE var
    # without ever reading back — values never leave the box.
    env: dict[str, str] = {}
    remove: list[str] = []


class GitHubGrantTokenOut(Schema):
    """One GitHub grant's token, handed to the desktop shell so it can seal it.

    `account_login` rides along because the shell has to know WHOSE grant it just sealed
    without a second call — a login read from a different request could describe a different
    grant. Nothing else is on the wire: this response is a credential, and every extra field
    is another thing that ends up in a log somewhere.
    """

    token: str
    account_login: str = ''
