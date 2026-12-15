import secrets

from django.db import models

from core.models import TimestampedModel


def generate_worker_host_token():
    # Migration 0125 names this as the old column default; it mints nothing any more.
    return secrets.token_hex(32)


class WorkerHost(TimestampedModel):
    """One box. A laptop that happens to be remote, serving many repos.

    This is the object the schema did not have. `RunnerToken` carries
    `UniqueConstraint(fields=['project'])` and `RunnerTokenAuth` resolves token →
    token.project, so the per-project token IS the box's identity today and a box
    cannot be authorised for two repos. WorkerHost makes the box the identity and
    leaves the per-project token as a derived, internal work credential — nothing
    about RunnerToken or /runner/* changes.

    Ownership contract: the CONTROL PLANE writes
    name/token/enabled/work_kinds/max_concurrent; the BOX writes only the observed
    columns below, and only through POST /host/observed/. Neither side writes the
    other's, and `devtools.tests.test_worker_host` is what says so.
    """

    # The tenant. A box serves ONE workspace; NULL (a box whose history spans several, or
    # none) claims nothing until an operator places it.
    workspace = models.ForeignKey(
        'Workspace', null=True, blank=True, on_delete=models.CASCADE, related_name='boxes'
    )
    name = models.CharField(max_length=100)
    # RETIRED plaintext, blanked by migration 0128 and read by nothing; dropped in a follow-up.
    token = models.CharField(max_length=64, blank=True, default='')
    # The box's credential is stored only as sha256 (`devtools/boxes.py`). `crypto.py` is for
    # secrets the control plane must read back; this one it only ever compares. NULL = the box
    # has never enrolled, so no token opens it.
    token_hash = models.CharField(max_length=64, unique=True, null=True, blank=True)
    # The first characters of the plaintext, so an admin can match a row to a server's
    # /etc/varic-host/host.env without the control plane ever showing the secret again.
    token_prefix = models.CharField(max_length=12, blank=True, default='')
    # The hash a re-enroll replaced. Accepted ONLY on progress/result for a unit claimed before
    # `rotated_at`, so a rotation lets the running job finish and opens nothing else.
    previous_token_hash = models.CharField(max_length=64, null=True, blank=True, db_index=True)
    rotated_at = models.DateTimeField(null=True, blank=True)
    # Box-written once, at enroll ("Ubuntu 22.04"). The picker shows it; nothing decides on it.
    os = models.CharField(max_length=60, blank=True, default='')
    enabled = models.BooleanField(default=True)
    # WHICH KINDS OF WORK THIS BOX ACCEPTS. A list, never a column per kind — 'builds'
    # and 'agents' must not each cost a migration.
    work_kinds = models.JSONField(default=list)
    # Ships as 1 and is NOT spelled 1 anywhere else: the claim path counts in-flight
    # work against THIS column, so N>1 stays a config change rather than a rewrite.
    max_concurrent = models.PositiveIntegerField(default=1)
    # Stamped by WorkerHostAuth on every authenticated call, coarsened to 5 minutes
    # (the RunnerTokenAuth pattern). NULL = this box has never checked in, which the
    # console must SAY rather than render as a blank row.
    last_seen_at = models.DateTimeField(null=True, blank=True)
    # "This computer" on the desktop profile (`devtools/local_box.py`): the row that lets a
    # local project's folder be read in-process. Not a server anyone installs -- never a
    # workspace's default box, never enrolled, never a move target. A column, not the name:
    # a real box is named after its hostname, and a rename must not change what a row is.
    this_computer = models.BooleanField(default=False, db_default=False)

    # OBSERVED — box-written, only through POST /host/observed/.
    observed_at = models.DateTimeField(null=True, blank=True)
    agent_version = models.CharField(max_length=40, blank=True, default='')
    # The runner the agent starts for ticket and scan units, as the agent reports it.
    runner_version = models.CharField(max_length=40, blank=True, default='')
    container_runtime = models.CharField(max_length=20, blank=True, default='')
    runtime_version = models.CharField(max_length=40, blank=True, default='')
    # The PROBE result — measured on the box, never configured here. It answers
    # "are this kernel's cgroup limits actually enforced", which is the only honest
    # form of the isolation claim.
    isolation = models.JSONField(default=dict)
    isolation_at = models.DateTimeField(null=True, blank=True)
    disk_free_gb = models.IntegerField(default=0)
    workspace_root = models.CharField(max_length=255, blank=True, default='')
    last_error = models.TextField(blank=True, default='')
    # R797, what IT is told the box connects out from. `observed_ip`: the address nginx saw the
    # box connect from (X-Real-IP), kept only when public. `configured_public_ip`: the box's own
    # VARIC_PUBLIC_IP, the fallback when that address is private.
    observed_ip = models.GenericIPAddressField(null=True, blank=True)
    configured_public_ip = models.GenericIPAddressField(null=True, blank=True)
    # R824: the box's VARIC_PRIVATE_ALLOW fingerprint (`private_reach.Policy.digest`), '' for
    # none; NULL until an agent that reports it checks in, which About reads as "unknown".
    allow_digest = models.CharField(max_length=16, null=True, blank=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(
                fields=['workspace', 'name'], name='one_box_name_per_workspace'
            ),
        ]

    def __str__(self):
        return self.name

    def authorised_projects(self):
        """Every project this box may serve: the ones assigned to it (`Project.box`), minus
        explicit opt-outs. Never "every project in the deployment" -- varic.ai is
        multi-tenant, and a box is one workspace's machine.
        """
        from ..projects import Project

        excluded = WorkerHostProject.objects.filter(host=self, allowed=False).values('project_id')
        return Project.objects.filter(box=self, deleted_at__isnull=True).exclude(id__in=excluded)


