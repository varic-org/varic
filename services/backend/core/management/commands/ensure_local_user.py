"""Create the desktop install's one user. Idempotent.

    manage.py ensure_local_user

The app runs it after `migrate`, before it starts the server. The sign-in route creates
the user too if it is missing, so this is the explicit form, not a second mechanism.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create the desktop install's user and workspace. Desktop profile only."

    def handle(self, *args, **options):
        if not getattr(settings, 'VARIC_HOST_TOKEN', ''):
            raise CommandError(
                'ensure_local_user is for the desktop profile (config.settings_desktop). '
                'A hosted server has accounts: use bootstrap_admin.'
            )
        from devtools.api.auth import ensure_local_user

        user = ensure_local_user()
        self.stdout.write(f'local user {user.email} (id={user.pk})')
