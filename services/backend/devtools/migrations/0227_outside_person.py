"""People who asked agents from outside the app get a row of their own, and each usage row points
at its person. Existing rows that named a channel person (`invoker_ref`) make one person per
(workspace, via, ref) with the name and email they carried, linked to the member the row was
counted under, else to the one active member with that verified email when the channel vouches
for who sent it."""

import unicodedata

import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models

BATCH = 500
#: The channels that sign who sent a message (`outside_people`), copied: a migration never
#: imports app code.
VOUCHED = ('slack', 'teams', 'github')


def _key(email):
    """`outside_people.email_key`, copied."""
    return unicodedata.normalize('NFKC', str(email or '')).casefold().strip()


def _member(apps, workspace_id, email):
    if not (key := _key(email)):
        return None
    User = apps.get_model(*settings.AUTH_USER_MODEL.split('.'))
    members = User.objects.filter(
        workspace_memberships__workspace_id=workspace_id,
        workspace_memberships__status='active',
    ).exclude(email_verification__isnull=False, email_verification__verified_at__isnull=True)
    found = [u.pk for u in members.exclude(email='') if _key(u.email) == key][:2]
    return found[0] if len(found) == 1 else None


def backfill(apps, schema_editor):
    AgentUsage = apps.get_model('devtools', 'AgentUsage')
    OutsidePerson = apps.get_model('devtools', 'OutsidePerson')
    rows = (
        AgentUsage.objects.filter(person__isnull=True)
        .exclude(invoker_ref='')
        .select_related('agent')
        .order_by('pk')
    )
    known = {}
    last = 0
    while batch := list(rows.filter(pk__gt=last)[:BATCH]):
        last = batch[-1].pk
        for u in batch:
            via = u.via or 'slack'
            key = (u.agent.workspace_id, via, u.invoker_ref)
            if key not in known:
                vouched = via in VOUCHED
                user_id = u.invoked_by_id or (
                    _member(apps, key[0], u.invoker_email) if vouched else None
                )
                p, _ = OutsidePerson.objects.get_or_create(
                    workspace_id=key[0],
                    via=via,
                    ref=u.invoker_ref,
                    defaults={
                        'name': u.invoker_name,
                        'email': _key(u.invoker_email),
                        'vouched': vouched,
                        'user_id': user_id,
                        'linked_how': 'auto' if user_id else '',
                        'last_seen': u.ended_at,
                    },
                )
                known[key] = p
            u.person = p = known[key]
            email = _key(u.invoker_email)
            if u.ended_at >= p.last_seen:  # the latest row's name and email
                p.last_seen = u.ended_at
                p.name, p.email = u.invoker_name or p.name, email or p.email
                p.save(update_fields=['last_seen', 'name', 'email'])
            elif email and not p.email:
                p.email = email
                p.save(update_fields=['email'])
        AgentUsage.objects.bulk_update(batch, ['person'])


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0226_agent_posts_to'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='OutsidePerson',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name='ID'
                    ),
                ),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('via', models.CharField(max_length=20)),
                ('ref', models.CharField(max_length=64)),
                ('name', models.CharField(blank=True, default='', max_length=200)),
                ('email', models.CharField(blank=True, default='', max_length=254)),
                ('vouched', models.BooleanField(default=False)),
                (
                    'linked_how',
                    models.CharField(
                        blank=True,
                        choices=[
                            ('', 'Not linked'),
                            ('auto', 'Matched by email'),
                            ('admin', 'By an admin'),
                        ],
                        default='',
                        max_length=5,
                    ),
                ),
                ('first_seen', models.DateTimeField(auto_now_add=True)),
                ('last_seen', models.DateTimeField()),
                (
                    'user',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='+',
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    'workspace',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='outside_people',
                        to='devtools.workspace',
                    ),
                ),
            ],
            options={'ordering': ['-last_seen']},
        ),
        migrations.AddField(
            model_name='agentusage',
            name='person',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='usage_rows',
                to='devtools.outsideperson',
            ),
        ),
        migrations.AddIndex(
            model_name='outsideperson',
            index=models.Index(
                models.F('workspace'),
                django.db.models.functions.text.Lower('email'),
                name='outsideperson_ws_email_idx',
            ),
        ),
        migrations.AddConstraint(
            model_name='outsideperson',
            constraint=models.UniqueConstraint(
                fields=('workspace', 'via', 'ref'), name='outsideperson_workspace_via_ref'
            ),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
