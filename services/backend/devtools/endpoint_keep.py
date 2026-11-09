"""A blank key on the SAME server leaves its stored key alone: clearing is Disconnect, its own
gesture. So re-connecting a server (a wizard, Change) tests and saves it with the key it already
has, and never wipes the key or the other models' Test results kept under it. "Same" is
`urlguard.same_server`: one rule for the key and the results kept under it.
"""

from credentials_core.urlguard import same_server


def kept_key(saved: dict, base_url, token) -> str:
    """The key to test and save with: the one typed, else -- same server -- the one stored."""
    if token or not isinstance(saved, dict) or not same_server(saved.get('base_url'), base_url):
        return token or ''
    return str(saved.get('auth_token') or '')
