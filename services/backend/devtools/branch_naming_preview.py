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
# planes. Deliberately not the project's newest real stream: a real one hides the empty
# `{ticket}` case, changes under the user between visits, and gives a brand-new project no
# preview at all (designer, §6.2).
SAMPLE_TITLE = 'Checkout redesign'
SAMPLE_TICKET = 'ge-014'
SAMPLE_ID_TOKEN = 's58'

# What the settings pane tells a human each variable means. Served rather than hardcoded in
# TS so shipping a sixth variable stays a backend-only change.
VARIABLE_HELP = {
    'type': ('feat, or fix for a bug', False),
    'slug': ('the workstream name, hyphenated', True),
    'title': ('the workstream name as written', True),
    'id': ('the run’s unique id', False),
    'ticket': ('the first ticket’s id', True),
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
            'rendered_no_ticket': None,
            'falls_back_to_default': False,
            'detail': str(exc),
        }
    tpl = (template or '').strip() or DEFAULT_TEMPLATE
    args = (SAMPLE_TITLE, SAMPLE_ID_TOKEN, '', tpl)
    rendered = mint_branch(*args, ticket=SAMPLE_TICKET, today=today)
    bare = mint_branch(*args, ticket='', today=today)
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
        # The case that actually surprises people — a stream is created before its tickets.
        # Null when it renders the same, because an identical second line teaches nothing.
        'rendered_no_ticket': bare if bare != rendered else None,
        # Whether THIS TEMPLATE can fall back — asked of a session with nothing to say (no
        # name, no ticket), not of the sample, which always has both. Not an error: D2 says
        # a mint never rejects a template for saying nothing, so neither does a save. The
        # pane shows it as a muted note that varic will use its own name in that case.
        'falls_back_to_default': not _render_branch(_with_id(tpl), '', SAMPLE_ID_TOKEN, '', today),
        'detail': None,
    }


def naming_preview(branch_template: str = '', pr_title_template: str = '', today=None) -> dict:
    """The server-rendered dry-run behind Settings › Naming, identical on both planes.

    The pane hardcodes no template, no variable list and no default — it asks. A preview
    that disagrees with the mint would be worse than no preview at all, and this repo
    already pays for two mirrored planes without adding a browser-side third.
    """
    day = today or datetime.now(UTC).date()
    try:
        pr_ok = validate_pr_title_template(pr_title_template)
        pr = {
            'valid': True,
            'rendered': render_pr_title(
                SAMPLE_TITLE,
                SAMPLE_ID_TOKEN,
                pr_ok or DEFAULT_PR_TITLE_TEMPLATE,
                ticket=SAMPLE_TICKET,
                today=day,
            ),
            'detail': None,
        }
    except InvalidTemplateError as exc:
        pr = {'valid': False, 'rendered': '', 'detail': str(exc)}
    return {
        'sample': {
            'title': SAMPLE_TITLE,
            'ticket': SAMPLE_TICKET,
            'id_token': SAMPLE_ID_TOKEN,
            'date': day.isoformat(),
        },
        'defaults': {'branch': DEFAULT_TEMPLATE, 'pr_title': DEFAULT_PR_TITLE_TEMPLATE},
        'variables': [
            {
                'token': f'{{{name}}}',
                'meaning': VARIABLE_HELP[name][0],
                'can_be_empty': VARIABLE_HELP[name][1],
                'in_branch': name not in PR_TITLE_ONLY_VARS,
                'in_pr_title': True,
            }
            for name in TEMPLATE_VARS
        ],
        'branch': _preview_branch(branch_template, day),
        'pr_title': pr,
    }
