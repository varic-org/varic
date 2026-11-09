"""Team → Workspace: the tenancy model.

Ordering is not cosmetic. The CheckConstraint references `visibility` and `team`,
so it must be dropped before either column can go; `Project.team` is RESTRICT, so
no Team row can be deleted while a project still points at one. And the backfill
must run BEFORE `Project.workspace` becomes the access key — a mandatory-workspace
rule deployed against rows that have no workspace locks every account out of every
project, which is an outage, not a degradation.

So: create the new tables → backfill a workspace for every existing user and point
their projects at it → only then drop the old columns and tables.

Deliberately NOT reversible past the backfill. `visibility` has no successor (a
project is IN a workspace, not shared INTO one), so a reverse would have to invent
which projects were once shared. Rolling back means restoring a dump.
"""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def slugify_name(name, taken):
    """A url-safe, globally-unique slug. Uniqueness is what makes typed search
    possible at all — team names were unique per OWNER, so two people could each
    own an 'Acme' and a search could not tell them apart."""
    base = ''.join(c if c.isalnum() else '-' for c in (name or 'workspace').lower())
    base = '-'.join(filter(None, base.split('-')))[:32] or 'workspace'
    slug, n = base, 2
    while slug in taken:
        slug = f'{base}-{n}'[:40]
        n += 1
    taken.add(slug)
    return slug


def backfill(apps, schema_editor):
    """Every existing account gets a workspace, and every project lands in one.

    Existing Teams become Workspaces (members carried over, so nobody loses access
    they already had). Everyone else gets a personal workspace. Users with neither
    a team nor a project still get one — the gate is mandatory, and an account that
    signs in on deploy day to a "you have no workspace" wall is a support ticket we
    can avoid for free here.
    """
    Workspace = apps.get_model('devtools', 'Workspace')
    Membership = apps.get_model('devtools', 'WorkspaceMembership')
    Team = apps.get_model('devtools', 'Team')
    Project = apps.get_model('devtools', 'Project')
    User = apps.get_model('auth', 'User')

    taken = set()
    ws_for_team = {}

    # 1. Teams carry over verbatim, memberships and all.
    for team in Team.objects.all().iterator():
        ws = Workspace.objects.create(
            name=team.name, slug=slugify_name(team.name, taken),
            created_by_id=team.owner_id, discoverable=False, join_policy='invite_only',
        )
        ws_for_team[team.id] = ws
        Membership.objects.create(
            workspace=ws, user_id=team.owner_id, role='owner', status='active',
        )
        for m in team.memberships.all():
            if m.user_id == team.owner_id:
                continue
            Membership.objects.create(
                workspace=ws, user_id=m.user_id, role=m.role,
                # An INVITED row stays inactive — consent is not something a
                # migration gets to grant on the user's behalf.
                status='active' if m.status == 'active' else 'invited',
            )

    # 2. A personal workspace per user, created lazily so users who already own a
    #    team do not end up with a redundant empty one.
    personal = {}

    def personal_ws(user):
        if user.id in personal:
            return personal[user.id]
        label = (user.username or user.email or f'user-{user.id}').split('@')[0]
        ws = Workspace.objects.create(
            name=f"{label}'s workspace", slug=slugify_name(label, taken),
            created_by_id=user.id, discoverable=False, join_policy='invite_only',
        )
        Membership.objects.create(workspace=ws, user_id=user.id, role='owner', status='active')
        personal[user.id] = ws
        return ws

    # 3. Every project gets a home: its shared team's workspace if it had one,
    #    otherwise its owner's personal workspace.
    for project in Project.objects.select_related('owner').iterator():
        if project.team_id and project.team_id in ws_for_team:
            project.workspace = ws_for_team[project.team_id]
        else:
            project.workspace = personal_ws(project.owner)
        project.save(update_fields=['workspace'])

    # 4. Anyone still workspace-less (no team, no projects) gets one anyway.
    seen = set(Membership.objects.values_list('user_id', flat=True))
    for user in User.objects.exclude(id__in=seen).iterator():
        personal_ws(user)


