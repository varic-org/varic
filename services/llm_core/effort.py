"""Thinking effort, chosen once PER SURFACE and held stable (docs/private/ENDPOINT_PLAN.md §3b).

Two defaults on the owned HTTP loop were never decisions (ledger D9, D10): no thinking
configuration was sent to Claude at all, so every surface ran at Claude's default (`high`),
tool steps that have nothing to deliberate about `read_file` included; and OpenAI's tool-free
completion sent no effort either. The user's own effort dial on chat (FB-19) reached the CLI
runtimes and was dropped on this loop.

PER SURFACE, NEVER PER REQUEST: the effort is rendered into the prompt, so changing it
between requests invalidates the prompt cache the workflow loop ships (#696). A surface picks
its level once; chat carries the level the user chose for the conversation, which is stable
for the same reason.

RENDERED PER VENDOR, from what the CATALOG says the model accepts — never a version parse:
`reasoning_levels` is the ladder the model's runtime flag takes, and a level that is not on
it is not sent (aider's `accepts_settings` shape, plan §8.7). A connected server gets nothing
on this wire (plan §3b — the second wire probes for what it accepts).
"""

from .catalog import model_catalog_gen as _catalog

#: The level each surface runs at — a tuple is a preference order, the first one the model
#: takes wins. `chat` is absent on purpose: chat carries the level the person chose for the
#: conversation, or nothing (the model's own default — `high` on Claude, `medium` on GPT per
#: the catalog).
SURFACE_EFFORT = {
    'extract': 'low',  # structured extraction, no deliberation
    'agent': 'low',  # a workflow step: the shape is the work; nothing to deliberate about a tool
    # One label in 16 tokens: a reasoning model's default effort spends them all on thinking
    # and answers nothing, so classify runs at the bottom of the model's ladder.
    'classify': ('none', 'low'),
}


def for_surface(surface, model):
    """The effort a surface sends for `model`, or '' (send nothing)."""
    wanted = SURFACE_EFFORT.get(surface, '')
    for level in (wanted,) if isinstance(wanted, str) else wanted:
        if picked := for_model(model, level):
            return picked
    return ''


def for_model(model, wanted):
    """`wanted` if this model's catalog ladder has it, else '' — a level the model's flag
    does not accept is not sent, rather than 400-ing every call on a stranger's row."""
    wanted = str(wanted or '').strip()
    if not wanted:
        return ''
    if str(model or '') not in _catalog.MODEL_IDS:
        # A connected server's model has no catalog row and no ladder here: what it accepts
        # is the connect's finding (`compat.accepts`), and the endpoint module renders only
        # what that finding allows. The surface's intent passes through untouched.
        return wanted
    return wanted if wanted in _catalog.reasoning_levels(model) else ''
