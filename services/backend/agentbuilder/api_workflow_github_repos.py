""" "Connect GitHub", slice 2: what did you grant, and which repo does this project use.

Its own module rather than more of `api_workflow_github_oauth.py`: that one is the browser
round trip (signed state, `auth=None`, redirects), this one is three ordinary session-authed
JSON routes — what you granted, which repo this project uses, and the delete. `router` IS
api_workflow.py's router — importing this module is what REGISTERS these routes, and
api_workflow.py's import order is the registration order.

**A GRANT REACHES THE WORKSPACE, NEVER A PROJECT (R617).** A workspace holds one GitHub
connection. `use-grant` writes a grant's token onto it, through `credresolve.write_secret`
and never near the resolver; `link-repo` only points a project at a repo that grant covers.
There is no rung where `credresolve` falls back to a user's `GitHubAccount` (R288): a
workspace has the GitHub someone connected for it, or none.

**WHOSE GRANT IS THIS? (D2, answered 2026-09-09.)** Every route here used to answer from
`GitHubAccount.objects.filter(user=...)` — one grant per person, so the question never came
up. It does now: a user may hold several, and *"each project should have its own connect"*.
So no route takes "the caller's account" any more; each is told which grant it means, and
`_surface_account` is the ONE place that turns a surface into one:

  - `project_id` — the grant THAT PROJECT is spending, matched by the secret its workspace's
    `Connection` row holds. A project with no row has no grant, however many the user owns,
    which is what makes a brand-new project read "Not connected" instead of inheriting a
    badge for a credential nobody gave it (R288, one record wider).
  - `connect_id` — the grant a browser round trip STARTED HERE produced. The create wizard's
    only handle, because it has no project until Create.
  - neither — `unset`. Never "whatever account this user has".
"""

import logging

from ninja.errors import HttpError

from credentials_core import GITHUB, GITHUB_PAT, row_for
from devtools.credresolve import write_secret
from devtools.models import GitHubAccount

from .api_workflow_ns import aw
from .api_workflow_schemas import (
    GitHubDisconnectIn,
    GitHubDisconnectOut,
    GitHubLinkIn,
    GitHubLinkOut,
    GitHubReposOut,
    GitHubUseGrantIn,
    GitHubUseGrantOut,
)
from .models import Connection

router = aw.router
logger = logging.getLogger('varic.agentbuilder')

#: The key inside a connection's `secret_config` that holds a GitHub token — read from the
#: registry rather than typed, exactly as `credresolve.write_secret` reads it, so the two
#: cannot drift into writing one key and looking for another.
_SECRET_KEY = row_for(GITHUB, GITHUB_PAT).secret_key


def _unlisted(account):
    """What a grant that can list NOTHING right now is called, under its own name.

    `pending` and `incomplete` are both "no installation", and they are different sentences:
    one is waiting on an org admin who has to press a button on github.com, the other is
    waiting on the user, who can finish it themselves from the install page. Reporting
    `connected` with an empty list instead would render as *"you granted no repositories"*,
    which is the one thing this endpoint exists not to say; reporting `unset` would deny a
    connection that exists.
    """
    if account.status == GitHubAccount.Status.PENDING:
        return account.status
    return 'incomplete'


def _record_installations(account, ids):
    """Keep the row in step with what GitHub just said about this grant's installations.

    `installation_id` IS NO LONGER THE LISTING KEY. `granted_repositories` spans every
    installation, which is the only way a SECOND organisation is ever visible, and
    connecting another org while one is already connected depends on it. What the
    field still is, and all it is, is the marker that this grant has an installation at all:
    absent is `incomplete`, present is `connected`, and a `pending` row moving is how an org
    admin's approval finally reaches this product.

    WHY A PROBE AND NOT A WEBHOOK. There is no `installation` webhook in this codebase, so
    nothing noticed either event: the status was served back verbatim and `Check again`
    re-read the same stored string — a control that provably could not succeed, under copy
    promising *"We'll pick it up automatically once they do."* Every read asks now, which
    makes that promise true and the button real. A CONNECTED row is asked too, which it did
    not used to be: it is the same question, and a new org appears in no other way.

    IT ALSO CLEARS. A user who uninstalls the App everywhere but keeps the authorization holds
    a working token with nothing to list — `incomplete`, exactly like someone who never
    installed it — and a stale id left behind would turn the NEXT transient probe failure into
    a 502 about a listing that no longer exists.

    NO VERDICT IS INVENTED, because a failed probe never reaches here: `_granted` swallows it
    above. A rate limit is not evidence that anything was approved or uninstalled.
    """
    first = ids[0] if ids else None
    status = GitHubAccount.Status.CONNECTED if first else account.status
    if account.installation_id == first and account.status == status:
        return
    account.installation_id = first
    account.status = status
    account.save(update_fields=['installation_id', 'status', 'updated_at'])


