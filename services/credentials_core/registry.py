"""Which credentials exist, where their secret sits, and what each one can be used for.

The ONLY place an integration name maps to code. Every other module in this package — and
every consumer — reaches a row through `kind_for` / `row_for` and imports the names from
here, so adding a credential is a row plus a store that can serve it, never a new branch at
a call site. `test_registry_contract.py` walks the AST and fails on the literals anywhere
else, the same gate `llm_core/providers` runs over vendor names.

THE KIND IS DERIVED BY DEFAULT, AND ONE HOST STORES THE ANSWER. `kind_for(integration,
execution_mode)` is the old locked rule — local implies the Claude subscription, cloud implies
a metered API key — and it is still what a caller that passes nothing else gets, which is
every orchestrator call. The Django backend now keeps the choice per project
(`Project.model_access`), because it serves local and cloud projects from one process and the
plane stopped answering the question: a host that knows the stored choice passes it as
`model_access` and that picks the Anthropic kind instead of the plane. It selects nothing for
any other integration, and a value this module has not heard of is an absent capability.

ABSENT ON PURPOSE — openai, google and the Codex `auth.json` blob are NOT rows here. They
stay in `ProjectCredential.provider_keys`, which already has a screen and seven readers, and
they were never the complaint: nobody types an OpenAI key into two places. This is
a declared absent capability, not an oversight. The fix for the model picker's two-store bug
is to resolve anthropic INTO that provider map, not to move the rest of it out.

WHY `endpoint` IS A ROW WHEN THOSE ARE NOT — the same test, answered the other way. It is not
a pasted vendor key. It is a TARGET (the URL of a server the user runs) plus an OPTIONAL
token, so it is the only credential in the product with a reachable thing to test: the same
`GET /v1/models` that validates it discovers what that server serves, which is why nobody has
to type a model id. And it physically cannot live where the others live —
`ProjectCredential.provider_keys` `str()`-coerces its values, so a `{base_url, auth_token}`
pair stringifies into junk the moment it is saved.

TWO KINDS, ONE PER PLANE, AND THE PLANE IS THE WHOLE POINT. The URL a project may legitimately
name is decided by where that project RUNS. A laptop reaching `http://localhost:11434` is the
NORMAL case — Ollama and LM Studio publish there, and a machine reaching its own port reaches
nothing it was not already holding. The identical URL from the cloud plane is a varic server
being told to call itself: SSRF, and a surface with no equivalent anywhere else in the
product. The derived-kind machinery already encodes the plane, so the guard rides the kind
(Test server's `private_ok` is read off it) instead of an `if execution_mode ==` at whichever call site
remembers. One credential SHAPE still serves both — only the URL's value differs.
"""

from typing import NamedTuple

#: Integrations. These strings appear in this module and nowhere else in the package.
GITHUB = 'github'
ANTHROPIC = 'anthropic'
#: Any server the user runs that speaks the Anthropic Messages API — vLLM, llama.cpp,
#: Ollama, LM Studio, LiteLLM. The same name `llm_core/providers/endpoint.py` is registered
#: under, because a credential and the vendor it feeds naming the same thing differently is
#: one more translation table nobody maintains.
ENDPOINT = 'endpoint'

#: Kinds — derived from (integration, execution_mode), or picked by a stored `model_access`.
GITHUB_PAT = 'github_pat'
ANTHROPIC_API_KEY = 'anthropic_api_key'
ANTHROPIC_SUBSCRIPTION = 'anthropic_subscription'
ENDPOINT_SERVER_LOCAL = 'endpoint_server_local'
ENDPOINT_SERVER_CLOUD = 'endpoint_server_cloud'

#: A CAPABILITY this package's own code asks rows about by name, so it is spelled once here
#: like everything else. `capabilities` is otherwise an open vocabulary read by surfaces.
#:
#: `keyless` means a credential of this kind may be USED, and validated, with no secret at
#: all: a llama-server started without --api-key is a supported configuration, and the shared
#: "no secret is stored" refusal must not fire on it.
KEYLESS = 'keyless'

#: The plane a project executes on. Only 'local' is named; everything else is cloud, which
#: is how `runner_host.py` reads it too — a new plane inherits the metered path rather than
#: silently resolving to a subscription token no server holds.
LOCAL = 'local'

#: The other plane, named so a host that KNOWS which one it is can say so instead of passing
#: a project field that answers a different question. `execution_mode` says where a project
#: RUNS; `kind_for` asks where its credential is HELD, and on the cloud plane that is always
#: a metered API key — a cloud-stored Anthropic secret is one whether the project runs its
#: jobs here or on someone's Mac. Reading the two as the same fact is what made the Django
#: readers refuse to serve a local-mode project the key it had just been given.
CLOUD = 'cloud'

#: Integrations that have a SHARED identity — one secret the platform holds on behalf of many
#: tenants. GitHub has one (varic-bot); Anthropic has none on either plane.
#:
#: Declared here rather than branched on in `resolve` because this package's rule is that an
#: integration name appears in this module and nowhere else. It carries a real behaviour: the
#: identity choice is a GITHUB choice, and a project that picked varic-bot for its reviews
#: must not thereby lose the Claude credential sitting in its own keychain — which is exactly
#: what happened while `resolve` short-circuited on the identity before it looked at any row.
SHARED_IDENTITY_INTEGRATIONS = frozenset({GITHUB})


