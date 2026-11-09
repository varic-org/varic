"""Create (or re-assert) the first admin of a self-hosted install. R442.

    manage.py bootstrap_admin --email you@example.com                 # generates + prints a password once
    echo "$PW" | manage.py bootstrap_admin --email you@example.com --password-stdin
    manage.py bootstrap_admin --email you@example.com --reset-password

The result is the account signup would have made — username = email, a personal
workspace — plus a proved address and staff/superuser. Safe to re-run: an existing
account (matched the way sign-in and signup match: email OR username, case-insensitive)
is promoted in place and its password is left alone unless `--reset-password`.
"""

import secrets
import sys

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ...api.workspaces import ensure_personal_workspace
from ...models import EmailVerification


class Command(BaseCommand):
    help = 'Create or promote the admin account for EMAIL. Idempotent.'

    def add_arguments(self, parser):
        parser.add_argument('--email', required=True)
        parser.add_argument(
            '--password-stdin',
            action='store_true',
            help='Read the password from stdin instead of generating one.',
        )
        parser.add_argument(
            '--reset-password',
            action='store_true',
            help='Set a new password on an existing account.',
        )

    def handle(self, *args, email, password_stdin, reset_password, **options):
        email = email.strip().lower()
        if '@' not in email:
            raise CommandError('Enter a valid email address.')
        if len(email) > 150:
            raise CommandError('That email address is too long.')

        User = get_user_model()
        # Same predicate as signup: a legacy no-email account can squat the address as
        # its username. More than one match is exactly what EmailBackend refuses to sign
        # in to, so promoting either would mint an admin nobody can log in as.
        matches = list(User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email))[:2])
        if len(matches) > 1:
            raise CommandError(
                f'{email} matches more than one account; sign-in refuses it. '
                'Resolve with `manage.py dedupe_user_emails` first.'
            )
        user = matches[0] if matches else None

        password = None
        if user is None or reset_password:
            password = self._password(password_stdin, user or User(username=email, email=email))

        with transaction.atomic():
            if user is None:
                user = User.objects.create_user(username=email, email=email, password=password)
            else:
                if not user.email:
                    user.email = email
                if password is not None:
                    user.set_password(password)
            user.is_staff = user.is_superuser = user.is_active = True
            user.save()
            ev, _ = EmailVerification.objects.get_or_create(
                user=user,
                defaults={'email': user.email, 'token': secrets.token_urlsafe(32)},
            )
            if ev.email.lower() != user.email.lower() or not ev.is_verified:
                ev.email = user.email
                ev.verified_at = timezone.now()
                ev.save(update_fields=['email', 'verified_at', 'updated_at'])
            ensure_personal_workspace(user)

        if matches:
            changed = 'password reset' if password is not None else 'password unchanged'
            self.stdout.write(
                f'{user.email} already exists (id={user.pk}); admin ensured, {changed}.'
            )
        else:
            self.stdout.write(f'Created admin {user.email} (id={user.pk}).')
        if password is not None and not password_stdin:
            self.stdout.write(f'password: {password}')
            self.stdout.write('Store it now; it is not shown again.')

    def _password(self, from_stdin, user):
        if not from_stdin:
            return secrets.token_urlsafe(24)
        password = sys.stdin.readline().rstrip('\r\n')
        try:
            validate_password(password, user)
        except ValidationError as e:
            raise CommandError(' '.join(e.messages)) from e
        return password
