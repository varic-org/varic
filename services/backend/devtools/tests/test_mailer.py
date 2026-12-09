"""Which transport a mail leaves by: Resend when its key is set, any SMTP server when
EMAIL_HOST is set, Resend when both, nothing on a dev box or with neither."""

import smtplib
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.mail.backends.locmem import EmailBackend as LocmemBackend
from django.core.management import call_command
from django.test import TestCase, override_settings

from .. import mailer

SMTP = dict(
    RESEND_API_KEY='',
    EMAIL_HOST='smtp.example.com',
    EMAIL_HOST_USER='apikey',
    EMAIL_HOST_PASSWORD='hunter2-secret',
    VARIC_DEV_EMAIL_CODE='',
    DEBUG=False,
    DEFAULT_FROM_EMAIL='varic <mail@example.com>',
)


class IsConfigured(TestCase):
    def check(self, expected, **settings):
        with override_settings(VARIC_DEV_EMAIL_CODE='', DEBUG=False, **settings):
            self.assertIs(mailer.is_configured(), expected, settings)

    def test_neither_resend_nor_smtp_is_not_configured(self):
        self.check(False, RESEND_API_KEY='', EMAIL_HOST='')

    def test_a_resend_key_alone_is_configured(self):
        self.check(True, RESEND_API_KEY='re_x', EMAIL_HOST='')

    def test_an_smtp_host_alone_is_configured(self):
        self.check(True, RESEND_API_KEY='', EMAIL_HOST='smtp.example.com')

    def test_both_is_configured(self):
        self.check(True, RESEND_API_KEY='re_x', EMAIL_HOST='smtp.example.com')

    def test_a_dev_box_never_sends_whatever_is_set(self):
        with override_settings(
            RESEND_API_KEY='re_x',
            EMAIL_HOST='smtp.example.com',
            VARIC_DEV_EMAIL_CODE='000000',
            DEBUG=True,
        ):
            self.assertFalse(mailer.is_configured())


class SmtpTestCase(TestCase):
    def setUp(self):
        mailer._smtp_down_until = 0.0  # an unreachable-server test must not leak its backoff