class CredentialKind(NamedTuple):
    """One row. `secret_key` is the key inside a connection's secret_config that holds the
    value — the single fact a store needs in order to serve `secret()` without branching on
    the integration itself.

    `capabilities` is an OPEN vocabulary and `can()` answers False for anything it has not
    heard of, so a surface can introduce a capability without every row being edited first.
    """

    integration: str
    kind: str
    secret_key: str
    capabilities: frozenset
    label: str

    def can(self, capability):
        return capability in self.capabilities


#: The ONE (integration, kind) -> row mapping.
REGISTRY = {
    (GITHUB, GITHUB_PAT): CredentialKind(
        GITHUB,
        GITHUB_PAT,
        'token',
        frozenset({'git-push', 'pr-write', 'review-post'}),
        'GitHub personal access token',
    ),
    (ANTHROPIC, ANTHROPIC_API_KEY): CredentialKind(
        ANTHROPIC,
        ANTHROPIC_API_KEY,
        'api_key',
        # 'provider-key': this kind, and only this kind, belongs in the provider map the
        # model picker and the claim gate read. A subscription token is not billable API
        # access and must never be poured into that map.
        frozenset({'provider-key', 'metered-api'}),
        'Anthropic API key',
    ),
    (ANTHROPIC, ANTHROPIC_SUBSCRIPTION): CredentialKind(
        ANTHROPIC,
        ANTHROPIC_SUBSCRIPTION,
        # Where it is held depends on the host. The orchestrator gets it from the desktop's
        # OS keychain through the VARIC_ORCH_OAUTH_TOKENS spawn seam, not from secret_config.
        # The Django backend keeps it in `Connection.secret_config` under this key, and
        # serves it only where `MODEL_ACCESS_SUBSCRIPTION_STORE` is on (the desktop profile;
        # off on hosted). One key name for both, so neither has anything to translate.
        'oauth_token',
        frozenset({'harness-cli'}),
        'Claude subscription',
    ),
    # ONE SHAPE, TWO ROWS. Both hold the same `{base_url, auth_token}` pair and differ only
    # in what `validate` will let the URL point at (see the module docstring). The
    # capabilities are the same two `llm_core/providers/registry.py` gives the vendor, said
    # on the credential side: a surface that must collect a URL, and a probe that must not
    # demand a secret, both need to know without naming the integration.
    (ENDPOINT, ENDPOINT_SERVER_LOCAL): CredentialKind(
        ENDPOINT,
        ENDPOINT_SERVER_LOCAL,
        'auth_token',
        frozenset({KEYLESS, 'endpoint-target'}),
        'Your server',
    ),
    (ENDPOINT, ENDPOINT_SERVER_CLOUD): CredentialKind(
        ENDPOINT,
        ENDPOINT_SERVER_CLOUD,
        'auth_token',
        frozenset({KEYLESS, 'endpoint-target'}),
        'Your server',
    ),
}

INTEGRATIONS = frozenset(integration for integration, _ in REGISTRY)

#: `Project.model_access` values — how a project pays for Claude. Spelled here because
#: `_KIND_BY_ACCESS` is keyed on them and the backend's model field stores exactly these.
API_KEY = 'api_key'
SUBSCRIPTION = 'subscription'

#: (local kind, cloud kind) per integration. A table rather than an if-chain so the
#: derivation stays one expression as planes or integrations are added.
_KIND_BY_PLANE = {
    GITHUB: (GITHUB_PAT, GITHUB_PAT),
    ANTHROPIC: (ANTHROPIC_SUBSCRIPTION, ANTHROPIC_API_KEY),
    ENDPOINT: (ENDPOINT_SERVER_LOCAL, ENDPOINT_SERVER_CLOUD),
}


#: integration -> {model_access: kind}, for the integrations a stored choice selects between.
_KIND_BY_ACCESS = {
    ANTHROPIC: {API_KEY: ANTHROPIC_API_KEY, SUBSCRIPTION: ANTHROPIC_SUBSCRIPTION},
}


def kind_for(integration, execution_mode, model_access=None):
    """The credential kind this project needs, or None for an integration with no row.

    None rather than a raise: an unknown integration is an absent capability, and a caller
    that asked about one gets the same refusal as a project with no credential.

    `model_access` is the host's STORED choice and, when given, beats the plane for the
    integrations it selects between. Omitted, the plane decides exactly as it always has.
    """
    pair = _KIND_BY_PLANE.get(integration)
    if pair is None:
        return None
    by_access = _KIND_BY_ACCESS.get(integration)
    if model_access is not None and by_access is not None:
        return by_access.get(model_access)
    return pair[0] if execution_mode == LOCAL else pair[1]


def row_for(integration, kind):
    """The registry row, or None. Callers read `secret_key`, `capabilities` and `label`."""
    return REGISTRY.get((integration, kind))


def kinds_with(capability) -> frozenset:
    """Every kind whose row declares `capability`.

    So a rule that applies to a PROPERTY of a credential — `validate`'s "this one may have no
    secret" — is written against the property and not against a list of kinds kept in step by
    hand. A row that gains the capability gains the behaviour, which is the whole bargain of
    having a registry.
    """
    return frozenset(row.kind for row in REGISTRY.values() if row.can(capability))
