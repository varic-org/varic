"""The registration varic holds at each MCP sign-in server, cached install-wide.

One row per `(issuer, redirect_uri)`: registering is free but not idempotent, so a server
would otherwise collect a new client every time anyone signs in. A server that answers
`invalid_client` has forgotten us — the row goes, and the next Connect registers again.

The desktop app's redirect is loopback on a port that changes every launch, so registering for
one drops the issuer's rows for the old ports: they are only this cache, and a stored grant
keeps its own `client_id`, so refreshing it is unaffected.
"""

from urllib.parse import urlsplit

from django.db import IntegrityError, transaction

from integrations.mcp import oauth

from ..models import McpOAuthClient

CLIENT_NAME = 'Varic'


def _info(row):
    return {'client_id': row.client_id, 'client_secret': row.client_secret}


def _loopback(uri):
    return urlsplit(uri).hostname in oauth.LOOPBACK


def _drop_other_ports(issuer, redirect_uri):
    if not _loopback(redirect_uri):
        return
    stale = McpOAuthClient.objects.filter(issuer=issuer).exclude(redirect_uri=redirect_uri)
    stale.filter(pk__in=[r.pk for r in stale if _loopback(r.redirect_uri)]).delete()


def client_for(http, meta, redirect_uri):
    """`{client_id, client_secret}` for this server and redirect — cached, else registered."""
    issuer = meta['issuer']
    row = McpOAuthClient.objects.filter(issuer=issuer, redirect_uri=redirect_uri).first()
    if row is not None:
        return _info(row)
    got = oauth.register(http, meta, redirect_uri, CLIENT_NAME)
    _drop_other_ports(issuer, redirect_uri)
    row = McpOAuthClient(issuer=issuer, redirect_uri=redirect_uri, client_id=got['client_id'])
    row.client_secret = got['client_secret']
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError:  # a concurrent sign-in registered first: use theirs
        row = McpOAuthClient.objects.get(issuer=issuer, redirect_uri=redirect_uri)
    return _info(row)


def forget(issuer, client_id):
    """The server no longer knows `client_id`: drop every cached row naming it."""
    McpOAuthClient.objects.filter(issuer=issuer, client_id=client_id).delete()
