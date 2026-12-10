"""Shared test fixtures for the devtools app.

These lived at the top of the 6,972-line tests.py, which meant every other test module
imported its fixtures FROM A TEST MODULE — and most never found them: 68 call sites were
still building Projects by hand when the workspaces migration made that a 404. That is
what this module exists to prevent.
"""

from cryptography.fernet import Fernet
from django.utils import timezone

from .models import (
    DevToolsHarness,
    Project,
    WorkerHost,
    Workspace,
    WorkspaceMembership,
)


# Tests build Project rows directly, bypassing the API — which is the only place
# that knows a project lands in the caller's ACTIVE workspace. Give each owner the
# same personal workspace shape migration 0079 backfills, so access_q resolves and
# the isolation these tests assert (B cannot reach A's project) is unchanged: B is
# simply not a member of A's workspace.
def workspace_for(user):
    ws, _ = Workspace.objects.get_or_create(
        slug=f'ws-{user.id}',
        defaults={'name': f"{user.username}'s workspace", 'created_by': user},
    )
    WorkspaceMembership.objects.get_or_create(
        workspace=ws,
        user=user,
        defaults={
            'role': WorkspaceMembership.Role.OWNER,
            'status': WorkspaceMembership.Status.ACTIVE,
        },
    )
    return ws


def mkproject(**kwargs):
    """A project in its owner's workspace. It has CHOSEN an AI — the Claude built-in, unless
    the test names one (`harness=None` is a project that chose none): nothing runs on a
    vendor nobody selected (R577), so a fixture that meant Claude has to say so."""
    kwargs.setdefault('workspace', workspace_for(kwargs['owner']))
    # Its branch chosen and confirmed, as a set-up project's is: a test about setup's first
    # question (`setup_branch`) says `branch_confirmed_at=None`.
    kwargs.setdefault('branch_from', 'user')
    kwargs.setdefault('branch_confirmed_at', timezone.now())
    if 'harness' not in kwargs and 'harness_id' not in kwargs:
        kwargs['harness'] = builtin_harness('claude')
    return Project.objects.create(**kwargs)


def builtin_harness(harness_id):
    """A built-in harness row, seeded first where a TransactionTestCase flushed the ones the
    migrations wrote."""
    if not DevToolsHarness.objects.filter(pk=harness_id).exists():
        import io

        from django.core.management import call_command

        call_command('seed_harnesses', stdout=io.StringIO())
    return DevToolsHarness.objects.get(pk=harness_id)


def mint_host(workspace, **kwargs):
    """An ENROLLED box and its bearer token -- `(host, plaintext)`. The token exists in clear
    only here, the way enroll hands it out once; the row holds its hash."""
    from .boxes import rotate

    kwargs.setdefault('work_kinds', ['setup'])
    host = WorkerHost.objects.create(workspace=workspace, **kwargs)
    return host, rotate(host)


def attach_box(project, **kwargs):
    """A box in the project's workspace, assigned to it -- the only shape a claim reaches.
    A box is tenant-scoped, so a fixture that skips either link is testing nothing real.
    Its bearer token rides the instance as `host.bearer` (the row stores only a hash)."""
    kwargs.setdefault('name', f'box-{project.id}')
    host, bearer = mint_host(project.workspace, **kwargs)
    host.bearer = bearer
    Project.objects.filter(pk=project.pk).update(box=host)
    project.box = host
    return host


def _fernet_key() -> str:
    return Fernet.generate_key().decode()


def _gh_ok(scopes=None):
    """Return value for a passing GitHub validator: (ok, scopes, err)."""
    return (True, scopes or ['repo'], '')


def _gh_fail(err='GitHub rejected the token (HTTP 401).'):
    return (False, [], err)


def _anthropic_ok():
    """Return value for a passing Anthropic validator: (ok, err)."""
    return (True, '')


def _anthropic_fail(err='Anthropic rejected the API key (authentication failed).'):
    return (False, err)