class SendsBySmtp(SmtpTestCase):
    def send(self, **settings):
        with (
            override_settings(**{**SMTP, **settings}),
            mock.patch.object(mailer, 'get_connection', return_value=LocmemBackend()) as conn,
            mock.patch.object(mailer, '_post') as post,
        ):
            ok = mailer.send_email('new@acme.com', 'Hello', '<p>Hi <b>there</b></p>')
        return ok, conn, post

    def test_an_smtp_host_sends_the_html_mail_with_a_plain_text_fallback(self):
        ok, conn, post = self.send()
        self.assertTrue(ok)
        post.assert_not_called()
        self.assertEqual(
            conn.call_args.kwargs['backend'], 'django.core.mail.backends.smtp.EmailBackend'
        )
        self.assertEqual(conn.call_args.kwargs['timeout'], mailer.TIMEOUT_SECONDS)
        self.assertIs(conn.call_args.kwargs['fail_silently'], False)
        [m] = mail.outbox
        self.assertEqual(m.from_email, 'varic <mail@example.com>')
        self.assertEqual(m.to, ['new@acme.com'])
        self.assertEqual(m.subject, 'Hello')
        self.assertEqual(m.alternatives[0][:2], ('<p>Hi <b>there</b></p>', 'text/html'))
        self.assertEqual(m.body.strip(), 'Hi there')

    def test_the_plain_text_part_keeps_every_link(self):
        html = (
            '<p>Join\n  us</p><p><a href="https://x.test/j?t=1" style="a">Join <b>acme</b></a></p>'
        )
        self.assertEqual(mailer._plain_text(html), 'Join us\n\nJoin acme: https://x.test/j?t=1')

    def test_ssl_wins_over_the_default_tls_so_port_465_needs_one_setting(self):
        _, conn, _ = self.send(EMAIL_USE_SSL=True, EMAIL_USE_TLS=True)
        self.assertIs(conn.call_args.kwargs['use_ssl'], True)
        self.assertIs(conn.call_args.kwargs['use_tls'], False)

    def test_resend_wins_when_both_are_set(self):
        ok, conn, post = self.send(RESEND_API_KEY='re_x')
        conn.assert_not_called()
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0]['to'], ['new@acme.com'])
        self.assertEqual(mail.outbox, [])

    def test_an_smtp_failure_returns_false_and_logs_no_credential(self):
        backend = mock.Mock()
        backend.send_messages.side_effect = smtplib.SMTPAuthenticationError(
            535, b'auth failed for apikey hunter2-secret'
        )
        with (
            override_settings(**SMTP),
            mock.patch.object(mailer, 'get_connection', return_value=backend),
            self.assertLogs('devtools.mailer', 'WARNING') as logs,
        ):
            ok = mailer.send_email('new@acme.com', 'Hello', '<p>Hi</p>')
        self.assertFalse(ok)
        line = '\n'.join(logs.output)
        self.assertIn('SMTPAuthenticationError', line)
        self.assertIn('535', line)
        for secret in ('hunter2-secret', 'apikey', 'auth failed'):
            self.assertNotIn(secret, line)

    def test_an_unreachable_server_returns_false(self):
        backend = mock.Mock()
        backend.send_messages.side_effect = TimeoutError('timed out')
        with (
            override_settings(**SMTP),
            mock.patch.object(mailer, 'get_connection', return_value=backend),
            self.assertLogs('devtools.mailer', 'WARNING') as logs,
        ):
            self.assertFalse(mailer.send_email('new@acme.com', 'Hello', '<p>Hi</p>'))
        self.assertIn('TimeoutError', logs.output[0])
        self.assertIn('smtp.example.com:587', logs.output[0])

    def test_after_an_unreachable_server_the_next_sends_fail_fast(self):
        backend = mock.Mock()
        backend.send_messages.side_effect = TimeoutError('timed out')
        with (
            override_settings(**SMTP),
            mock.patch.object(mailer, 'get_connection', return_value=backend) as conn,
        ):
            for _ in range(3):
                self.assertFalse(mailer.send_email('new@acme.com', 'Hello', '<p>Hi</p>'))
        self.assertEqual(conn.call_count, 1)

    def test_a_refused_login_does_not_back_off(self):
        backend = mock.Mock()
        backend.send_messages.side_effect = smtplib.SMTPAuthenticationError(535, b'no')
        with (
            override_settings(**SMTP),
            mock.patch.object(mailer, 'get_connection', return_value=backend) as conn,
        ):
            mailer.send_email('a@acme.com', 'Hello', '<p>Hi</p>')
            mailer.send_email('b@acme.com', 'Hello', '<p>Hi</p>')
        self.assertEqual(conn.call_count, 2)

    def test_send_test_email_says_it_went_by_smtp_and_where(self):
        out = StringIO()
        with (
            override_settings(**SMTP),
            mock.patch.object(mailer, 'get_connection', return_value=LocmemBackend()),
        ):
            call_command('send_test_email', 'ops@acme.com', stdout=out, stderr=StringIO())
        self.assertIn('via:  SMTP smtp.example.com:587', out.getvalue())
        self.assertIn('accepted by the provider', out.getvalue())


class SmtpNeverRaises(SmtpTestCase):
    """Best-effort means a bad address or an empty sender returns False, as Resend does,
    instead of a 500 that rolls back the signup. The SMTP server is faked at the socket
    class so Django's real backend builds and sanitises the message."""

    def send(self, to, **settings):
        with (
            override_settings(**{**SMTP, 'EMAIL_USE_TLS': False, **settings}),
            mock.patch('smtplib.SMTP'),
        ):
            return mailer.send_email(to, 'Hello', '<p>Hi</p>')

    def test_an_empty_sender_from_the_shipped_env_template_returns_false(self):
        # Settings fall back to a default for a blank value; this pins the mailer's own
        # guard should a sender still be empty or invalid.
        self.assertFalse(self.send('new@acme.com', DEFAULT_FROM_EMAIL=''))

    def test_a_malformed_recipient_returns_false(self):
        # signup and invitations only check for an '@'.
        self.assertFalse(self.send('bob@x@acme.com'))
