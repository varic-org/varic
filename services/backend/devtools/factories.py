"""Shared test fixtures for the devtools app.

These lived at the top of the 6,972-line tests.py, which meant every other test module
imported its fixtures FROM A TEST MODULE — and most never found them: 68 call sites were
still building Projects by hand when the workspaces migration made that a 404. That is
what this module exists to prevent.
"""

from datetime import timedelta

from cryptography.fernet import Fernet
from django.utils import timezone

from .models import (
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
    """A project in its owner's workspace. It has CHOSEN a model — Claude's middle tier, unless
    the test names one (`model=''` is a project that chose none): nothing runs on a vendor
    nobody selected (R577), so a fixture that meant Claude has to say so."""
    kwargs.setdefault('workspace', workspace_for(kwargs['owner']))
    # Its branch chosen and confirmed, as a set-up project's is: a test about setup's first
    # question (`setup_branch`) says `branch_confirmed_at=None`.
    kwargs.setdefault('branch_from', 'user')
    kwargs.setdefault('branch_confirmed_at', timezone.now())
    kwargs.setdefault('model', vendor_model('anthropic'))
    return Project.objects.create(**kwargs)


def workspace_at(migration, owner):
    """`workspace_for` for a test that rolled the schema back to `migration` (app, name)."""
    from django.db import connection
    from django.db.migrations.loader import MigrationLoader

    apps = MigrationLoader(connection).project_state([migration]).apps
    ws, _ = apps.get_model('devtools', 'Workspace').objects.get_or_create(
        slug=f'ws-{owner.id}',
        defaults={'name': f"{owner.username}'s workspace", 'created_by_id': owner.pk},
    )
    apps.get_model('devtools', 'WorkspaceMembership').objects.get_or_create(
        workspace_id=ws.pk, user_id=owner.pk,
        defaults={'role': 'owner', 'status': 'active'},
    )  # fmt: skip
    return ws


def mkproject_at(migration, **kwargs):
    """`mkproject` for a test that rolled the schema back: the row is written through the
    model as `migration` (app, name) left it, which names the columns the database holds."""
    from django.db import connection
    from django.db.migrations.loader import MigrationLoader

    owner = kwargs.pop('owner')
    apps = MigrationLoader(connection).project_state([migration]).apps
    if 'workspace_id' not in kwargs:
        kwargs['workspace_id'] = workspace_at(migration, owner).pk
    kwargs.setdefault('branch_from', 'user')
    kwargs.setdefault('branch_confirmed_at', timezone.now())
    return apps.get_model('devtools', 'Project').objects.create(owner_id=owner.pk, **kwargs)


def vendor_model(provider: str) -> str:
    """The model a project on `provider` names in a test: its middle tier."""
    from .model_catalog_gen import model_for_tier

    return model_for_tier('mid', provider) or ''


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
    """Return value for a passing repository push check (`code_hosts.github.repo_access`)."""
    from credentials_core import Verdict

    return Verdict(True, tuple(scopes or ('repo',)), '')


def _gh_fail(err='Token lacks push access to o/r.'):
    from credentials_core import Verdict

    return Verdict(False, (), err, denied=True)


def _anthropic_ok():
    """Return value for a passing Anthropic validator: (ok, err)."""
    return (True, '')


def _anthropic_fail(err='Anthropic rejected the API key (authentication failed).'):
    return (False, err)


# One Fernet key shared by the credential tests so encrypt/decrypt round-trips are
# stable across modules rather than re-keyed per class.
_PRIMARY_KEY = _fernet_key()


# ── credentials: the ONE record, built the way the product builds it ──────────
# A project's GitHub token and Anthropic key live on an `agentbuilder.Connection`.
# They used to be two columns on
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


def repos_listed(case):
    """For a test whose subject is not the repository pick: every repository counts as one
    the connection reaches, push checked as a run would (`project_repository.picked`)."""
    from unittest.mock import patch

    from .api.core_credentials_github import verdict_for

    case.enterContext(patch(
        'devtools.api.project_repository.picked',
        side_effect=lambda w, h, n, project=None: (n, verdict_for(w, h, n, project)),
    ))  # fmt: skip


def host_sees(listed, verdict):
    """A patch of `code_hosts.github.repo`: the repositories in `listed` (dicts or names) are
    visible, in their own casing, with `verdict`; any other is not."""
    from unittest.mock import patch

    names = {(r['full_name'] if isinstance(r, dict) else r).lower(): r for r in listed}

    def repo(_token, full_name, timeout=None):
        found = names.get(full_name.lower())
        if found is None:
            raise LookupError('That repository is not one Varic can reach on GitHub.')
        return (found['full_name'] if isinstance(found, dict) else found), verdict

    return patch('devtools.code_hosts.github.repo', side_effect=repo)


def scan_answers(project, *, ok=True, rules='', commit='', error=''):
    """A rulebook scan's answer, handled as when the worker holding its unit posts it."""
    from . import host_work_kinds
    from .models import HostWork, ProjectRulebook
    from .schemas import WorkResultIn

    now = timezone.now()
    work = HostWork.objects.create(
        project=project,
        workspace_id=project.workspace_id,
        kind=HostWork.Kind.RULEBOOK_SCAN,
        state=HostWork.State.RUNNING,
        claimed_at=now,
        lease_expires_at=now + timedelta(minutes=10),
    )
    ProjectRulebook.objects.filter(project=project).update(scan_state='scanning')
    payload = WorkResultIn(ok=ok, commit=commit, error=error, detail={'rules': rules})
    return host_work_kinds.handler(work.kind).on_result(work, payload)
