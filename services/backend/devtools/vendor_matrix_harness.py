"""The five AIs a project can run on, built the way the product stores each one, for the
vendor-matrix suites (`tests/test_vendor_matrix_*.py`, ANY_MODEL_PLAN slice 10).

A vendor here is a choice a person makes plus the credential that pays for it:

  anthropic           the Claude built-in, a validated Anthropic key
  openai              the codex built-in, the project's own OpenAI key
  google              the gemini built-in, the project's own Gemini key
  endpoint-chat       "My model": every role on the server's model, a server whose connect
                      found the Chat Completions wire, that model passed Test server
  endpoint-messages   the same on a server that speaks the Messages wire

Each suite asks the SAME question of all five, so a gate that forgets one vendor fails on
that vendor's row by name instead of passing on the four it remembered.

Not a `test_*` module: Django discovery collects none of it (`*_harness.py`, per the rulebook).
"""

from __future__ import annotations

import dataclasses
from unittest.mock import patch

from .factories import builtin_harness, give_anthropic, give_github, mkproject
from .model_catalog_gen import ENDPOINT_PREFIX, model_for_tier
from .models import DevToolsHarness, Project, ProjectCredential

#: A documentation name: resolves nowhere, so the cloud's SSRF guard is handed an address.
SERVER = 'https://gpu-01.acme.example'
SERVER_MODEL = 'qwen3:8b'
OWN = f'{ENDPOINT_PREFIX}{SERVER_MODEL}'
SERVER_KEY = 'zz-server-key-of-this-project'
#: Keys sitting in THIS process's environment. A project that holds none of its own must be
#: refused; none of these is ever spent for it (R577).
OPERATOR_ENV = {
    'ANTHROPIC_API_KEY': 'sk-ant-api03-OPERATOR-env-key',
    'OPENAI_API_KEY': 'sk-OPERATOR-env-openai',
    'GEMINI_API_KEY': 'OPERATOR-env-gemini',
    'GOOGLE_API_KEY': 'OPERATOR-env-google',
}
PROJECT_KEY = {
    'anthropic': 'sk-ant-api03-PROJECT-own',
    'openai': 'sk-PROJECT-own-openai',
    'google': 'PROJECT-own-gemini',
}
#: What the prod compose lights (docker-compose.prod.yml), and the desktop with it
#: (`settings_desktop` adds only `test_plane_parity.PROVEN_ON_DESKTOP_ONLY`).
LIT = {
    'VARIC_HTTP_PROVIDERS': 'openai,google,endpoint',
    'VARIC_HTTP_SURFACES': 'extract,classify,chat,agent,consul,plan-review,premap',
}


@dataclasses.dataclass(frozen=True)
class Vendor:
    key: str
    provider: str
    #: The built-in a person picks, '' for "My model" (a custom harness on the server model).
    harness: str
    #: The CLI / loop a ticket run of this vendor executes on (`runner` `dialect_for`).
    dialect: str
    wire: str = ''

    @property
    def on_server(self) -> bool:
        return self.provider == 'endpoint'

    def model(self, tier: str) -> str:
        """The model this vendor serves at `tier`; the server model has no ladder."""
        return OWN if self.on_server else model_for_tier(tier, self.provider)


VENDORS = (
    Vendor('anthropic', 'anthropic', 'claude', 'claude'),
    Vendor('openai', 'openai', 'codex', 'codex'),
    Vendor('google', 'google', 'gemini', 'pi'),
    Vendor('endpoint-chat', 'endpoint', '', 'endpoint', 'chat-completions'),
    Vendor('endpoint-messages', 'endpoint', '', 'endpoint', 'messages'),
)
BY_KEY = {v.key: v for v in VENDORS}


def my_model_harness(owner) -> DevToolsHarness:
    """What the wizard's "My model" stores: the writer on the server model, every other role
    defaulting to it (slice 3)."""
    from .harness.resolve import AGENT_MODEL_PERSONAS

    return DevToolsHarness.objects.create(
        id=f'my-model-{owner.pk}-{DevToolsHarness.objects.count()}',
        name=f'My model · {SERVER_MODEL}',
        owner=owner,
        is_builtin=False,
        worker_model=OWN,
        review_model=OWN,
        agent_models={a: OWN for a in AGENT_MODEL_PERSONAS},
    )


def harness_for(vendor: Vendor, owner):
    return my_model_harness(owner) if vendor.on_server else builtin_harness(vendor.harness)


def serve(project, vendor: Vendor, verdict='ready', **more) -> None:
    """Store the project's server as the connect + Test server leave it."""
    cred, _ = ProjectCredential.objects.get_or_create(project=project)
    cred.endpoint = {
        'base_url': SERVER,
        'auth_token': SERVER_KEY,
        'models': [SERVER_MODEL],
        'compat': {'wire': vendor.wire, 'models': {SERVER_MODEL: {}}},
        'checks': {'v': 2, 'models': {SERVER_MODEL: {'verdict': verdict}}},
        **more,
    }
    cred.save()


def give_key(project, vendor: Vendor) -> None:
    """The credential that pays for `vendor`, stored where the product stores it."""
    if vendor.on_server:
        serve(project, vendor)
    elif vendor.provider == 'anthropic':
        give_anthropic(project, PROJECT_KEY['anthropic'], validated=True)
    else:
        cred, _ = ProjectCredential.objects.get_or_create(project=project)
        cred.extra_provider_keys = {
            **cred.extra_provider_keys,
            vendor.provider: PROJECT_KEY[vendor.provider],
        }
        cred.save()


def on_workspace_key(project, provider: str) -> Project:
    """`project` set to its workspace's AI, with `provider`'s key held only there: what
    "Only me · this computer" saves (`WorkspaceCredential.extra_provider_keys`, R635)."""
    from .models import WorkspaceCredential

    row = WorkspaceCredential.of(project.workspace, create=True)
    row.extra_provider_keys = {**row.extra_provider_keys, provider: f'sk-WORKSPACE-{provider}'}
    row.save()
    Project.objects.filter(pk=project.pk).update(ai_source='workspace')
    return Project.objects.get(pk=project.pk)


def make(
    owner,
    vendor: Vendor | None,
    *,
    mode=Project.ExecutionMode.CLOUD,
    paid=True,
    github=True,
    name='',
    **fields,
):
    """A project that CHOSE `vendor` (None: chose nothing) and, with `paid`, holds its
    credential. A cloud project also holds GitHub unless `github=False`."""
    harness = harness_for(vendor, owner) if vendor else None
    fields.setdefault('model_access', Project.ModelAccess.API_KEY)
    project = mkproject(
        owner=owner,
        name=name or f'P-{vendor.key if vendor else "none"}-{mode}',
        github_repo=fields.pop('github_repo', 'acme/web'),
        execution_mode=mode,
        harness=harness,
        **fields,
    )
    if github:
        give_github(project, validated=True)
    if vendor and paid:
        give_key(project, vendor)
    return Project.objects.get(pk=project.pk)


def resolve_dns(test) -> None:
    """The cloud SSRF guard resolves the server's hostname; answer with a public address."""
    dns = patch(
        'credentials_core.urlguard.socket.getaddrinfo',
        return_value=[(2, 1, 6, '', ('93.184.216.34', 443))],
    )
    dns.start()
    test.addCleanup(dns.stop)


def environ(test, values) -> None:
    import os

    env = patch.dict(os.environ, values)
    env.start()
    test.addCleanup(env.stop)
