"""Report — and with --apply, resolve — accounts that share one email address.

The email address is the identity now (`devtools.auth_backends.EmailBackend`), so two
accounts on one address is not a tidiness problem: it is an address that CANNOT be
signed in to at all, because the backend refuses to guess which of the two the person
meant. Migration `0089_email_is_identity` therefore refuses to run until this command
has cleared them.

Report by default. `--apply` deletes only the accounts it can prove are disposable:

  * never signed in (`last_login IS NULL`), AND
  * holds nothing that a delete would destroy.

Anything else is REFUSED OUT LOUD and left alone — the command never skips quietly,
because a duplicate it silently passed over is a migration that fails later with no
explanation attached to it.

"Holds nothing" is read off the schema rather than a hand-written list, so a model
added next month is counted without anyone remembering to come back here: every
reverse relation with `on_delete=CASCADE` is a row that dies with the account.
Relations that survive a delete by design (`SET_NULL`) are not holdings — `Workspace
.created_by` is the case that matters, and its own model docstring says it is
"provenance, not power".

Two deliberate exceptions to that scan:

  * `EmailVerification` — a per-account proof of an address, meaningless once the
    account is gone. Blocking on it would mean nothing is ever disposable, since
    signup mints one for everybody.
  * the solo empty workspace — signup gives every new account its own workspace.
    A membership in a workspace with no other members and no projects is an artifact
    of having signed up, not an asset. The workspace ROW is left behind (its
    `created_by` goes NULL): deleting a workspace is a bigger decision than deleting
    an unused account and does not belong in the same command.
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import models, transaction
from django.db.models.functions import Lower

# Reverse relations that are bookkeeping about the account rather than things it owns.
BOOKKEEPING = {'devtools.EmailVerification'}


def _cascading_relations(User):
    for rel in User._meta.related_objects:
        if rel.many_to_many:
            # The through model is scanned on its own; counting both double-reports.
            continue
        on_delete = getattr(rel, 'on_delete', None) or rel.field.remote_field.on_delete
        if on_delete is models.CASCADE:
            yield rel


def _is_solo_empty_workspace_membership(membership) -> bool:
    ws = membership.workspace
    return ws.memberships.count() == 1 and not ws.projects.exists()


def holdings(user) -> dict:
    """{model label: count} of rows that deleting this account would destroy.

    Empty dict means the account is disposable as far as the database is concerned.
    """
    User = get_user_model()
    found = {}
    for rel in _cascading_relations(User):
        label = rel.related_model._meta.label
        if label in BOOKKEEPING:
            continue
        try:
            related = getattr(user, rel.get_accessor_name())
        except rel.related_model.DoesNotExist:
            continue
        rows = list(related.all()) if hasattr(related, 'all') else [related]
        if label == 'devtools.WorkspaceMembership':
            rows = [m for m in rows if not _is_solo_empty_workspace_membership(m)]
        if rows:
            found[label] = len(rows)
    return found


def pick_keeper(accounts):
    """The one that has signed in; the oldest if none of them ever has.

    Most recent sign-in wins when several have — that is the account whose password
    the person actually knows.
    """
    signed_in = [u for u in accounts if u.last_login]
    if signed_in:
        return max(signed_in, key=lambda u: u.last_login)
    return min(accounts, key=lambda u: (u.date_joined, u.pk))


def duplicate_groups(User):
    """[(address, [users])] for every non-blank email held by more than one account."""
    dupes = (
        User.objects.exclude(email='')
        .annotate(addr=Lower('email'))
        .values('addr')
        .annotate(n=models.Count('id'))
        .filter(n__gt=1)
        .order_by('addr')
    )
    return [
        (row['addr'], list(User.objects.filter(email__iexact=row['addr']).order_by('pk')))
        for row in dupes
    ]


class Command(BaseCommand):
    help = (
        'Report accounts sharing an email address (and with --apply, delete the '
        'never-signed-in, owns-nothing duplicates). Required before migration 0089.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--apply',
            action='store_true',
            help='Actually delete the duplicates proved disposable. Reports only without it.',
        )

    def handle(self, *args, **options):
        apply_ = options['apply']
        User = get_user_model()
        groups = duplicate_groups(User)

        if not groups:
            self.stdout.write(self.style.SUCCESS('No duplicate emails. Migration 0089 can run.'))
            return

        self.stdout.write(f'{len(groups)} email address(es) held by more than one account.\n')
        refused = 0
        deleted = 0

        for address, accounts in groups:
            keeper = pick_keeper(accounts)
            self.stdout.write(f'\n{address}  ({len(accounts)} accounts)')
            for u in accounts:
                held = holdings(u)
                owns = (
                    ', '.join(f'{label.split(".")[-1]}={n}' for label, n in sorted(held.items()))
                    or 'nothing'
                )
                mark = 'KEEP' if u is keeper else '    '
                last = (
                    u.last_login.isoformat(sep=' ', timespec='seconds')
                    if u.last_login
                    else 'never signed in'
                )
                self.stdout.write(
                    f'  {mark}  id={u.pk:<5} username={u.username!r:<40} '
                    f'last_login={last:<25} owns: {owns}'
                )

            for u in accounts:
                if u is keeper:
                    continue
                blockers = []
                if u.last_login:
                    blockers.append(
                        f'has signed in ({u.last_login.isoformat(sep=" ", timespec="seconds")})'
                    )
                held = holdings(u)
                if held:
                    blockers.append(
                        'owns '
                        + ', '.join(
                            f'{n} {label.split(".")[-1]}' for label, n in sorted(held.items())
                        )
                    )
                if blockers:
                    refused += 1
                    self.stdout.write(
                        self.style.ERROR(
                            f'  REFUSED id={u.pk}: {"; ".join(blockers)}. '
                            f'Resolve this account by hand — it is not disposable.'
                        )
                    )
                    continue
                if not apply_:
                    self.stdout.write(
                        self.style.WARNING(f'  would delete id={u.pk} ({u.username!r})')
                    )
                    continue
                with transaction.atomic():
                    u.delete()
                deleted += 1
                self.stdout.write(self.style.SUCCESS(f'  deleted id={u.pk}'))

        if not apply_:
            self.stdout.write('\nReport only. Re-run with --apply to delete.')
            return

        self.stdout.write(f'\nDeleted {deleted} account(s).')
        remaining = duplicate_groups(User)
        if remaining:
            raise CommandError(
                f'{len(remaining)} duplicate address(es) remain ({refused} account(s) refused). '
                f'Migration 0089 will refuse to run until they are resolved by hand.'
            )
        self.stdout.write(self.style.SUCCESS('No duplicates remain. Migration 0089 can run.'))
