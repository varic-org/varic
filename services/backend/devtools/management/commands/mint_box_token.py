"""Print a single-use box install token for the box on THIS server's machine. R679.

    manage.py mint_box_token                       # the oldest admin's personal workspace
    manage.py mint_box_token --email you@example.com --name this-server

`varic box add` (infra/selfhost/varic) runs it and feeds the token to /box/install.sh on the
same machine. The box is found by NAME in the workspace and made once, so a re-run hands back
the live command for the same box (a reinstall), never a second box. Stdout is the token alone.
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from ... import boxes
from ...api.workspaces import ensure_personal_workspace
from ...models import WorkerHost


class Command(BaseCommand):
    help = 'Print a single-use install token for the worker named NAME (made on first use).'

    def add_arguments(self, parser):
        parser.add_argument('--email', default='', help='Admin whose workspace gets the worker.')
        parser.add_argument('--name', default='this-server')

    def handle(self, *args, email, name, **options):
        admins = get_user_model().objects.filter(is_superuser=True, is_active=True)
        user = (
            admins.filter(email__iexact=email.strip()).first()
            if email
            else admins.order_by('date_joined', 'id').first()
        )
        if user is None:
            raise CommandError(
                f'no active admin {email}' if email else 'no admin yet: run bootstrap_admin first'
            )
        workspace = ensure_personal_workspace(user)
        host = boxes.servers(workspace).filter(name=name).first()
        if host is None:
            host = boxes.create_box(workspace)
            WorkerHost.objects.filter(pk=host.pk).update(name=name)
            host.refresh_from_db()
        _, token = boxes.current_install_token(host, user)
        self.stdout.write(token)