def _token_copies(account):
    """Every workspace `github` connection row holding a COPY of the grant's token: in the
    grant owner's workspaces, and in any workspace whose row they saved -- one they have since
    left included (leaving deletes the membership, not the row). Integrations live on the
    workspace only (agentbuilder 0023).

    What `POST /github/disconnect/` deletes, and what `GET /github/repos/` counts so the
    confirm dialog can name it. ONE function because a count derived differently from the
    deletion is a dialog that promises three and revokes one.

    THE COMPARISON IS THE SECRET ITSELF, deliberately, and not a provenance flag: a row
    "holds a copy of the grant" exactly when its secret IS the grant's token. A pasted PAT is
    then untouched by construction -- paste is a PEER of connect, never a casualty of
    disconnecting it -- and a user's OTHER grants are different tokens, so their rows simply
    do not match.
    """
    from django.db.models import Q

    from devtools.models import WorkspaceMembership

    token = account.token if account is not None else ''
    if not token:
        return []
    mine = WorkspaceMembership.objects.filter(user=account.user).values('workspace_id')
    rows = Connection.objects.filter(
        Q(workspace_id__in=mine) | Q(owner=account.user), integration=GITHUB, project__isnull=True
    )
    return [r for r in rows if (r.secret_config or {}).get(_SECRET_KEY) == token]


def _account_for_project(project, user):
    """The grant of `user`'s that THIS PROJECT is spending, or None -- matched by the secret
    its workspace's row holds (`connection_scope.first`: integrations have no project rung).

    THAT ROW IS THE ONLY EVIDENCE CONSULTED. Reading the user's grants and picking one would
    be the R288 rung rebuilt at the read side: a project reporting a credential nobody gave
    it. Only `user`'s own grants are matched: a teammate's grant on the same row is theirs to
    list or disconnect, not the caller's.

    A pasted PAT matches nothing, so it resolves to None: there is a credential here and there
    is no *grant*, and those are two different records the row states already keep apart.
    """
    from devtools.connection_scope import first

    row = first(project, GITHUB)
    secret = (row.secret_config or {}).get(_SECRET_KEY) if row else ''
    if not secret:
        return None
    return next((a for a in GitHubAccount.objects.filter(user=user) if a.token == secret), None)


def _account_by_connect(user, connect_id: str):
    """The grant a round trip THIS SURFACE started produced. Scoped to the caller, because
    `connect_id` travels through a browser and a guessed one must not name someone else's."""
    if not connect_id:
        return None
    return GitHubAccount.objects.filter(user=user, connect_id=connect_id).first()


def _surface_account(request, project_id, connect_id):
    """Which grant this surface means. The one place that decides, for all three routes.

    `connect_id` FIRST, and the order is the design: a surface holding one has just completed
    a consent screen, and that grant is what the user is looking at — including in the create
    wizard, where the project it will belong to does not exist yet, and in Integrations
    between the callback and the repo pick, where the project has no row yet either.
    """
    account = _account_by_connect(request.user, connect_id)
    if account is not None:
        return account
    if project_id is None:
        return None
    # Authorized, not merely filtered: 404 on someone else's id, the same rule `link-repo`
    # has always applied.
    return _account_for_project(aw._get_owned_project(request, project_id), request.user)


