"""CreateIssueExec — the `create_issue` workflow node: file a finding in the workspace's tracker.

Inputs (cfg, each bindable): `title`, `body` (blank = the upstream step's text), `type` (the
tracker's issue type; blank = its default), `parent` (a key to file it under, when the tracker
makes children) and `fingerprint` (what makes two findings the same one). Outputs `key`, `url`
and `created` — bind a Coding agent's `issue_key` to `{{ <node>.key }}` and its branch and pull
request carry it. A fingerprint filed before is commented on instead (`tracker_agents.file`).
ACT tier, no approval gate (`integrations/tracker.py`).
"""

from integrations.tracker import TrackerError

from .contracts import NodeSpec
from .helpers import _text_of
from .workflow.executor import NodeFailure


def _str(v) -> str:
    return v.strip() if isinstance(v, str) else ''


class CreateIssueExec:
    spec = NodeSpec(type='create_issue')

    def __init__(self, project):
        self.project = project

    def run(self, ctx):
        from devtools import tracker_agents

        cfg = ctx.config
        inp = cfg.get('input')
        body = _str(cfg.get('body')) or (_text_of(inp).strip() if inp else '')
        title = _str(cfg.get('title')) or body.split('\n', 1)[0][:200]
        if not title:
            raise NodeFailure(
                'Create ticket needs a title, or text from the step before it.', kind='agent'
            )
        try:
            out = tracker_agents.file(
                self.project, title, body, kind=_str(cfg.get('type')),
                parent_key=_str(cfg.get('parent')), fingerprint=_str(cfg.get('fingerprint')),
            )  # fmt: skip
        except TrackerError as exc:
            raise NodeFailure(str(exc), kind='infra') from exc
        ctx.emit({'kind': 'create_issue', **out})
        return out
