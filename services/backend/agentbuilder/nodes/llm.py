"""AI node impls (Level 1 — WS-B B8).

The review/LLM node — judgment as a graph node. Reuses the M3 review layer
(review.py): an injectable Reviewer turns a diff + profile instructions into a
structured result. The node is model-agnostic; production injects a
ClaudeReviewer, tests a fake. The richer Agent node (loop + tools) is a sibling
ticket that lands here behind the same pattern.
"""

from typing import Any

from agentbuilder.contracts import NodeContext, NodeSpec, Port
from agentbuilder.review import instructions_for


class ReviewNode:
    """Run the review model over a diff and emit a structured result.

    config: {diff, profile?, extra?}. outputs: {summary, findings[]} where each
    finding is {body, path, line, severity} — the dict form ProposeCommentsNode
    (and the run timeline) consume.
    """

    spec = NodeSpec(
        type='review',
        inputs=(Port('diff'),),
        outputs=(Port('summary'), Port('findings')),
    )

    def __init__(self, reviewer=None):
        self.reviewer = reviewer

    def run(self, ctx: NodeContext) -> dict[str, Any]:
        if self.reviewer is None:
            raise RuntimeError('review node needs a reviewer but none was provided')
        diff = ctx.config.get('diff', '')
        instructions = instructions_for(
            ctx.config.get('profile', 'normal'), ctx.config.get('extra', '')
        )
        result = self.reviewer.review(diff, instructions)
        return {
            'summary': result.summary,
            'findings': [
                {'body': f.body, 'path': f.path, 'line': f.line, 'severity': f.severity}
                for f in result.findings
            ],
        }