# One Fernet key shared by the credential tests so encrypt/decrypt round-trips are
# stable across modules rather than re-keyed per class.
_PRIMARY_KEY = _fernet_key()


# ── credentials: the ONE record, built the way the product builds it ──────────
# A project's GitHub token and Anthropic key live on an `agentbuilder.Connection`
# (`docs/private/GITHUB_IDENTITY_PLAN.md` Phase 2). They used to be two columns on
# `ProjectCredential`, so ~30 suites said `cred.github_token = 'ghp_x'` and every one of
# them would otherwise have grown its own three-line Connection builder — which is how a
# fixture and the product drift into disagreeing about where a secret lives.
#
# STAMPS ARE OPTIONAL AND ABSENCE MEANS VALID. `core_credentials._validation_state` reads an
# UNSTAMPED connection as valid, because a row can be created by a screen that does not
# validate and refusing every claim for it would be worse than trusting it. So a test that
# just needs "this project has a working GitHub token" passes no stamps; one that needs a
# recorded FAILURE passes `validated=False`, which writes an explicit null.


def give_credential(
    project,
    integration,
    secret,
    *,
    name=None,
    validated=None,
    scopes=None,
    error='',
    owner=None,
    **public,
):
    """Give `project` a working `integration` credential, and return the row. GitHub lands on
    the project's workspace: that is the only rung a GitHub read asks."""
    from agentbuilder.models import Connection
    from credentials_core import (
        ANTHROPIC_API_KEY,
        GITHUB,
        GITHUB_PAT,
        TOKEN_SCOPES,
        VALIDATED_AT,
        VALIDATION_ERROR,
        row_for,
    )

    kind = GITHUB_PAT if integration == GITHUB else ANTHROPIC_API_KEY
    config = dict(public)
    if validated is not None:
        from django.utils import timezone

        config[VALIDATED_AT] = timezone.now().isoformat() if validated else None
        config[VALIDATION_ERROR] = '' if validated else error
        if integration == GITHUB:
            config[TOKEN_SCOPES] = list(scopes if scopes is not None else ['repo'])
    if integration == GITHUB:
        # A workspace holds ONE GitHub (R617): giving it another replaces it.
        Connection.objects.filter(
            project__isnull=True, workspace=project.workspace, integration=GITHUB
        ).delete()
    row = Connection(
        owner=owner or project.owner,
        integration=integration,
        name=name or ('GitHub' if integration == GITHUB else 'Anthropic'),
        public_config=config,
        **connection_rung(project, integration),
    )
    row.secret_config = {row_for(integration, kind).secret_key: secret}
    row.save()
    return row


def connection_rung(project, integration):
    """Fields placing a `Connection` on the rung `project` reads for `integration`: GitHub on
    its workspace (an integration is the workspace's alone), an AI account on the project."""
    from .credresolve.write import rung_for

    return {'project': rung_for(project, integration, None)[0], 'workspace': project.workspace}


def project_connections(project):
    """Every `Connection` a project's reads may take: its own and its workspace's."""
    from django.db.models import Q

    from agentbuilder.models import Connection

    return Connection.objects.filter(
        Q(project=project) | Q(project__isnull=True, workspace=project.workspace)
    )


def give_github(project, token='ghp_fixture', **kwargs):
    from credentials_core import GITHUB

    return give_credential(project, GITHUB, token, **kwargs)


def give_anthropic(project, key='sk-ant-fixture', **kwargs):
    from credentials_core import ANTHROPIC

    return give_credential(project, ANTHROPIC, key, **kwargs)


def public_dns():
    """A patch under which every hostname resolves to a public address for the dial guard
    (`credentials_core.urlguard`), so a hosted-lane test reaches its faked MCP source."""
    import socket
    from types import SimpleNamespace
    from unittest import mock

    answer = [(socket.AF_INET, socket.SOCK_STREAM, 0, '', ('93.184.216.34', 0))]
    return mock.patch(
        'credentials_core.urlguard.socket', SimpleNamespace(getaddrinfo=lambda *a, **k: answer)
    )
