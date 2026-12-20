"""What Varic writes into a pull request's conversation, and as whom.

`Workspace.github_identity` decides, for every project in the workspace. Comments, replies and
comment-only reviews post as Varic's GitHub App, else from the connected account with the
reason in `note`. A verdict (approve, request changes) is a person's and always the connected
account's: otherwise anyone could have Varic approve their own pull request.
"""

from devtools import varic_github

from .integrations.github import GitHubClient, GitHubConnector, GitHubError

IDENTITY_CONNECTION = "this project's GitHub connection"
IDENTITY_VARIC = 'Varic'
LEAD = 'Posted from the connected account.'
REFUSED = 'GitHub didn’t let Varic post here.'

#: GitHub turned the poster away and nothing was written. Any other failure is about what was
#: sent, or may have landed, so it is never sent a second time.
_TURNED_AWAY = (401, 403, 404)


def _is_verdict(action_id, params) -> bool:
    return action_id == 'post_review' and params.get('event', 'COMMENT') != 'COMMENT'


class VoiceConnector(GitHubConnector):
    """The connected account's connector, which speaks as Varic where it can. `posted_as` and
    `note` describe the last post."""

    def __init__(self, client, project):
        super().__init__(client)
        self.project = project
        self.posted_as, self.note = IDENTITY_CONNECTION, ''
        self._speakers = {}  # repository -> (Varic's connector or None, why not)

    def execute_action(self, action_id, params, connection=None):
        repo = params.get('repo') or ''
        self.posted_as, self.note = IDENTITY_CONNECTION, ''
        if varic_github.acts(self.project) and not _is_verdict(action_id, params):
            varic, why_not = self._speaker(repo)
            if varic is not None:
                try:
                    posted = varic.execute_action(action_id, params)
                    self.posted_as = IDENTITY_VARIC
                    return posted
                except GitHubError as exc:
                    if exc.status not in _TURNED_AWAY:
                        raise
                    why_not = REFUSED
                    self._speakers[repo] = (None, why_not)
            self.note = f'{LEAD} {why_not}'
        return super().execute_action(action_id, params)

    def _speaker(self, repo):
        if repo not in self._speakers:
            try:
                token = varic_github.token_for(self.project, repo)
                self._speakers[repo] = (GitHubConnector(GitHubClient(token)), '')
            except varic_github.Unavailable as exc:
                self._speakers[repo] = (None, exc.said)
        return self._speakers[repo]


def byline(connector) -> dict:
    """The `posted_as` of a step's outputs, and why it is not Varic when it should be."""
    note = getattr(connector, 'note', '')
    return {
        'posted_as': getattr(connector, 'posted_as', IDENTITY_CONNECTION),
        **({'posted_as_note': note} if note else {}),
    }