def _granted(account):
    """`(status, repos, account)` — one grant, as all three routes need to see it.

    One function because the listing and the link ask the SAME question: the link must
    check its `full_name` against the live grant, and a second way of asking would be a
    second way of being wrong about it.

    ONE READ, ACROSS EVERY INSTALLATION. `granted_repositories` asks which installations this
    grant reaches and walks them all, so a user with the App on their own account and on two
    organisations gets one flat list covering all three. That single call is also the probe
    the two stuck states need, which is why there is no longer a separate one: an org admin's
    approval and a finished install both show up as an id appearing in the same answer.

    A REVOKED ROW ASKS NOBODY. Retrying a grant GitHub has taken back cannot succeed, and the
    way back is a fresh authorization, which rewrites the row.
    """
    from .github_app import GitHubTokenRevoked, granted_repositories

    if account is None:
        return 'unset', [], None
    if account.status == GitHubAccount.Status.REVOKED:
        return account.status, [], account
    token = account.token
    if not token:
        # A `setup_action=request` that carried no code left us nothing to authenticate with,
        # and an unauthenticated call on every read would spend a third party's rate limit to
        # learn nothing.
        return _unlisted(account), [], account
    try:
        ids, repos = granted_repositories(token)
    except GitHubTokenRevoked:
        # The grant is gone on GitHub's side. Record it: a row that goes on claiming
        # `connected` sends every later reader — the picker, the Integrations badge, the
        # run gate — to a token GitHub has already refused.
        account.status = GitHubAccount.Status.REVOKED
        account.save(update_fields=['status', 'updated_at'])
        return account.status, [], account
    except Exception as exc:
        # Rate limit, 5xx, a network blip: transient, so the stored status is NOT touched.
        logger.warning('[github-repos] listing failed: %s', exc)
        if not account.installation_id:
            # This grant has never had an installation, so the failed call was a PROBE and
            # not a listing: there was nothing to show either way, and `pending` /
            # `incomplete` is still the honest answer. Raising here would turn one rate limit
            # into a red screen over a state that was already empty.
            return _unlisted(account), [], account
        # 502 and not an empty 200, for the same reason `generate_query` raises one — an
        # empty list here is indistinguishable from a grant with nothing in it.
        raise HttpError(502, f'Could not read your GitHub repositories: {str(exc)[:160]}')
    _record_installations(account, ids)
    if not ids:
        return _unlisted(account), [], account
    return account.status, repos, account


@router.get('/github/repos/', response=GitHubReposOut)
def github_repos(request, project_id: int = None, connect_id: str = ''):
    """What THIS SURFACE's grant gives it: the status, who it belongs to, and its repos.

    NOT "the caller's account" any more, and the difference is the bug being fixed: this
    answered from the user's single `GitHubAccount`, so a create wizard and a brand-new
    project both rendered *"Connected — @octocat"* over a project that had been given
    nothing. `_surface_account` names the grant instead — this project's, or the one a
    consent screen just produced — and a surface with neither is honestly `unset`.

    The login rides HERE rather than on a route of its own because it answers the same
    question in the same breath — *what does this account give this project?* — and a second
    call would let a surface render `@somebody` beside a list that came from a different
    read."""
    status, repos, account = _granted(_surface_account(request, project_id, connect_id))
    return {
        'status': status,
        'repos': repos,
        'account_login': account.account_login if account else '',
        # The blast radius of Disconnect, served rather than guessed: the browser can see THIS
        # project's connection and knows nothing about the user's other projects, so a
        # client-side count could only ever be 0 or 1 — and the dialog's whole job is to say
        # how many identities elsewhere are about to stop working.
        'linked_projects': len(_token_copies(account)),
    }


@router.post('/github/disconnect/', response=GitHubDisconnectOut)
def github_disconnect(request, data: GitHubDisconnectIn):
    """Destroy ONE GitHub grant: its account row AND every project's copy of its token.

    THE ROUTE THAT DID NOT EXIST. `Disconnect` in the Integrations kebab ran
    `PUT /credentials/ {clear:['github']}`, which deletes one project's `Connection` — while
    the `GitHubAccount` was written by the callback, read by `_granted`, and deleted by
    nobody. So after "Disconnect" on project A, project B went on pushing under the same
    identity, and the encrypted user token stayed on our server with no user-reachable delete
    at all. Both halves go here, in one call, because either half alone leaves the credential
    acting from the other — the R292 lesson, one record wider.

    GRANT-SCOPED, AND IT MUST BE TOLD WHICH ONE (D2, 2026-09-09). It used to take no target
    because a person had exactly one grant; now they may have several, and "delete the user's
    GitHub" would revoke a work identity because somebody disconnected a personal one. So the
    caller names the grant the way every other route does — by the project spending it, or by
    the `connect_id` of the trip that made it — and the blast radius stays exactly the copies
    of THAT token. Naming nothing removes nothing, rather than removing everything.

    STILL WIDER THAN ONE PROJECT, deliberately, because the record it destroys is. Two
    projects that each explicitly picked the same grant both lose it, and the confirm dialog
    is required to say so by name and by count (`disconnectConfirm`). There is no per-project
    removal any more: GitHub is the workspace's (R617), and the project credentials route refuses
    `clear:['github']`.

    IDEMPOTENT, and reporting what it removed rather than 404ing an empty account: the surface
    offers this over a grant it may not have been able to read, and a refusal there would tell
    someone who wants their token gone that it is not gone.

    NO REVOCATION CALL TO GITHUB. `DELETE /applications/{id}/grant` needs the App's client
    secret and would revoke authorization globally — a bigger act than the user asked for, and
    one that cannot be undone by pressing Connect again. What we own is the copy; that is what
    we destroy. The user's own github.com settings own the rest.
    """
    account = _surface_account(request, data.project_id, data.connect_id)
    copies = _token_copies(account)
    for row in copies:
        # One at a time, not a bulk `.filter(...).delete()`: `_token_copies` has already
        # narrowed to the rows that hold this grant, and a queryset rebuilt here would have to
        # re-derive that narrowing in SQL it cannot express (the secret is encrypted).
        row.delete()
    if account is not None:
        account.delete()
    return {'removed_projects': len(copies), 'account_removed': account is not None}


