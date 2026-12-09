"""Send one real email and report exactly what the provider said.

Exists because "does mail actually arrive" is the only question that matters and it
is the one nobody can answer by reading code. Every failure mode here — no key, an
unverified sending domain, a sandbox recipient, an SMTP login refused — looks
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
                    'Neither RESEND_API_KEY nor EMAIL_HOST is set — nothing would be sent. '
                    'Add one to .env and restart the backend.'
                )
            )
            return
        resend = bool(settings.RESEND_API_KEY)
        via = 'Resend' if resend else f'SMTP {settings.EMAIL_HOST}:{settings.EMAIL_PORT}'
        self.stdout.write(f'via:  {via}')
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
            hint = (
                'an unverified sending domain, or the sandbox sender (onboarding@resend.dev) '
                "which only delivers to the Resend account owner's own address."
                if resend
                else 'a wrong host/port/TLS setting, a refused login, or a sender address '
                'the provider does not allow.'
            )
            self.stderr.write(
                self.style.ERROR(
                    'REJECTED — see the backend log for the provider reason. The usual '
                    f'causes are {hint}'
                )
            )
