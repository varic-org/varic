"""Email becomes the identity: `username = email`, plus an index that keeps it true.

Signup already treated the address as the identity but Django's `User` needs a
username, so signup DERIVED one from the local part — `someone@example.com`
became `someone` — while login matched on username. The result was an account
that could never be signed into with the address the person typed. This closes the
gap from the data side; `devtools.auth_backends.EmailBackend` closes it from the
lookup side.

WHY THIS MIGRATION REFUSES INSTEAD OF DEDUPING
----------------------------------------------
Two accounts on one address cannot both take `username = email` — the column is
unique — so duplicates have to go before this can succeed. The resolution is a
DELETE, and a delete cascades: projects, tickets, runs, sessions. `manage.py migrate`
is run by deploy scripts, by CI, by anyone bringing a box up, and it is run without
being read. Nothing in that path should be capable of destroying an account.

So this migration REFUSES, loudly, naming the addresses, and defers to
`manage.py dedupe_user_emails` — a command whose entire job is that judgement call,
which reports before it acts, and which will not delete an account that has ever
signed in or that holds anything. The cost is one ops step before deploy. The thing
bought is that no automated invocation of `migrate` can ever delete a user.

WHAT IS DELIBERATELY LEFT ALONE
-------------------------------
* **Accounts with a blank email** keep their current username. They become
  un-signin-able through the email backend, which is expected — they have no address
  to sign in with — and `ModelBackend` still reaches them through `/admin`. Four such
  accounts exist locally, each owning a project, and none may be touched.
* **Addresses longer than 150 characters** cannot fit in `username`. Their account
  keeps its old username and is reported. Login is unaffected: the backend resolves
  by `email`, never by `username`. `username = email` is hygiene, not the mechanism.
* **A username already taken by a different account** (a blank-email account whose
  username happens to BE someone's address) is reported and skipped rather than
  crashing the migration. Same reason: the login path does not depend on it.
"""

from django.db import migrations


def set_username_to_email(apps, schema_editor):
    User = apps.get_model('auth', 'User')

    seen, dupes = {}, set()
    for addr in User.objects.exclude(email='').values_list('email', flat=True):
        key = addr.lower()
        if key in seen:
            dupes.add(key)
        seen[key] = True
    if dupes:
        raise RuntimeError(
            'Cannot make email the identity: {} address(es) are held by more than one '
            'account — {}. Two accounts cannot share a username. Run '
            '`python manage.py dedupe_user_emails` to see what each one holds, then '
            '`--apply` to remove the disposable twins, then migrate again. This '
            'migration will not delete an account for you.'.format(
                len(dupes), ', '.join(sorted(dupes))
            )
        )

    taken = {u.lower() for u in User.objects.values_list('username', flat=True)}
    skipped = []
    for user in User.objects.exclude(email='').order_by('pk'):
        target = user.email.strip().lower()
        if not target or target == user.username.lower():
            continue
        if len(target) > 150:
            skipped.append(f'id={user.pk} (address is {len(target)} chars, username caps at 150)')
            continue
        if target in taken:
            skipped.append(f'id={user.pk} (username {target!r} already belongs to another account)')
            continue
        taken.discard(user.username.lower())
        taken.add(target)
        user.username = target
        user.save(update_fields=['username'])

    if skipped:
        print(
            '\n  0089: kept the existing username for {} account(s): {}'.format(
                len(skipped), '; '.join(skipped)
            )
        )
        print(
            '  0089: they still sign in by email — the backend resolves on the email '
            'column, not on username.'
        )


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0088_projectknowledge'),
    ]

    operations = [
        migrations.RunPython(set_username_to_email, migrations.RunPython.noop),
        # Case-insensitive uniqueness on non-blank email, so duplicates cannot regrow
        # and the ambiguity guard in EmailBackend stays unreachable in practice.
        #
        # Raw SQL rather than a model constraint because `auth.User` belongs to
        # django.contrib.auth: adding to its Meta from here would put `makemigrations`
        # permanently out of sync. The partial predicate is load-bearing — the blank
        # emails are numerous and legitimate, and a plain unique index would reject
        # every one after the first.
        migrations.RunSQL(
            sql='CREATE UNIQUE INDEX IF NOT EXISTS auth_user_email_ci_uniq '
            "ON auth_user (LOWER(email)) WHERE email <> '';",
            reverse_sql='DROP INDEX IF EXISTS auth_user_email_ci_uniq;',
        ),
    ]
