"""The head of a commit message varic writes: the workspace's `commit_template`, rendered.

The subject is implied and follows the head (`<head> <subject>`). '' renders `{ticket}:`, the
workstream's ticket key — and with no key, no head: just the subject. Rendered HERE at
claim and shipped as finished strings (`commit_prefix` on the claim), for the reason
`_claimed_pr_title` is: the runner never learns a template language. Django-free at import,
like `branch_naming`: the preview twins load it without a settings module.
"""

import re

from .branch_naming import InvalidTemplateError, _check_shared, _first_line, _values
from .branch_naming_shape import _fill, template_vars

COMMIT_VARS = ('ticket', 'type')
DEFAULT_TEMPLATE = '{ticket}:'
HEAD_MAX_LEN = 120


def validate_commit_template(template: str, field: str = 'commit_template') -> str:
    t = _check_shared(template, field)
    for name in template_vars(t):
        if name not in COMMIT_VARS:
            raise InvalidTemplateError(
                f'{{{name}}} isn’t available in a commit message. You can use {{ticket}} '
                'and {type}; the summary follows on its own.',
                field,
            )
    return t


def render_head(template: str, title: str, issue: str = '') -> str:
    """The head, `{ticket}:` unless the template says otherwise; '' when it renders to nothing
    (no key), and the commit is just its subject. An empty variable leaves no stray brackets
    or leading `: `."""
    values = _values(_first_line(title), '', None, issue)
    text = re.sub(r'\(\s*\)|\[\s*\]', '', _fill(template or DEFAULT_TEMPLATE, values))
    text = re.sub(r'\s+', ' ', text).strip().lstrip(':-| ')
    if not text.strip(':-| '):
        return ''
    return text[:HEAD_MAX_LEN].strip()


def claim_prefixes(project, tickets) -> dict:
    """`commit_prefix` on the claim: Varic ticket id → head, for each one that has a head.
    Absent = the runner writes the subject alone."""
    from . import api, issue_keys

    template = issue_keys.naming(project).commit_template
    heads = {
        t.id: render_head(template, api._ticket_title(t), issue_keys.key_of(t.stream))
        for t in tickets
    }
    return {tid: head for tid, head in heads.items() if head}
