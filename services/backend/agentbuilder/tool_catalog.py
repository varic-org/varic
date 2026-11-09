"""What a workflow step may be allowed to do — the catalog half of WORKFLOW_PRIMITIVES_PLAN P1.

A step used to be able to *think* and nothing else. Anything it needed to DO had to arrive
as a node type someone hardcoded: `Fetch PR diff`, `Read repo file`, `Post review comments`,
`Query database`... eight of them, all the same shape — a step that performs one fixed
action. GitHub grew six. Sentry and AWS would grow six each.

Tools invert that. A step selects capabilities the way it already selects skills, and a new
integration adds ROWS HERE rather than a node type to the palette. It is also the shape the
multi-MCP case needs: an MCP server is a tool source, and a step with three of them attached
choosing between them is reached by configuration, not by a rewrite.

THIS FILE IS BYTE-PINNED ACROSS BOTH PLANES, like `shapes.py`. A tool the two planes
describe differently is worse than a tool only one of them has: the canvas would offer it
either way, and the graph would mean two things.

## Bands

Tools are grouped by what they can do to the world, and the band is what the canvas shows:

- `read`   — observe something. Cannot change anything, anywhere.
- `ask`    — call out and read a reply back (an HTTP GET, an MCP server's read tools).
- `change` — write a file, run a command, post. Anything with a consequence.

A step's default is NO tools. `change` is marked on the canvas, so which steps can touch
the world is legible without opening any of them.

## Why `ask` and `change` are empty today

Not an oversight, and not "coming soon" — starting with read-only is the design arguing for
itself. A capability is added here only when BOTH engines can honour it with the SAME
meaning. `search_code` is the instructive near-miss: on the desktop plane it greps a working
tree; on cloud there is no checkout, so it would have to be GitHub's code-search API, which
has different matching, different limits and different results. That is two tools wearing
one name, which is precisely the drift this file is pinned to prevent. It is a declared gap,
not a shipped feature.

`list_files` is the case that PASSES that test, and it is worth saying why, because it sits
one inch from the near-miss. Enumerating a tree is not matching: a checkout walk and
GitHub's `git/trees` both answer "which paths exist" — the same question with the same
answer — and the one place they could differ, how much they will return before giving up,
is DISCLOSED in the result on both planes instead of being papered over. The bodies differ;
the question, the arguments and the shape of the answer do not.
"""

from __future__ import annotations

BANDS = ('read', 'ask', 'change')

#: How many tool calls ONE step may make. Pinned HERE rather than in each engine: two
#: planes disagreeing about the ceiling means the same graph reads a different number of
#: files depending on where it runs, and the step's own summary of what it managed to read
#: would be true on one plane and wrong on the other.
MAX_TOOL_CALLS_PER_STEP = 12

#: id -> what it is. `id` is what a node stores in `cfg.tools`; everything else is display.
TOOLS = [
    {
        'id': 'read_file',
        'band': 'read',
        'label': 'Read a file',
        'summary': "Read one file from the project's repository, by path.",
        # The INTERFACE is pinned, not only the name. Without this the byte-pin catches a
        # tool present on one plane and absent on the other, but NOT the worse case: both
        # planes shipping `read_file` with different argument names. That is two tools
        # wearing one name — precisely the drift this file exists to prevent — and it would
        # surface as a model whose calls work in the desktop app and silently error in the
        # cloud. `path` is repo-relative; neither plane accepts an absolute path or `..`.
        'input_schema': {
            'type': 'object',
            'properties': {
                'path': {'type': 'string', 'description': 'Repo-relative path, e.g. src/app.py'}
            },
            'required': ['path'],
        },
    },
    {
        'id': 'list_files',
        'band': 'read',
        'label': 'List the repository',
        # WHY THIS ROW EXISTS, in one measured sentence: with `read_file` as the only tool,
        # a step asked what a service does had to INVENT exact repo-relative paths against
        # a repo it had never seen. On checkout-sim it guessed every directory right and
        # every filename wrong, spent its whole budget on 404s, and answered out of
        # README.md — while telling the reader its source paths "returned 404", which reads
        # as "the code is not there" rather than "I never found it".
        'summary': (
            'List what is actually in the project repository. Call this BEFORE read_file '
            'whenever you do not already know the exact path — a guessed path costs a tool '
            'call and tells you nothing. Omit `path` for the top of the repository, or pass '
            'a folder to list inside it. A row ending in / is a folder: pass it back as '
            '`path` to open it.'
        ),
        # `path` is OPTIONAL here and required on `read_file`, which is the whole point:
        # the first call a step makes must not need knowledge it does not have yet.
        # Repo-relative, like `read_file`; neither plane accepts an absolute path or `..`.
        'input_schema': {
            'type': 'object',
            'properties': {
                'path': {
                    'type': 'string',
                    'description': 'Repo-relative folder, e.g. services. '
                    'Omit it to list from the top of the repository.',
                }
            },
            'required': [],
        },
    },
]

_BY_ID = {t['id']: t for t in TOOLS}


def known(tool_ids) -> list:
    """The selected ids that this build actually has, in catalog order.

    Unknown ids are DROPPED rather than failing the step: a graph authored against a newer
    build (or a tool later withdrawn) must still run the rest of its steps. What must never
    happen is an unknown id being treated as permission for anything.
    """
    ids = set(tool_ids or [])
    return [t['id'] for t in TOOLS if t['id'] in ids]


def band_of(tool_id: str) -> str:
    return (_BY_ID.get(tool_id) or {}).get('band', '')


def has_change(tool_ids) -> bool:
    """Whether a selection can touch the world — what the canvas marks."""
    return any(band_of(t) == 'change' for t in known(tool_ids))
