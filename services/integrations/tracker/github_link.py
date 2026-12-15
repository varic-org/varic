"""GitHub's REST API with the workspace's existing GitHub connection — no new sign-in."""

import httpx

from .base import TrackerError

API = 'https://api.github.com'
TIMEOUT = 15.0


class GithubLink:
    def __init__(
        self, token: str, repo: str, http: httpx.Client | None = None, timeout: float = TIMEOUT
    ):
        self.repo = repo
        self._http = http or httpx.Client(timeout=timeout)
        self._headers = {
            'Authorization': f'Bearer {token}',
            'Accept': 'application/vnd.github+json',
            'X-GitHub-Api-Version': '2022-11-28',
        }

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._http.close()
        return False

    def rest(self, method: str, path: str, body: dict | None = None) -> dict:
        try:
            r = self._http.request(method, f'{API}{path}', headers=self._headers, json=body)
        except httpx.HTTPError as exc:
            raise TrackerError(f'GitHub could not be reached ({type(exc).__name__}).') from None
        if r.status_code >= 400:
            said = (
                r.json() if r.headers.get('content-type', '').startswith('application/json') else {}
            )
            raise TrackerError(
                f'GitHub said {r.status_code}: {said.get("message") or r.reason_phrase}.'
            )
        return r.json() if r.content else {}
