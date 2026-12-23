"""The SHAPE half of branch naming: what a template looks like, what git will accept, and
whether a given name is one varic could mint. AUTHORITATIVE copy.

Split out of `branch_naming.py`, which imports every name below AT THE TOP and re-exports
it, so `branch_naming.normalize_ref` / `.DEFAULT_TEMPLATE` / `.ref_shape_error` all keep
resolving exactly where their call sites already look for them. The direction is
parent-imports-leaf rather than the family's usual sibling-reaches-back, because nothing
here has a writer for a late-bound view to catch: these are frozen patterns and pure
functions over their arguments, and the leaf must not know the parent exists.

The seam is real, not a line-count trick. This module answers questions about the SHAPE of
a name — the syntax layer, needing no session, no title and no clock. `branch_naming.py`
answers what goes IN one: the type word, the slug, the id token, the fallback. The forward
half of the work-branch guard (`is_mintable_name`) belongs here because it is the same
question the renderer answers, asked backwards.

Leaf module: it imports `re` and `functools` and nothing else, because the whole point is
that it can be hand-copied to a plane that cannot import this package. The mirror is
`services/orchestrator/branch_naming/shape.py`; both are pinned by
`services/orchestrator/tests/test_branch_naming_collision.py`.
"""

import re
from functools import lru_cache

# `RunSession.base_branch` is CharField(max_length=200); the orchestrator's SQLite column is
# unbounded TEXT. A name that only overflows in cloud is a desktop-green/cloud-500
# divergence, so the narrower plane's limit is enforced at every mint, on both planes.
BRANCH_MAX_LEN = 200

# The built-in shapes, and what a blank column means. The PR title one is EXPRESSIBLE on
# purpose: a settings field whose own default cannot be written in its own language is a
# field that can only ever make things worse (designer, BRANCH_NAMING_SETTINGS_UI §12.1).
DEFAULT_TEMPLATE = 'runner/{type}/{slug}-{id}'
DEFAULT_PR_TITLE_TEMPLATE = '{type}: {title} ({ticket})'

# D2: `{name}` placeholders, literal text elsewhere. Nothing else — no conditionals, no
# filters, no defaults-with-`|`, no nesting. Every construct is a new failure mode that
# must render identically at eight mint sites across two planes; the cost is paid forever
# and the benefit is unnamed by any user.
# `{ticket}` is the workstream's ticket key from the team's tracker (`PROJ-123`), never
# Varic's own id: that one stays out of names.
TEMPLATE_VARS = ('type', 'slug', 'title', 'id', 'ticket', 'date')

# ANY `{...}` pair, not just the ones spelled in lowercase. `{Ticket}`, `{ticket-id}`,
# `{slug2}` and `{ ticket }` used to be invisible to this pattern, and therefore to BOTH of
# the things built on it: `_check_shared`, which is what tells the typist about `{tikcet}`,
# and `_fill`, which is what turns a name into a value. Invisible to both means accepted at
# save and then rendered as LITERAL TEXT into a real branch name and a real PR title —
# precisely the failure the `{tikcet}` refusal exists to prevent.
_VAR = re.compile(r'\{([^{}]*)\}')
# Anything git cannot carry inside a ref becomes a separator.
_ILLEGAL = re.compile(r'[^A-Za-z0-9/_.-]+')
# A RUN of separators — what an empty variable leaves behind. A single '-', '_' or '.' the
# user typed deliberately is theirs and survives.
_SEP_RUN = re.compile(r'[-_.]{2,}')
# (needle, the phrase that explains the refusal to a human)
_BAD_REF_CHARS = (
    (' ', 'a branch name can’t contain a space'),
    ('\t', 'a branch name can’t contain a tab'),
    ('\n', 'a branch name can’t span two lines'),
    ('..', 'a branch name can’t contain “..”'),
    ('@{', 'a branch name can’t contain “@{”'),
    ('~', 'a branch name can’t contain “~”'),
    ('^', 'a branch name can’t contain “^”'),
    (':', 'a branch name can’t contain “:”'),
    ('?', 'a branch name can’t contain “?”'),
    ('*', 'a branch name can’t contain “*”'),
    ('[', 'a branch name can’t contain “[”'),
    ('\\', 'a branch name can’t contain “\\”'),
)