def retry_copies(workspace) -> None:
    """The workspace's GitHub changed: every live project whose box copy failed tries again
    (`box_move.retry_copy`), as a credential saved on the project once did."""
    from devtools import box_move
    from devtools.models import Project

    for project in Project.objects.filter(workspace=workspace, deleted_at__isnull=True):
        box_move.retry_copy(project)


@router.post('/github/use-grant/', response=GitHubUseGrantOut)
def github_use_grant(request, data: GitHubUseGrantIn):
    """Make the grant a consent screen just produced THE workspace's GitHub (R617): one
    connection per workspace, replaced in place, owned by the member who connected it.

    The workspace route the create wizard and Integrations call after a GitHub connect.
    Project routes never write a token; `link-repo` only picks a repo from this grant."""
    from devtools.api.projects import _active_workspace_or_403

    status, _, account = _granted(_account_by_connect(request.user, data.connect_id))
    if status != 'connected':
        raise HttpError(409, f'GitHub is not connected ({status}).')
    if data.project_id is not None:
        workspace = aw._get_project(request, data.project_id).workspace
    else:
        workspace = _active_workspace_or_403(request, data.workspace_id)
    row = write_secret(None, GITHUB, account.token, workspace=workspace, owner=request.user)
    retry_copies(workspace)
    return {'connection_id': row.id}


@router.post('/github/link-repo/', response=GitHubLinkOut)
def github_link_repo(request, data: GitHubLinkIn):
    """Point one project at one repository its workspace's GitHub grants. Sets
    `Project.github_repo` and nothing else: the token is the workspace's, connected in
    Integrations (R617), and this route never writes one.

    THE GRANT IS RE-READ HERE, not trusted from the request. `full_name` is a client string:
    accepting it unchecked would let any caller write an arbitrary repo name, and the
    picker's promise — that a chosen repo is one you actually granted — would hold only for
    clients that behave. The grant is the caller's own on the workspace's row
    (`_account_for_project`); a workspace on a pasted token or a teammate's grant sets its
    repo through the project's own field instead.
    """
    from devtools.connection_scope import first

    project = aw._get_owned_project(request, data.project_id)
    status, repos, account = _granted(_account_for_project(project, request.user))
    if status != 'connected':
        raise HttpError(
            409,
            f'GitHub is not connected for this workspace ({status}). Connect it in Integrations.',
        )
    match = next(
        (r['full_name'] for r in repos if r['full_name'].lower() == data.full_name.strip().lower()),
        None,
    )
    if match is None:
        # 404, not 403, and the same reason `get_owned_project_or_404` gives: a
        # distinguishable refusal tells a prober that a repository exists and that they
        # merely lack it.
        raise HttpError(404, 'That repository is not one this GitHub connection grants.')

    project.github_repo = match
    project.save(update_fields=['github_repo'])
    # The same tail `PUT /credentials/` runs: a fine-grained token is checked on the repo, so a
    # new repo is a new verdict, and a rulebook scan waiting on valid credentials un-sticks.
    from devtools import api  # lazy: heavy module, avoid an import cycle

    api._revalidate_credential(project)
    api._maybe_enqueue_rulebook_scan(project)
    return {'repo': match, 'connection_id': first(project, GITHUB).id}