def unbackfill(apps, schema_editor):
    raise RuntimeError(
        'Migration 0079 cannot be reversed: Project.visibility has no successor '
        '(a project now belongs to a workspace rather than being shared into one), '
        'so a reverse would have to invent which projects were once shared. '
        'Restore from a dump instead.'
    )


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('devtools', '0078_teams_and_project_visibility'),
    ]

    operations = [
        # ── 1. the constraint blocks every column drop below ──────────────────
        migrations.RemoveConstraint(
            model_name='project', name='project_visibility_team_consistent',
        ),

        # ── 2. the new tables ─────────────────────────────────────────────────
        migrations.CreateModel(
            name='Workspace',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('name', models.CharField(max_length=120)),
                ('slug', models.SlugField(max_length=40, unique=True)),
                ('discoverable', models.BooleanField(default=False)),
                ('join_policy', models.CharField(
                    choices=[('invite_only', 'Invite only'), ('request', 'Request to join')],
                    default='invite_only', max_length=12)),
                ('created_by', models.ForeignKey(
                    null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='created_workspaces', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['name', 'id']},
        ),
        migrations.CreateModel(
            name='WorkspaceMembership',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('role', models.CharField(
                    choices=[('owner', 'Owner'), ('admin', 'Admin'), ('member', 'Member')],
                    default='member', max_length=10)),
                ('status', models.CharField(
                    choices=[('invited', 'Invited'), ('requested', 'Requested'), ('active', 'Active')],
                    default='invited', max_length=10)),
                ('invited_by', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='workspace_invites_sent', to=settings.AUTH_USER_MODEL)),
                ('user', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='workspace_memberships', to=settings.AUTH_USER_MODEL)),
                ('workspace', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='memberships',
                    to='devtools.workspace')),
            ],
            options={'ordering': ['workspace_id', 'created_at']},
        ),
        migrations.AddConstraint(
            model_name='workspacemembership',
            constraint=models.UniqueConstraint(
                fields=('workspace', 'user'), name='unique_workspace_membership'),
        ),
        migrations.AddField(
            model_name='workspace',
            name='members',
            field=models.ManyToManyField(
                related_name='workspaces', through='devtools.WorkspaceMembership',
                through_fields=('workspace', 'user'), to=settings.AUTH_USER_MODEL),
        ),
        migrations.CreateModel(
            name='WorkspaceDomain',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('domain', models.CharField(db_index=True, max_length=255)),
                ('verified', models.BooleanField(default=False)),
                ('verification_token', models.CharField(blank=True, max_length=64)),
                ('verification_method', models.CharField(
                    choices=[('dns_txt', 'DNS TXT record')], default='dns_txt', max_length=12)),
                ('verified_at', models.DateTimeField(blank=True, null=True)),
                ('workspace', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='domains',
                    to='devtools.workspace')),
            ],
            options={'ordering': ['domain']},
        ),
        migrations.AddConstraint(
            model_name='workspacedomain',
            constraint=models.UniqueConstraint(
                fields=('workspace', 'domain'), name='unique_workspace_domain'),
        ),
        migrations.CreateModel(
            name='WorkspaceInvite',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('token', models.CharField(max_length=64, unique=True)),
                ('role', models.CharField(
                    choices=[('owner', 'Owner'), ('admin', 'Admin'), ('member', 'Member')],
                    default='member', max_length=10)),
                ('expires_at', models.DateTimeField()),
                ('max_uses', models.PositiveIntegerField(default=25)),
                ('uses', models.PositiveIntegerField(default=0)),
                ('revoked', models.BooleanField(default=False)),
                ('created_by', models.ForeignKey(
                    null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='workspace_invites_created', to=settings.AUTH_USER_MODEL)),
                ('workspace', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='invites',
                    to='devtools.workspace')),
            ],
            options={'ordering': ['-created_at']},
        ),
        migrations.CreateModel(
            name='EmailVerification',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('email', models.EmailField(max_length=254)),
                ('code', models.CharField(max_length=12)),
                ('token', models.CharField(max_length=64, unique=True)),
                ('verified_at', models.DateTimeField(blank=True, null=True)),
                ('sent_at', models.DateTimeField(blank=True, null=True)),
                ('attempts', models.PositiveIntegerField(default=0)),
                ('user', models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='email_verification', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['-created_at']},
        ),

        # ── 3. the new home for projects, nullable so the backfill can fill it ──
        migrations.AddField(
            model_name='project',
            name='workspace',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.RESTRICT,
                related_name='projects', to='devtools.workspace'),
        ),

        # ── 4. carry the data across BEFORE anything is dropped ────────────────
        migrations.RunPython(backfill, unbackfill),

        # ── 5. only now is the old model unreferenced ──────────────────────────
        # STATE ONLY, so Postgres runs exactly the SQL it always ran: its DROP COLUMN takes
        # these two constraints with it. SQLite rebuilds the table from model state instead,
        # and a constraint still naming a column that is gone fails that rebuild.
        migrations.SeparateDatabaseAndState(state_operations=[
            migrations.RemoveConstraint(model_name='teammembership', name='unique_team_membership'),
            migrations.RemoveConstraint(model_name='team', name='unique_team_name_per_owner'),
        ]),
        migrations.RemoveField(model_name='project', name='visibility'),
        migrations.RemoveField(model_name='project', name='team'),
        migrations.RemoveField(model_name='team', name='members'),
        migrations.RemoveField(model_name='teammembership', name='team'),
        migrations.RemoveField(model_name='teammembership', name='user'),
        migrations.RemoveField(model_name='team', name='owner'),
        migrations.DeleteModel(name='TeamMembership'),
        migrations.DeleteModel(name='Team'),
    ]
