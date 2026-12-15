"""What Settings › Naming shows a human about `branch_naming`.

`branch_naming.py`'s flat sibling, split off it for the reason the rulebook gives: one file
over the 500-line ceiling fails the gate, and the seam is a real one rather than a line
count. Everything a MINT site needs is in the leaf; everything only the settings pane needs
— the fixed sample, the human wording for each variable, the dry-run response — is here,
and the dependency runs one way (this imports the leaf; the leaf never imports this), so
there is no cycle and no `*_ns` view to thread.

The pane hardcodes no template, no variable list and no default — it asks this endpoint.
A preview that disagreed with the mint would be worse than no preview at all, and this repo
already pays for two mirrored planes without adding a browser-side third.

Mirror: `services/orchestrator/branch_naming/preview.py`. Pinned together with the leaf by
`services/orchestrator/tests/test_branch_naming_twins.py`.
"""

from datetime import UTC, datetime

from .branch_naming import (
    DEFAULT_PR_TITLE_TEMPLATE,
    DEFAULT_TEMPLATE,
    PR_TITLE_ONLY_VARS,
    TEMPLATE_VARS,
    InvalidTemplateError,
    _render_branch,
    _with_id,
    mint_branch,
    render_pr_title,
    validate_branch_template,
    validate_pr_title_template,
)

# One fixed sample for the settings preview, owned by the server and identical on both
# planes. Deliberately not the project's newest real stream: a real one changes under the
# user between visits and gives a brand-new project no preview at all (designer, §6.2).
SAMPLE_TITLE = 'Checkout redesign'
SAMPLE_ID_TOKEN = 's58'
SAMPLE_ISSUE = 'PROJ-123'

# What the settings pane tells a human each variable means. Served rather than hardcoded in
# TS so shipping a sixth variable stays a backend-only change.
VARIABLE_HELP = {
    'type': ('feat, or fix for a bug', False),
    'slug': ('the workstream name, hyphenated', True),
    'title': ('the workstream name as written', True),
    'id': ('the run’s unique id', False),
    'ticket': ('the workstream’s ticket key, if it has one — it takes the place of {id}', True),
    'date': ('today’s date, UTC', False),
}


def _preview_branch(template: str, today) -> dict:
    """One field of the settings dry-run. Everything the pane needs to paint the result
    WITHOUT reimplementing any of the above in TypeScript — a third copy of these rules is
    the one this repo can still avoid for free."""
    try:
        validate_branch_template(template)
    except InvalidTemplateError as exc:
        return {
            'valid': False,
            'rendered': '',
            'id_auto_appended': False,
            'id_start': None,
            'rendered_with_issue': None,
            'falls_back_to_default': False,
            'detail': str(exc),
        }
    tpl = (template or '').strip() or DEFAULT_TEMPLATE
    args = (SAMPLE_TITLE, SAMPLE_ID_TOKEN, '', tpl)
    rendered = mint_branch(*args, today=today)
    appended = '{id}' not in tpl
    return {
        'valid': True,
        'rendered': rendered,
        'id_auto_appended': appended,
        # Where the appended fragment starts, computed rather than string-searched: the
        # token can legitimately appear inside the user's own text, and a pane that paints
        # the wrong span is worse than one that paints none.
        'id_start': (
            len(rendered) - len(SAMPLE_ID_TOKEN)
            if appended and rendered.endswith(SAMPLE_ID_TOKEN)
            else None
        ),
        # The same sample with a ticket key, when the template places `{ticket}`; null when
        # it does not, because the name comes out the same either way.
        'rendered_with_issue': (
            mint_branch(*args, today=today, issue=SAMPLE_ISSUE) if '{ticket}' in tpl else None
        ),
        # Whether THIS TEMPLATE can fall back — asked of a session with nothing to say (no
        # name, no ticket), not of the sample, which always has both. Not an error: D2 says
        # a mint never rejects a template for saying nothing, so neither does a save. The
        # pane shows it as a muted note that varic will use its own name in that case.
        'falls_back_to_default': not _render_branch(_with_id(tpl), '', SAMPLE_ID_TOKEN, today),
        'detail': None,
    }


def _preview_commit(template: str) -> dict:
    """A whole sample commit message: the head, then the summary it always ends with."""
    from .commit_naming import DEFAULT_TEMPLATE as DEFAULT_COMMIT
    from .commit_naming import render_head, validate_commit_template

    try:
        tpl = validate_commit_template(template)
    except InvalidTemplateError as exc:
        return {'valid': False, 'rendered': '', 'rendered_with_issue': None, 'detail': str(exc)}
    head = render_head(tpl, SAMPLE_TITLE)
    keyed = render_head(tpl, SAMPLE_TITLE, SAMPLE_ISSUE)
    return {
        'valid': True,
        'rendered': f'{head} {SAMPLE_TITLE}'.strip(),
        'rendered_with_issue': (
            f'{keyed} {SAMPLE_TITLE}'.strip() if '{ticket}' in (tpl or DEFAULT_COMMIT) else None
        ),
        'detail': None,
    }


def naming_preview(
    branch_template: str = '', pr_title_template: str = '', today=None, commit_template: str = ''
) -> dict:
    """The server-rendered dry-run behind Settings › Naming, identical on both planes.

    The pane hardcodes no template, no variable list and no default — it asks. A preview
    that disagrees with the mint would be worse than no preview at all, and this repo
    already pays for two mirrored planes without adding a browser-side third.
    """
    from .commit_naming import DEFAULT_TEMPLATE as DEFAULT_COMMIT

    day = today or datetime.now(UTC).date()
    try:
        tpl = validate_pr_title_template(pr_title_template) or DEFAULT_PR_TITLE_TEMPLATE
        args = (SAMPLE_TITLE, SAMPLE_ID_TOKEN, tpl)
        pr = {
            'valid': True,
            'rendered': render_pr_title(*args, today=day),
            'rendered_with_issue': (
                render_pr_title(*args, today=day, issue=SAMPLE_ISSUE) if '{ticket}' in tpl else None
            ),
            'detail': None,
        }
    except InvalidTemplateError as exc:
        pr = {'valid': False, 'rendered': '', 'rendered_with_issue': None, 'detail': str(exc)}
    return {
        'sample': {
            'title': SAMPLE_TITLE,
            'id_token': SAMPLE_ID_TOKEN,
            'issue': SAMPLE_ISSUE,
            'date': day.isoformat(),
        },
        'defaults': {
            'branch': DEFAULT_TEMPLATE,
            'pr_title': DEFAULT_PR_TITLE_TEMPLATE,
            'commit': DEFAULT_COMMIT,
        },
        'variables': [
            {
                'token': f'{{{name}}}',
                'meaning': VARIABLE_HELP[name][0],
                'can_be_empty': VARIABLE_HELP[name][1],
                'in_branch': name not in PR_TITLE_ONLY_VARS,
                'in_pr_title': True,
                'in_commit': name in ('ticket', 'type'),
            }
            for name in TEMPLATE_VARS
        ],
        'branch': _preview_branch(branch_template, day),
        'pr_title': pr,
        'commit': _preview_commit(commit_template),
    }
