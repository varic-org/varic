"""Send one real email and report exactly what the provider said.

Exists because "does mail actually arrive" is the only question that matters and it
is the one nobody can answer by reading code. Every failure mode here — no key, an
unverified sending domain, a sandbox recipient that is not the account owner — looks
identical from the application's side: the signup succeeds and the user waits
forever for a mail that was never accepted.

    python manage.py send_test_email you@example.com
"""

from django.conf import settings
from django.core.management.base import BaseCommand

from devtools import mailer


class Command(BaseCommand):
    help = 'Send a test email through the configured provider and report the result.'

    def add_arguments(self, parser):
        parser.add_argument('to', help='recipient address')
        parser.add_argument(
            '--verification',
            action='store_true',
            help='send the real verification template instead of a plain note',
        )

    def handle(self, *args, **opts):
        to = opts['to']
        if not mailer.is_configured():
            self.stderr.write(
                self.style.ERROR(
                    'RESEND_API_KEY is not set — nothing would be sent. '
                    'Add it to .env and restart the backend.'
                )
            )
            return
        self.stdout.write(f'from: {settings.DEFAULT_FROM_EMAIL}')
        self.stdout.write(f'to:   {to}')

        if opts['verification']:
            ok = mailer.send_verification_email(
                to, '123456', f'{settings.PUBLIC_APP_URL}/verify-email?token=test-token'
            )
        else:
            ok = mailer.send_email(
                to, 'varic test email', '<p>If you are reading this, transactional email works.</p>'
            )

        if ok:
            self.stdout.write(self.style.SUCCESS('accepted by the provider'))
            self.stdout.write(
                'Accepted is not delivered — check the inbox, then spam. If it is in '
                'spam, the sending domain needs SPF/DKIM/DMARC records.'
            )
        else:
            self.stderr.write(
                self.style.ERROR(
                    'REJECTED — see the backend log for the provider reason. The usual '
                    'causes are an unverified sending domain, or the sandbox sender '
                    '(onboarding@resend.dev) which only delivers to the Resend account '
                    "owner's own address."
                )
            )