def template_vars(template: str) -> list:
    """The variable names a template names, in order. `{}` reads as the empty name, which
    is not a known variable — so a stray brace pair is REFUSED at save rather than
    rendering as literal text nobody meant."""
    return _VAR.findall(template or '')


def _fill(template: str, values: dict) -> str:
    """Substitute, and never raise. `str.format` would `KeyError` on a template that
    somehow reached a mint site with an unknown variable in it — at seven of the eight
    sites there is no human to catch that, so an unknown name renders empty instead and
    the empty-collapse rule below cleans up after it."""
    return _VAR.sub(lambda m: values.get(m.group(1), ''), template or '')


_GROUP = re.compile(r'\(([^()]*)\)|\[([^\[\]]*)\]')


def _fill_tidy(template: str, values: dict) -> str:
    """`_fill`, dropping a bracket pair of the TEMPLATE's whose variables all came out empty
    (`({ticket})` with no key). Brackets inside a value stay: `negate()` in a title is the
    title's own text (seen live 2026-12-15, a PR titled "negate in negate.py")."""

    def group(m):
        inner = m.group(1) if m.group(1) is not None else m.group(2)
        said = _VAR.sub(lambda v: values.get(v.group(1), ''), inner)
        return '' if _VAR.search(inner) and not said.strip() else m.group(0)

    return _fill(_GROUP.sub(group, template or ''), values)


def _with_id(template: str) -> str:
    """Property 1: a template that does not place the id token gets it appended."""
    return template if '{id}' in template else f'{template}-{{id}}'


def normalize_ref(name: str) -> str:
    """A rendered template → a legal git ref fragment. THE deterministic empty-collapse
    rule (D2), applied identically at every mint site so none of them special-cases the
    variables it happens to leave empty:

    illegal characters become '-', runs of separators collapse to one '-', each
    '/'-segment loses its leading/trailing separators and any `.lock` suffix, and empty
    segments are dropped. `{ticket}/{slug}-{id}` with no ticket is `checkout-s58`, not
    `/checkout-s58` (which git refuses outright).
    """
    segments = []
    for seg in _ILLEGAL.sub('-', name or '').split('/'):
        seg = _SEP_RUN.sub('-', seg).strip('-_.')
        while seg.endswith('.lock'):
            seg = seg[:-5].rstrip('-_.')
        if seg:
            segments.append(seg)
    return '/'.join(segments)


def ref_shape_error(name: str):
    """Why git would refuse this branch name, as a phrase that finishes "Git won't accept
    <name> — …", or None when it is fine.

    ONE function for the two places a name is checked: the sample a `branch_template`
    renders, and the branch a USER picked for a stream (`_normalize_work_branch` and its
    `streams_policy` mirror). D4 — the user-owned path was missing the `.lock` suffix, the
    trailing '.' and the leading '-', each of which is a `git worktree add` that dies after
    the run has been claimed rather than a refusal the user can act on.
    """
    if not name:
        return 'a branch name can’t be empty'
    if len(name) > BRANCH_MAX_LEN:
        return f'a branch name has to stay under {BRANCH_MAX_LEN} characters (this is {len(name)})'
    for needle, why in _BAD_REF_CHARS:
        if needle in name:
            return why
    if name.startswith('-'):
        return 'a branch name can’t start with “-”'
    if name.endswith('.'):
        return 'a branch name can’t end with “.”'
    for seg in name.split('/'):
        if not seg:
            return 'a branch name can’t have an empty part'
        if seg.startswith('.'):
            return 'a branch part can’t start with “.”'
        if seg.endswith('.lock'):
            return 'a branch part can’t end in “.lock”'
    return None


