"""The MCP authorization protocol — discovery, registration, PKCE, tokens — and nothing else.

PURE: httpx and the `mcp` SDK's helpers, no host. Every function takes the `httpx.Client` to
speak through, so the host decides what may be dialled (the backend wraps it in its SSRF
guard) and what the client calls itself (its User-Agent), and a test hands in a
`MockTransport`. No store either: what to keep, where, and when
to refresh is the caller's.

The chain (MCP authorization spec, 2025-06-18): a 401 names the protected-resource metadata
(RFC 9728) → that names the authorization server → its metadata (RFC 8414, path-inserted, then
OpenID) names the endpoints. A server that cannot do PKCE S256 is refused, and every endpoint it
names must be https — plain http only on loopback, where a laptop calls its own port, or, with
the operator's private allowlist set (R797), to a host the server's pinning client then finds
only on that list (`agentbuilder/mcp_oauth/net.py`).

THIS MODULE IS NOT A PRESET. `integrations.mcp`'s registry imports every module here looking
for `PRESET`; this one has none, and its SDK imports are lazy so that scan stays cheap.
"""

import time
from urllib.parse import urlencode, urlsplit

import httpx

#: The token endpoint gets this long, then the caller is told the server could not be reached.
TOKEN_SECONDS = 10.0

LOOPBACK = ('localhost', '127.0.0.1', '::1')


class OAuthError(Exception):
    """Every refusal here: `str()` is a sentence a person can read."""


class OAuthDiscoveryError(OAuthError):
    """The server's metadata is missing, malformed, unsafe, or refuses something we need."""


class OAuthNetworkError(OAuthError):
    """The server could not be reached, or answered with a server error: try again later."""


class InvalidGrant(OAuthError):
    """The grant is gone (`invalid_grant`, or any other 400/401): sign in again."""


class InvalidClient(InvalidGrant):
    """The registered client is unknown to the server: register again, then sign in again."""


class IssuerMismatch(OAuthError):
    """The redirect's `iss` (RFC 9207) names a different server than the one asked."""


def check_url(url):
    """`url`, or `OAuthDiscoveryError`: https, or plain http to this machine's own loopback or,
    with an allowlist set, to a host the pinning client judges by the addresses it dials."""
    from credentials_core import private_reach

    parts = urlsplit(str(url or ''))
    if parts.scheme == 'https' and parts.hostname:
        return str(url)
    if parts.scheme == 'http' and parts.hostname:
        if parts.hostname in LOOPBACK or private_reach.current().set:
            return str(url)
    raise OAuthDiscoveryError(f'{url or "(no address)"} is not an https address.')


def _send(http, method, url, **kw):
    try:
        return http.request(method, check_url(url), **kw)
    except httpx.TransportError as exc:
        raise OAuthNetworkError(f'could not reach {urlsplit(url).hostname} ({type(exc).__name__})')


def _json(response):
    try:
        got = response.json()
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


def _first_json(http, urls):
    """The first of `urls` answering 200 with a JSON object, as `(url, body)`; `(None, None)`."""
    for url in urls:
        response = _send(http, 'GET', url, headers={'Accept': 'application/json'})
        body = _json(response) if response.status_code == 200 else None
        if body is not None:
            return url, body
    return None, None


def _resource_metadata(header):
    from mcp.client.auth.utils import extract_field_from_www_auth

    return extract_field_from_www_auth(httpx.Response(401, headers={'WWW-Authenticate': header}),
                                       'resource_metadata')  # fmt: skip


