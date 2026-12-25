"""Whether a POST to the Teams messaging endpoint really comes from Microsoft's Bot Connector: its
bearer JWT, RS256-signed by a key Bot Framework publishes (JWKS, cached), issued by Bot
Framework, not expired, and naming the activity's own service URL. Which bot it is for (`aud`)
picks the connection; the caller then checks the tenant against that connection's."""

from __future__ import annotations

import jwt
import requests

OPENID = 'https://login.botframework.com/v1/.well-known/openidconfiguration'
ISSUER = 'https://api.botframework.com'
KEYS_CACHE, KEYS_S = 'teams-jwks', 24 * 3600
REFETCHED, REFETCH_S = 'teams-jwks-refetched', 300  # an unknown key refetches at most this often
LEEWAY_S = 300  # Bot Framework allows five minutes of clock skew
TIMEOUT = 10


class Refused(Exception):
    """Not a request Microsoft signed for us: nothing runs."""


def _fetch() -> dict:
    meta = requests.get(OPENID, timeout=TIMEOUT).json()
    keys = requests.get(meta['jwks_uri'], timeout=TIMEOUT).json().get('keys') or []
    return {k['kid']: k for k in keys if k.get('kid')}


def _keys(fresh: bool = False) -> dict:
    from django.core.cache import cache

    if not fresh and (hit := cache.get(KEYS_CACHE)):
        return hit
    try:
        keys = _fetch()
    except (requests.RequestException, ValueError, KeyError) as exc:
        raise Refused(f'Bot Framework keys could not be fetched: {exc}') from None
    cache.set(KEYS_CACHE, keys, KEYS_S)
    return keys


def _key(kid: str) -> dict:
    """The signing key named `kid`; an unknown one fetches the set again (keys rotate)."""
    from django.core.cache import cache

    if found := _keys().get(kid):
        return found
    if not cache.add(REFETCHED, True, REFETCH_S):  # anyone can send an unknown kid
        return {}
    return _keys(fresh=True).get(kid) or {}


def claims(authorization: str, activity: dict) -> dict:
    """The verified token's claims, or Refused. `aud` is the bot's app id."""
    scheme, _, token = (authorization or '').partition(' ')
    if scheme.lower() != 'bearer' or not token:
        raise Refused('No bearer token.')
    try:
        kid = jwt.get_unverified_header(token).get('kid') or ''
    except jwt.PyJWTError:
        raise Refused('Not a token.') from None
    if not isinstance(kid, str):
        raise Refused('Not a key id.')
    jwk = _key(kid)
    if not jwk:
        raise Refused('Signed by a key Bot Framework does not publish.')
    if activity.get('channelId') not in (jwk.get('endorsements') or ()):
        raise Refused('That key is not endorsed for this channel.')
    try:
        got = jwt.decode(token, jwt.PyJWK(jwk).key, algorithms=['RS256'], issuer=ISSUER,
                         leeway=LEEWAY_S, options={'verify_aud': False,
                                                   'require': ['exp', 'iss', 'aud']})  # fmt: skip
    except jwt.PyJWTError as exc:
        raise Refused(f'Token refused: {exc}') from None
    said = (got.get('serviceurl') or '').rstrip('/')  # Bot Framework's claim name is lowercase
    if not said or said != (activity.get('serviceUrl') or '').rstrip('/'):
        raise Refused('The token names another service URL.')
    return got
