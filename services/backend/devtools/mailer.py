"""Outbound transactional email: Resend, or any SMTP provider.

The transport is picked by which config is present, never by a provider name:
RESEND_API_KEY → Resend's HTTP API; EMAIL_HOST → SMTP (Mailgun, SES, SendGrid, Postmark,
Gmail… all speak it). Both set → Resend, so a deployment that adds SMTP settings beside a
working key keeps sending exactly as before.

Resend is deliberately NOT the `resend` SDK: `requests` is already a dependency, the API
is one POST, and a package means rebuilding the backend image for four lines of HTTP.

Sending is BEST-EFFORT by design. A provider outage must not fail a signup that
already succeeded — the account exists, and `POST /verify-email/resend/` is the
recovery. Callers get a bool and decide what to tell the user; nothing here raises.
"""

import logging
import re
import smtplib
import time

import requests
from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.utils.html import strip_tags

logger = logging.getLogger(__name__)

RESEND_ENDPOINT = 'https://api.resend.com/emails'
TIMEOUT_SECONDS = 10
# Mail is drawn on white, in the default palette's light values: packages/ui's accent.solid,
# fg.onAccent, fg.default, fg.muted (Iris). Copies, checked by `npm run check:palettes`.
EMAIL_COLOURS = {'accent': '#5E5CE6', 'on_accent': '#FFFFFF', 'text': '#171A2C', 'muted': '#5F6584'}


def is_configured() -> bool:
    """Whether mail should actually leave this machine.

    False on a development box even when a key is present. Local work signs up
    fixture addresses (acme.com and friends) that a verified domain accepts and then
    hard-bounces, and bounce rate is what sender reputation is made of — so a
    developer poking at endpoints should never be able to spend it. The dev email
    code already lets every flow complete without mail; sending as well buys nothing
    and costs deliverability for real users.

    The self-host installer mirrors this check in bash to say "email is not set up"
    (setup_release, infra/scripts/selfhost/release.sh): a new transport changes both.
    """
    if bool(getattr(settings, 'VARIC_DEV_EMAIL_CODE', '')) and settings.DEBUG:
        return False
    return bool(getattr(settings, 'RESEND_API_KEY', '') or getattr(settings, 'EMAIL_HOST', ''))


def _post(payload: dict) -> bool:
    try:
        r = requests.post(
            RESEND_ENDPOINT,
            headers={'Authorization': f'Bearer {settings.RESEND_API_KEY}'},
            json=payload,
            timeout=TIMEOUT_SECONDS,
        )
    except requests.RequestException as e:
        # No key material in the log line — this ends up in shipped log bundles.
        logger.warning('email send failed (transport): %s', e.__class__.__name__)
        return False
    if r.status_code >= 400:
        # Resend's body carries the actionable reason (unverified domain, a sandbox
        # recipient that is not the account owner), so keep it — it is the single
        # most useful thing when mail silently does not arrive.
        logger.warning('email send failed (%s): %s', r.status_code, r.text[:300])
        return False
    return True


_LINK = re.compile(r'<a\s[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_BLOCK_END = re.compile(r'</(?:p|div|h\d|li|tr)>|<br\s*/?>', re.I)


def _plain_text(html: str) -> str:
    # One paragraph per block, whitespace collapsed; a link keeps its URL, since an
    # invite's only way in is its "Join" link.
    html = _LINK.sub(lambda m: f'{strip_tags(m[2]).strip()}: {m[1]}', html)
    blocks = (' '.join(strip_tags(b).split()) for b in _BLOCK_END.split(html))
    return '\n\n'.join(b for b in blocks if b)


# After an unreachable server, fail fast for a while instead of paying the timeout per mail:
# an invite batch is up to 50 sends inside one request, and 50 x 10s outlives the worker.
SMTP_BACKOFF_SECONDS = 60
_smtp_down_until = 0.0


def _smtp(to: str, subject: str, html: str) -> bool:
    global _smtp_down_until
    where = f'{settings.EMAIL_HOST}:{settings.EMAIL_PORT}'
    if time.monotonic() < _smtp_down_until:
        logger.warning('email send skipped (smtp): %s was unreachable moments ago', where)
        return False
    if '@resend.dev' in settings.DEFAULT_FROM_EMAIL:
        logger.warning('email via smtp with the Resend sandbox sender: set DEFAULT_FROM_EMAIL')
    try:
        msg = EmailMultiAlternatives(subject, _plain_text(html), settings.DEFAULT_FROM_EMAIL, [to])
        msg.attach_alternative(html, 'text/html')
        # SSL wins over the TLS default: Django refuses both, and port 465 should need one knob.
        sent = get_connection(
            backend='django.core.mail.backends.smtp.EmailBackend',
            fail_silently=False,
            timeout=TIMEOUT_SECONDS,
            use_ssl=settings.EMAIL_USE_SSL,
            use_tls=settings.EMAIL_USE_TLS and not settings.EMAIL_USE_SSL,
        ).send_messages([msg])
    # ValueError: Django refuses a malformed or empty address, or a header with a newline,
    # while building the message — a bad signup address must not become a 500.
    except (smtplib.SMTPException, OSError, ValueError) as e:
        # Class and SMTP code only: the server's text can echo the AUTH exchange, and this
        # ends up in shipped log bundles.
        code = getattr(e, 'smtp_code', '')
        logger.warning('email send failed (smtp %s): %s %s', where, e.__class__.__name__, code)
        # SMTPException is an OSError too; only a transport failure means "down".
        if isinstance(e, OSError) and not isinstance(e, smtplib.SMTPException):
            _smtp_down_until = time.monotonic() + SMTP_BACKOFF_SECONDS
        return False
    return bool(sent)


def send_email(to: str, subject: str, html: str) -> bool:
    if not is_configured():
        logger.info('email not configured — would have sent %r to %s', subject, to)
        return False
    if not settings.RESEND_API_KEY:
        return _smtp(to, subject, html)
    return _post(
        {
            'from': settings.DEFAULT_FROM_EMAIL,
            'to': [to],
            'subject': subject,
            'html': html,
        }
    )


def send_verification_email(to: str, code: str, link: str) -> bool:
    """Both a code and a link, on purpose.

    The link is one click on the machine that opened the mail; the code survives
    reading mail on a phone while signing up on a laptop, which is the common case
    and the one a link-only flow dead-ends.
    """
    c = EMAIL_COLOURS
    html = f"""
      <div style="font-family:-apple-system,Segoe UI,sans-serif;font-size:15px;color:{c['text']}">
        <p>Confirm your email to finish setting up varic.</p>
        <p style="margin:24px 0">
          <a href="{link}" style="background:{c['accent']};color:{c['on_accent']};padding:10px 18px;
             border-radius:6px;text-decoration:none;font-weight:600">Confirm email</a>
        </p>
        <p style="color:{c['muted']}">Or enter this code: <strong
           style="font-size:20px;letter-spacing:2px">{code}</strong></p>
        <p style="color:{c['muted']};font-size:13px">If you did not sign up for varic,
           you can ignore this — no account is active until it is confirmed.</p>
      </div>
    """
    return send_email(to, 'Confirm your email for varic', html)