def ref_refusal(name: str, why: str) -> str:
    """The whole sentence a human reads. One composition so the template preview and the
    user-picked-branch 422 never word the same refusal two ways."""
    return f'Git won’t accept “{name}” — {why}.'


# ── The FORWARD half of the work-branch collision guard ──────────────────────
#
# The `runner/` prefix refusal that FB-5 Phase 3 D4 replaced blocked the whole NAMESPACE,
# names varic had not minted yet included. The lookup that replaced it asks the database,
# which only knows rows that ALREADY EXIST — so a user could nominate `runner/feat/
# rebrand-s2` a moment before varic minted exactly that name for the next stream, and both
# requests would succeed. The second stream is varic-owned, so `attach.py` runs
# `git worktree add -B` and force-moves the ref the first has been committing to, on a
# throwaway clone with no reachable reflog; the runner then dedupes
# the pull request by bare name and land the second's work in the first's PR. The name is
# entirely predictable: `branch_template` is a visible setting and `s<id>` is sequential.
#
# So the namespace question is asked of the TEMPLATE instead of the table: could this
# project's own naming ever RENDER this name? That is what the prefix test was always
# approximating, and unlike a prefix it moves with the setting.

# A sentinel per variable, made only of characters `normalize_ref` never touches (it
# rewrites illegal characters, collapses separator runs and strips segment edges — all of
# which leave `[A-Za-z0-9]` alone). Rendering a template with these and normalising the
# result gives its fixed skeleton AFTER normalisation, which is the only version a stored
# branch name can ever be compared against.
_SLOT_SENTINEL = {v: f'VARIC{v.upper()}SLOT' for v in TEMPLATE_VARS}
_SENTINEL_VAR = {s: v for v, s in _SLOT_SENTINEL.items()}
_SENTINEL_SPLIT = re.compile('(' + '|'.join(re.escape(s) for s in _SLOT_SENTINEL.values()) + ')')

# What each variable can ACTUALLY render to.
#
# `{type}`, `{date}` and `{id}` are EXACT, because they are varic's own: `naming_type`
# returns one of two words, a date is a date, and the id token comes from a closed set of
# shapes the mint sites produce — `s<session>` (streams), `r<session>` (the General lane),
# `j<job>` (the runner's per-job branch and the PR title rendered to match it) and
# `wf<run>-<seq>` (a workflow launch_run node), optionally carrying the `-2`…`-99` suffix
# `branch_naming._free` adds when a name is taken. Matching the real grammar rather than
# "some token" is what keeps a project whose template is `{type}/{slug}` from being refused
# `feat/my-branch`: varic can never mint that name, and a guard that claims otherwise takes
# a namespace it was not given. A NINTH id shape has to be added here — every existing one
# is pinned against this pattern by `test_branch_naming_collision`.
#
# `{slug}`, `{title}` and `{ticket}` are user content and stay generous within what a git
# ref may hold: there a false refusal costs a 422 the user can act on, and a false accept
# costs somebody their commits.
_SLOT_PATTERN = {
    'type': '(?:feat|fix)',
    'date': r'\d{4}-\d{2}-\d{2}',
    'id': r'(?:[srj]\d+|wf\d+-\d+)(?:-\d{1,2})?',
    'slug': '[A-Za-z0-9][A-Za-z0-9._-]*',
    'title': '[A-Za-z0-9][A-Za-z0-9._-]*',
    'ticket': r'[A-Za-z][A-Za-z0-9_]*-\d+',
}

# The variables that can render EMPTY, which is what makes ONE template several shapes:
# `{ticket}/{slug}-{id}` renders `ENG-1/checkout-s58` AND `checkout-s58`. Same tuple as
# `branch_naming.BRANCH_CONTENT_VARS`, restated here because this module must not import
# the parent — and pinned equal to it by the collision suite.
_EMPTIABLE = ('slug', 'title', 'ticket')