class WorkerHostProject(TimestampedModel):
    """The authorisation edge — a table and not an M2M, because per-edge work kinds
    and per-edge diagnostics are wanted and a bare M2M has nowhere to put them.

    `allowed=False` is the opt-out D1 describes. `allowed=True` is a record of a box
    having served that project and grants nothing extra: see `authorised_projects`.
    """

    host = models.ForeignKey(WorkerHost, on_delete=models.CASCADE, related_name='assignments')
    project = models.ForeignKey('Project', on_delete=models.CASCADE, related_name='worker_hosts')
    allowed = models.BooleanField(default=True)
    # [] ⇒ inherit the host's work_kinds.
    work_kinds = models.JSONField(default=list)
    # Desktop profile only: the folder on THIS computer the project was created from, which
    # the in-process box reads (`devtools/local_box.py`). '' on hosted, always.
    # `db_default`: rows inserted by the previous release while a deploy is mid-migration.
    repo_path = models.CharField(max_length=1024, blank=True, default='', db_default='')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['host', 'project'], name='one_edge_per_host_project'),
        ]

    def __str__(self):
        return f'{self.host.name} → {self.project_id}'


def backfill_box_workspaces(WorkerHostModel, EdgeModel, ProjectModel, HostWorkModel):
    """Migration 0127's data step: place a box in a workspace only when its history is
    unambiguous, and point each project at the one box that served it.

    A box whose edges span two workspaces stays NULL and claims nothing -- guessing a tenant
    is exactly the leak this migration closes. Takes model classes (0125's precedent).
    """
    for host in WorkerHostModel.objects.filter(workspace__isnull=True):
        project_ids = EdgeModel.objects.filter(host=host).values('project_id')
        spaces = set(
            ProjectModel.objects.filter(id__in=project_ids).values_list('workspace_id', flat=True)
        )
        if len(spaces) != 1 or None in spaces:
            continue
        host.workspace_id = spaces.pop()
        host.save(update_fields=['workspace'])

    served = {}
    for edge in EdgeModel.objects.filter(allowed=True, host__workspace__isnull=False):
        served.setdefault(edge.project_id, set()).add(edge.host_id)
    for project_id, hosts in served.items():
        if len(hosts) == 1:
            ProjectModel.objects.filter(id=project_id, box__isnull=True).update(box_id=hosts.pop())

    for work in HostWorkModel.objects.filter(workspace__isnull=True).select_related('project'):
        if work.project.workspace_id is not None:
            HostWorkModel.objects.filter(pk=work.pk).update(workspace_id=work.project.workspace_id)