def discover(http, mcp_url, www_authenticate=None):
    """The authorization server's metadata for `mcp_url`, plus `resource` — the RFC 8707
    identifier every authorize, exchange and refresh must name.

    `www_authenticate` is the 401's header when the caller has one; without it the well-known
    paths are tried. Raises `OAuthDiscoveryError` or `OAuthNetworkError`."""
    from mcp.client.auth.utils import build_protected_resource_metadata_discovery_urls as prm_urls
    from mcp.shared.auth import ProtectedResourceMetadata
    from mcp.shared.auth_utils import check_resource_allowed, resource_url_from_server_url
    from pydantic import ValidationError

    header_url = _resource_metadata(www_authenticate) if www_authenticate else None
    if header_url:
        check_url(header_url)
    _url, prm = _first_json(http, prm_urls(header_url, mcp_url))
    canonical = resource_url_from_server_url(mcp_url)
    resource, issuer_url = canonical, None
    if prm is not None:
        try:
            ProtectedResourceMetadata.model_validate(prm)
        except ValidationError:
            raise OAuthDiscoveryError(f'{mcp_url} published unreadable resource metadata.')
        resource = str(prm['resource'])
        if not check_resource_allowed(canonical, resource):
            raise OAuthDiscoveryError(f'{mcp_url} published metadata for {resource}.')
        issuer_url = str(prm['authorization_servers'][0])
    return {**server_metadata(http, issuer_url, mcp_url), 'resource': resource}


def server_metadata(http, issuer, mcp_url=None):
    """The authorization server's own metadata (RFC 8414), checked: it names itself `issuer`,
    does PKCE S256, and every endpoint it names is https. `issuer` `None` is the legacy
    2025-03-26 shape — the metadata sits at `mcp_url`'s origin. A refresh calls this alone,
    with the issuer recorded at sign-in."""
    from mcp.client.auth.utils import (
        build_oauth_authorization_server_metadata_discovery_urls as as_urls,
    )
    from mcp.client.auth.utils import issuers_match
    from mcp.shared.auth import OAuthMetadata
    from pydantic import ValidationError

    asked, meta = _first_json(http, as_urls(issuer, mcp_url or issuer))
    if meta is None:
        raise OAuthDiscoveryError(
            f'{issuer or mcp_url} publishes no sign-in metadata varic can read.'
        )
    try:
        OAuthMetadata.model_validate(meta)
    except ValidationError:
        raise OAuthDiscoveryError(f'{asked} is not readable sign-in server metadata.')
    if not issuers_match(str(meta['issuer']), issuer or _origin(mcp_url)):
        raise OAuthDiscoveryError(f'{asked} claims to be {meta["issuer"]}.')
    if 'S256' not in (meta.get('code_challenge_methods_supported') or []):
        raise OAuthDiscoveryError(f'{meta["issuer"]} does not support PKCE (S256).')
    for key in ('authorization_endpoint', 'token_endpoint', 'registration_endpoint',
                'revocation_endpoint'):  # fmt: skip
        if meta.get(key):
            check_url(meta[key])
    _browser_url(meta['authorization_endpoint'])
    return meta


def _browser_url(url):
    """The sign-in page the person's BROWSER opens: no server-side pin judges it, so the
    allowlist never buys it plain http. https, or http to loopback only."""
    parts = urlsplit(str(url or ''))
    if parts.scheme == 'https' or (parts.scheme == 'http' and parts.hostname in LOOPBACK):
        return str(url)
    raise OAuthDiscoveryError(f'{url or "(no address)"} is not an https address.')


def _origin(url):
    parts = urlsplit(url)
    return f'{parts.scheme}://{parts.netloc}'


def register(http, meta, redirect_uri, client_name):
    """Dynamic client registration (RFC 7591) of a PUBLIC client for `redirect_uri`:
    `{'client_id', 'client_secret'}`, the secret `None` unless the server insisted on one."""
    endpoint = meta.get('registration_endpoint')
    if not endpoint:
        raise OAuthDiscoveryError(f'{meta["issuer"]} does not let varic register itself.')
    body = {
        'client_name': client_name,
        'redirect_uris': [redirect_uri],
        'grant_types': ['authorization_code', 'refresh_token'],
        'response_types': ['code'],
        'token_endpoint_auth_method': 'none',
    }
    response = _send(http, 'POST', endpoint, json=body)
    got = _json(response) or {}
    if response.status_code >= 500:
        raise OAuthNetworkError(f'{meta["issuer"]} answered HTTP {response.status_code}.')
    if response.status_code not in (200, 201) or not got.get('client_id'):
        why = got.get('error_description') or got.get('error') or f'HTTP {response.status_code}'
        raise OAuthDiscoveryError(f'{meta["issuer"]} refused to register varic: {why}.')
    return {'client_id': str(got['client_id']), 'client_secret': got.get('client_secret')}


