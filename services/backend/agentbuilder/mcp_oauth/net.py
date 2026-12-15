"""The one HTTP client every sign-in call goes through: discovery, registration, tokens.

The dial client pins only the MCP host the resolver judged; a sign-in reaches OTHER hosts the
server named in its own metadata — any of which could point a varic server at its own
network. So on a server every request is judged by `devtools.urlguard` (all DNS answers, no
private or internal address) and sent to the address judged, TLS still checked against the
name. On the user's own machine (`on_this_computer`) loopback is the normal place for a dev
server to live, and nothing is refused.
"""

import httpx

from integrations.mcp.oauth import TOKEN_SECONDS, OAuthDiscoveryError
from llm_core.sources.mcp_sdk import USER_AGENT


def _pin(request):
    from credentials_core.private_reach import plain_http_ok
    from devtools.urlguard import UrlGuardError, resolve_and_screen

    host = request.url.host
    try:
        vetted = resolve_and_screen(host, allowlist=True)
    except UrlGuardError as exc:
        raise OAuthDiscoveryError(str(exc))  # every refusal already names the host
    # Plain http (R797) is judged on the addresses this request is pinned to, not a lookup of
    # its own: only when every one is on the operator's list and none is public.
    if request.url.scheme == 'http' and not plain_http_ok(vetted):
        raise OAuthDiscoveryError(f'{request.url} is not an https address.')
    address = vetted[0]
    request.url = request.url.copy_with(host=address)
    request.extensions['sni_hostname'] = host


def user_agent():
    """`varic/<release> (+https://varic.ai)`; the dial client's plain name while the release
    cannot be read. The protocol module sets none: every sign-in request carries this one."""
    from core.release import version_or_empty

    v = version_or_empty()
    return USER_AGENT.replace('varic', f'varic/{v}', 1) if v else USER_AGENT


def guarded(private_ok=None, transport=None):
    """An `httpx.Client` for sign-in calls. No redirect is followed: a redirect is a second
    URL nobody judged."""
    if private_ok is None:
        from devtools.local_box import on_this_computer

        private_ok = on_this_computer()
    return httpx.Client(
        headers={'User-Agent': user_agent()},
        timeout=TOKEN_SECONDS,
        follow_redirects=False,
        trust_env=private_ok,
        event_hooks={'request': [] if private_ok else [_pin]},
        transport=transport,
    )