def _skeleton(template: str, blank: frozenset):
    """The compiled shape `template` renders when every variable in `blank` comes out
    empty, or None when it renders nothing at all."""
    values = {v: ('' if v in blank else _SLOT_SENTINEL[v]) for v in TEMPLATE_VARS}
    rendered = normalize_ref(_fill(template, values))
    if not rendered:
        return None
    parts = []
    for piece in _SENTINEL_SPLIT.split(rendered):
        if piece in _SENTINEL_VAR:
            parts.append(_SLOT_PATTERN[_SENTINEL_VAR[piece]])
        elif piece:
            parts.append(re.escape(piece))
    # The collision suffix is optional on the WHOLE name, not just where `{id}` sits.
    # `_free` appends `-2`…`-99` to the END of the rendered name, which lands inside the
    # `{id}` slot's own pattern only when `{id}` happens to be last. A template ending in
    # `{type}` or in literal text (`{id}-{type}` -> `s58-feat-2`, `{slug}-{id}-work` ->
    # `…-work-2`) put the suffix somewhere no slot pattern could match, so the forward guard
    # went blind to exactly the names the mint produces under contention.
    return re.compile('^' + ''.join(parts) + r'(?:-\d{1,2})?$')


@lru_cache(maxsize=64)
def _skeletons(template: str) -> tuple:
    """Every shape one template can render. Cached because a project has one template and
    this is asked once per stream creation; the key is the template string itself."""
    tpl = _with_id((template or '').strip() or DEFAULT_TEMPLATE)
    named = [v for v in _EMPTIABLE if v in set(template_vars(tpl))]
    out = []
    for mask in range(1 << len(named)):
        blank = frozenset(named[i] for i in range(len(named)) if mask >> i & 1)
        if named and len(blank) == len(named):
            # Every content variable empty means the template said nothing about this
            # session, and the mint returns the SITE'S fallback instead of a render. That
            # name is not this template's shape, and it is guarded at the mint, not here.
            continue
        # A workstream's ticket key takes the place of `{id}` (`branch_naming.mint_branch`).
        keyed = 'ticket' in named and 'ticket' not in blank
        for b in (blank, blank | {'id'}) if keyed else (blank,):
            shape = _skeleton(tpl, b)
            if shape is not None:
                out.append(shape)
    return tuple(out)


def is_mintable_name(name: str, template: str = '') -> bool:
    """Could varic ever mint `name` for a project whose `branch_template` is `template`?

    The forward half of the work-branch collision guard: `_normalize_work_branch` refuses a
    user-nominated branch that varic has ALREADY minted (a lookup, which sees the past) or
    COULD mint (this, which sees the future). Matched on the template's fixed skeleton and
    never on a specific id, because the whole hazard is that `s<id>` is sequential and
    therefore guessable.

    DEFAULT_TEMPLATE is always checked as well as the project's own: `mint_branch` falls
    back to it when the project's template renders the stream's own target branch, so
    `runner/feat/…` stays varic's whatever the project has since moved to.
    """
    if not name:
        return False
    for tpl in {(template or '').strip(), ''}:
        for shape in _skeletons(tpl):
            if shape.match(name):
                return True
    return False


def without_key(text: str, key: str) -> str:
    """`text` without the ticket key it names (`GH-12: fix x` → `fix x`), for a slug whose branch
    already carries `{ticket}`: seen live 2026-12-15, `fix/GH-12-gh-12-fix-reverse`."""
    if not key:
        return text
    found = rf'[\[(]?(?<![A-Za-z0-9]){re.escape(key)}(?!\d)[\])]?:?'
    return re.sub(found, ' ', text, flags=re.IGNORECASE).strip()


_TYPED = re.compile(r'(feat|fix)(\([^)]*\))?!?:\s+(?=\S)', re.IGNORECASE)


def typed(template: str, title: str) -> tuple[str, str]:
    """(the type `title` opens with, the title without it) when `template` writes `{type}`
    itself, so a name is never given its type twice; else ('', title)."""
    said = _TYPED.match(title) if '{type}' in template else None
    return (said.group(1).lower(), title[said.end() :]) if said else ('', title)