def pkce():
    """`(verifier, challenge)` — a fresh S256 pair."""
    from mcp.client.auth.oauth2 import PKCEParameters

    pair = PKCEParameters.generate()
    return pair.code_verifier, pair.code_challenge


def authorize_url(meta, client_id, redirect_uri, state, code_challenge, resource, scope=None):
    """Where to send the person. No `scope` unless asked: the server grants its default."""
    params = {
        'response_type': 'code',
        'client_id': client_id,
        'redirect_uri': redirect_uri,
        'state': state,
        'code_challenge': code_challenge,
        'code_challenge_method': 'S256',
        'resource': resource,
    }
    if scope:
        params['scope'] = scope
    endpoint = str(meta['authorization_endpoint'])
    return f'{endpoint}{"&" if "?" in endpoint else "?"}{urlencode(params)}'


def check_iss(meta, iss):
    """RFC 9207: the redirect's `iss` must be the server we sent the person to — and must be
    there at all when that server said it always sends one."""
    if iss is None:
        if meta.get('authorization_response_iss_parameter_supported'):
            raise IssuerMismatch('the sign-in answer did not say which server sent it.')
        return
    if iss != meta['issuer']:
        raise IssuerMismatch(f'the sign-in answer came from {iss}, not {meta["issuer"]}.')


def _token(http, meta, form, client_secret, now):
    if client_secret:
        form = {**form, 'client_secret': client_secret}
    response = _send(http, 'POST', meta['token_endpoint'], data=form, timeout=TOKEN_SECONDS)
    got = _json(response) or {}
    if response.status_code in (400, 401):
        error = str(got.get('error') or '')
        why = got.get('error_description') or error or f'HTTP {response.status_code}'
        if error in ('invalid_client', 'unauthorized_client'):
            raise InvalidClient(f'{meta["issuer"]} no longer knows varic: {why}.')
        raise InvalidGrant(f'{meta["issuer"]} refused the sign-in: {why}.')
    if response.status_code != 200 or not got.get('access_token'):
        raise OAuthNetworkError(f'{meta["issuer"]} answered HTTP {response.status_code}.')
    # A non-numeric `expires_in` is read as none sent: the token is used until it is refused.
    try:
        expires_in = int(got.get('expires_in'))
    except (TypeError, ValueError, OverflowError):
        expires_in = None
    return {
        'access_token': str(got['access_token']),
        'refresh_token': got.get('refresh_token'),
        'expires_at': int((now if now is not None else time.time()) + expires_in)
        if expires_in is not None
        else None,
        'scope': got.get('scope'),
    }


def exchange(http, meta, *, code, verifier, client_id, redirect_uri, resource,
             client_secret=None, now=None):  # fmt: skip
    """The authorization code for tokens: `{access_token, refresh_token, expires_at, scope}`."""
    form = {
        'grant_type': 'authorization_code',
        'code': code,
        'code_verifier': verifier,
        'client_id': client_id,
        'redirect_uri': redirect_uri,
        'resource': resource,
    }
    return _token(http, meta, form, client_secret, now)


def refresh(http, meta, *, refresh_token, client_id, resource, client_secret=None, now=None):
    """New tokens for a refresh token. A server that rotates sends a new refresh token and the
    old one is dead; one that does not, sends none and the old one stays good."""
    form = {
        'grant_type': 'refresh_token',
        'refresh_token': refresh_token,
        'client_id': client_id,
        'resource': resource,
    }
    got = _token(http, meta, form, client_secret, now)
    return {**got, 'refresh_token': got['refresh_token'] or refresh_token}


def revoke(http, meta, token, client_id, client_secret=None):
    """RFC 7009, best effort: True when the server accepted it, False for anything else."""
    endpoint = meta.get('revocation_endpoint')
    if not endpoint:
        return False
    form = {'token': token, 'client_id': client_id}
    if client_secret:
        form['client_secret'] = client_secret
    try:
        response = _send(http, 'POST', endpoint, data=form, timeout=TOKEN_SECONDS)
    except OAuthError:
        return False
    return response.status_code == 200
