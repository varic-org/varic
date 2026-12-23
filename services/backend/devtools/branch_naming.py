"""How varic names the branches it mints.

The minted default is readable (`runner/feat/checkout-redesign-s58` for a workstream), and it
is a DEFAULT: a workspace states its own `branch_template` / `pr_title_template` once and
every mint site honours it.

Four properties are load-bearing, in this order:

1. **The id token is MANDATORY, whatever the user wrote.** Two workstreams landing on one
   name is silent commit loss plus two unrelated changes adopting each other's pull request
   (it is found by bare branch name). So a template that omits `{id}` gets it APPENDED: the
   user may move the token, never remove it.

2. **An empty template renders the built-in shape.** `mint_branch` with no template and
   `DEFAULT_PR_TITLE_TEMPLATE` are both pinned by tests.

3. **A naming title that says nothing falls back to the caller's `fallback`.** Blank,
   emoji-only and non-latin titles all collapse to '': when every content variable the
   template names is empty, the fallback is the name.

4. **The rendered name is always a legal git ref.** An illegal character in a user's literal
   text is MADE legal here rather than raised. `validate_branch_template` is where the typist
   gets told, at save time.

This module holds what goes IN a name: the type word, the slug, the id token, the fallback.
Its leaf `branch_naming_shape.py` holds the name's SHAPE (the template grammar, what git will
accept, and whether a name is one varic could mint) and is imported at the top and
RE-EXPORTED, so every call site reads `branch_naming.<name>`.
"""

import difflib
import re
from datetime import UTC, datetime

# The SHAPE layer, imported by value and RE-EXPORTED: every call site that reads
# `branch_naming.normalize_ref` / `.DEFAULT_TEMPLATE` / `.ref_shape_error` keeps resolving
# here, which is what makes the split a move rather than a rewiring. Straight `import`
# rather than a late-bound view because none of these names has a writer for a view to
# catch — frozen patterns and pure functions, patched by nothing in the tree.
from .branch_naming_shape import (  # noqa: F401
    _VAR,
    BRANCH_MAX_LEN,
    DEFAULT_PR_TITLE_TEMPLATE,
    DEFAULT_TEMPLATE,
    TEMPLATE_VARS,
    _fill,
    _fill_tidy,
    _with_id,
    is_mintable_name,
    normalize_ref,
    ref_refusal,
    ref_shape_error,
    template_vars,
    typed,
    without_key,
)

# Long enough to read, short enough that the rendered name stays comfortably inside the
# 200-char Postgres column.
SLUG_MAX_LEN = 40

# `Workspace.branch_template` / `pr_title_template` are CharField(max_length=200); the
# orchestrator stores them in a JSON registry with no width at all. Same reason as above:
# a template only the desktop can hold is a setting that silently exists on one plane.
TEMPLATE_MAX_LEN = 200

# `gh pr create` refuses a title longer than this. A refused create leaves the branch
# pushed with no pull request — work delivered with its review surface missing.
PR_TITLE_MAX_LEN = 256

# The longest `{title}` a template renders.
TITLE_MAX_LEN = 120

# A workstream's ticket key (`PROJ-123`), already shape-checked by `issue_keys.clean_key`.
ISSUE_MAX_LEN = 64

# `{title}` is the raw human title — it keeps its spaces, capitals and punctuation, which is
# what makes it right for a PR title and impossible inside a git ref.
PR_TITLE_ONLY_VARS = ('title',)

# The variables that carry CONTENT. When a template names one or more of these and every
# one it names comes out empty, the template said nothing about this session and the
# fallback is used instead (property 3). A template naming none of them — `ENG/{id}` —
# always renders: there is nothing in it that can be empty.
#
# The two surfaces differ on exactly one variable, and the difference is not cosmetic.
# `ENG-1234-s58` is a perfectly good BRANCH for a session with no name — readable, unique,
# in the user's namespace — so a ticket key counts as content there. `feat: (ENG-1234)` is
# not a PR title: a rendered title is gated on the TITLE alone, and the caller falls back
# to the plain title (no ids) (R24).
BRANCH_CONTENT_VARS = ('slug', 'title', 'ticket')
PR_TITLE_CONTENT_VARS = ('slug', 'title')

# The widest id token the mint sites produce. `s<session>` / `r<session>` / `a<turn>` stay
# well inside it; `wf<run>-<seq>` is the shape that grows two numbers at once. Named rather
# than spelled `'x' * 12` inline because it is a GUESS about ids other modules allocate —
# which is why `mint_branch` also clamps the RENDERED name against BRANCH_MAX_LEN. A wider
# token than this makes `validate_branch_template`'s worst case optimistic, and the column
# is 200 characters whether or not the guess held.
ID_TOKEN_MAX_LEN = 12

# Longest value each variable can take, for the WORST-CASE length check at save time.
_WORST_CASE = {
    'type': 'x' * 4,
    'slug': 'x' * SLUG_MAX_LEN,
    'title': 'x' * TITLE_MAX_LEN,
    'id': 'x' * ID_TOKEN_MAX_LEN,
    'ticket': 'x' * ISSUE_MAX_LEN,
    'date': 'x' * 10,
}


class InvalidTemplateError(ValueError):
    """A `branch_template` / `pr_title_template` that would cost the user a run or a
    setting. `field` names which input to put the message under — without it the settings
    pane can only show a page-level error and the user guesses which of two fields is
    wrong. Each plane maps it to its own refusal (HttpError 422 / HTTPException 422)."""

    def __init__(self, message, field=''):
        super().__init__(message)
        self.field = field


class BranchCollisionError(ValueError):
    """Every name varic could mint for this session is already taken in this project.

    Raised rather than resolved because there is no safe resolution left: returning the
    colliding name hands `git worktree add -B` a ref somebody else has commits on, and `-B`
    force-moves it on a throwaway clone with no reflog the user can reach. A 500 that names
    the problem is the better of two bad outcomes, and it takes 98 deliberately-squatted
    variants of one name to reach it."""


def naming_type(title: str) -> str:
    """'fix' when the title reads like a bug ticket, else 'feat'. Branches and pull request
    titles are both typed with it, so a branch never says `feat` under a PR titled `fix:`."""
    if not title or not title.strip():
        return 'feat'
    keywords = r'\b(fix|fixes|fixed|bug|broken|crash|crashes|crashed|error|regression|500|fails|failing|failed|failure)\b'
    if re.search(keywords, title, re.IGNORECASE):
        return 'fix'
    return 'feat'


def branch_slug(title: str, max_len: int = SLUG_MAX_LEN) -> str:
    """Kebab-case slug safe for git refs: lowercase, non-[a-z0-9] runs → '-',
    no leading/trailing '-', truncated without leaving a trailing dash.
    Unicode/emoji-only or empty titles collapse to '' (caller falls back).
    """
    if not title or not title.strip():
        return ''
    slug = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')
    return slug[:max_len].rstrip('-')


def _first_line(title: str) -> str:
    """The naming title of a possibly multi-line source.

    The first non-empty line; a no-op for a workstream's name.
    """
    for line in (title or '').splitlines():
        line = line.strip()
        if line:
            return line
    return ''


def _values(title: str, id_token: str, today, issue: str = '') -> dict:
    """Every variable but `{slug}`, whose budget depends on what the rest rendered to.

    `{title}` is empty exactly when `{slug}` is, gated on the same `branch_slug` predicate —
    so a template can never pair a conventional PR title with a fallback branch (R24).

    `{ticket}` is the workstream's ticket key (`issue`), VERBATIM: a CI filter or a tracker
    link keyed on one is case-sensitive.
    """
    return {
        'type': naming_type(title),
        'slug': '',
        'title': title[:TITLE_MAX_LEN] if branch_slug(title) else '',
        'id': id_token,
        'ticket': (issue or '').strip()[:ISSUE_MAX_LEN],
        'date': (today or datetime.now(UTC).date()).isoformat(),
    }


def _said_nothing(template: str, values: dict, content_vars) -> bool:
    named = [v for v in content_vars if v in set(template_vars(template))]
    return bool(named) and not any(values[v] for v in named)


def _render_branch(template, title, id_token, today, issue='') -> str:
    said, naming_title = typed(template, _first_line(title))
    values = _values(naming_title, id_token, today, issue)
    values['type'] = said or values['type']
    # Budget the slug against the template's FIXED part, measured before normalisation —
    # normalisation only ever shortens, so the rendered name cannot outgrow the column.
    fixed = len(_fill(template, values))
    words = without_key(naming_title, issue) if '{ticket}' in template else naming_title
    values['slug'] = branch_slug(words, max(0, min(SLUG_MAX_LEN, BRANCH_MAX_LEN - fixed)))
    if _said_nothing(template, values, BRANCH_CONTENT_VARS):
        return ''
    name = normalize_ref(_fill(template, values))
    # THE LAST WORD ON THE COLUMN'S WIDTH, and the reason `_WORST_CASE['id']` may be a
    # guess. `validate_branch_template` refused everything that could overflow ASSUMING an
    # id token of ID_TOKEN_MAX_LEN; the token actually handed to this call is another
    # module's, so the check is repeated here where the real values are known. Truncating
    # instead would drop the id token, which is the only thing keeping the name unique.
    return '' if len(name) > BRANCH_MAX_LEN else name


def _free(name: str, taken) -> str:
    """`name`, or the first of `name-2`, `name-3`, … the project has not already used.

    WHY THE MINT AND NOT JUST THE 422. `_normalize_work_branch` refuses a name a user
    NOMINATES, and there is a human there to read the refusal. Seven of the eight mint sites
    have no human at all, and what they mint is predictable — the template is a visible
    setting and `s<id>` is sequential — so "is this name free" has to be asked again at the
    moment the name is STORED. Nothing downstream tolerates the answer being wrong: a branch
    name is an identity to `attach.py` (`worktree add -B`, which force-moves the ref) and to
    the pull request opened on it.

    `taken=None` — the default, and every caller with no project to ask about — is Phase 2
    exactly: the first candidate is returned unasked.
    """
    if taken is None or not taken(name):
        return name
    for n in range(2, 100):
        suffix = f'-{n}'
        # Re-normalised after the truncation, not before: slicing a 200-char name can leave
        # a trailing separator or a `.lock` segment, neither of which git accepts.
        candidate = normalize_ref(name[: BRANCH_MAX_LEN - len(suffix)]) + suffix
        if not taken(candidate):
            return candidate
    raise BranchCollisionError(
        f'{name} and 98 variants of it are already taken in this project — varic cannot '
        f'name this branch without overwriting work that is already on one of them.'
    )


def mint_branch(
    title: str,
    id_token: str,
    fallback: str,
    template: str = '',
    target: str = '',
    today=None,
    taken=None,
    issue: str = '',
) -> str:
    """The work branch varic mints for a session.

    `id_token` is the uniqueness token — `s<session id>`, `r<session id>`, `wf<run>-<seq>`
    — and is never optional (property 1). `fallback` is the name this site minted before
    readable naming, returned when the template says nothing about this session (property
    3). `template` is the project's `branch_template`; '' ⇒ the built-in default, which
    renders byte-identically to Phase 2 (property 2). `target` is the
    stream's RESOLVED target branch when the site knows it.

    `taken(name) -> bool` asks the PROJECT whether a name is already in use — see `_free`.
    Omitting it keeps the pre-collision behaviour exactly.

    D4's work≠target rule lands here rather than as a save-time refusal: a template cannot
    know a stream's target, and seven of the eight mint sites have no human to show a 422
    to. A branch that IS its target has nothing to open a pull request from, which is worse
    than an unexpected name.

    `issue` is the workstream's ticket key, `{ticket}`. When the template places it and there
    is a key, the key IS the unique token (D9): `{id}` is dropped rather than appended, and a
    second workstream on the same key gets `_free`'s `-2`. No key: `{id}` as always.
    """
    tpl = (template or '').strip() or DEFAULT_TEMPLATE
    keyed = bool(issue) and '{ticket}' in tpl
    if not keyed:
        tpl = _with_id(tpl)
    name = _render_branch(tpl, title, '' if keyed else id_token, today, issue)
    if not name and '{ticket}' in tpl and not issue:
        # A template that only names the ticket says nothing without one: the built-in
        # default still names the work, where `fallback` would name only the session.
        name = _render_branch(_with_id(DEFAULT_TEMPLATE), title, id_token, today)
    if target and name == target:
        name = _render_branch(_with_id(DEFAULT_TEMPLATE), title, id_token, today)
        if name == target:
            name = ''
    return _free(name or fallback, taken)


def branch_type(branch: str) -> str:
    """'fix' or 'feat' when `branch` starts `fix/` or `feat/`, else ''. A pull request titled
    from its work's branch says what the branch says: a workstream named "Fix negate" whose
    first task reads like a feature is still a `fix/` branch, and its title must agree."""
    head = (branch or '').split('/', 1)[0].lower()
    return head if '/' in (branch or '') and head in ('fix', 'feat') else ''


def render_pr_title(
    title: str, id_token: str, template: str = '', today=None, issue: str = '', branch: str = ''
) -> str:
    """The project's `pr_title_template`, RENDERED. '' ⇒ '' ⇒ the caller uses the plain
    title.

    D5: a caller is handed a finished string, never a template, so this is the one renderer.
    `branch`, when given, is the work's branch: its `fix/`/`feat/` is `{type}`.
    """
    tpl = (template or '').strip()
    if not tpl:
        return ''
    said, naming_title = typed(tpl, _first_line(title))
    values = _values(naming_title, id_token, today, issue)
    values['type'] = branch_type(branch) or said or values['type']
    values['slug'] = branch_slug(naming_title)
    # R24's pairing, and why this is NOT `_said_nothing`: an unsluggable title means a
    # fallback branch, and a template naming neither `{title}` nor `{slug}`
    # (`{type}: {ticket}`) would put a conventional title over it. The gate is therefore on
    # the TITLE itself, whatever the template happens to name.
    if not any(values[v] for v in PR_TITLE_CONTENT_VARS):
        return ''
    # An empty variable leaves its brackets or a dangling `: ` / ` - ` behind; tidy them.
    text = re.sub(r'\s+', ' ', _fill_tidy(tpl, values)).strip(' :-|')
    return text[:PR_TITLE_MAX_LEN].strip()


def session_values(title: str, id_token: str, today=None, issue='') -> dict:
    """Every variable's value for one session, as its branch was minted from them."""
    naming_title = _first_line(title)
    values = _values(naming_title, id_token, today, issue)
    values['slug'] = branch_slug(naming_title)
    return values


# A literal fixed in a pattern that carries a number: a tracker key like `UF-1234`.
_FIXED_NUMBER = re.compile(r'[A-Za-z]+[-_]?\d+|\d+')


def derive_template(name: str, values: dict):
    """The naming pattern a typed branch name implies: every whole-token occurrence of this
    session's own values — bounded by `/ - _ .` or an edge, longest first — becomes its
    placeholder, and `{type}` only as the first segment. None when nothing was replaced,
    because a "pattern" with no placeholder would name every workstream the same.

    `feat/UF-1234-add-height-s5` with slug `add-height`, id `s5` → `{type}/UF-1234-{slug}-{id}`;
    with ticket key `UF-1234` too → `{type}/{ticket}-{slug}-{id}`.
    """
    head, rest = '', name
    kind = values.get('type') or ''
    if kind and name.startswith(kind + '/'):
        # The type segment is the type's alone: a title of "Fix" must not make it `{slug}`.
        head, rest = '{type}/', name[len(kind) + 1 :]
    order = ('slug', 'id', 'ticket', 'date')
    for var in sorted(order, key=lambda v: -len(values.get(v) or '')):
        value = values.get(var) or ''
        if value:
            edge = r'(?<![^/_.\-])' + re.escape(value) + r'(?![^/_.\-])'
            rest = re.sub(edge, '{' + var + '}', rest)
    out = head + rest
    return None if out == name else out


def template_note(template: str):
    """The sentence a pattern owes when its fixed text carries a number: varic fills in its
    own values, never a tracker's, so that number would repeat in every new name."""
    m = _FIXED_NUMBER.search(_VAR.sub('/', template or ''))
    if not m:
        return None
    return (
        f'“{m.group(0)}” would be the same in every new Workstream. Varic can’t fill in your '
        f'tracker’s numbers — change it, or leave this unticked.'
    )


def _check_shared(template: str, field: str) -> str:
    """The refusals both template kinds share. Each one costs the user a run or a setting;
    none of them is about our conventions — a template may take any shape and any prefix,
    `runner/` included (D4)."""
    t = (template or '').strip()
    if not t:
        return ''
    if len(t) > TEMPLATE_MAX_LEN:
        # Postgres stores this column as CharField(max_length=200) and the orchestrator's
        # JSON registry stores it unbounded: without this the same setting saves on the
        # desktop and 500s in cloud, and the user cannot tell which plane holds their value.
        raise InvalidTemplateError(
            f'This template is {len(t)} characters. It has to stay under '
            f'{TEMPLATE_MAX_LEN} so it can be saved.',
            field,
        )
    known = ', '.join(f'{{{v}}}' for v in TEMPLATE_VARS)
    for name in template_vars(t):
        if name not in TEMPLATE_VARS:
            # `{tikcet}` renders LITERALLY and then fails at mint time, hours later, with
            # no user present and a run already claimed. Fail where the typist is.
            near = difflib.get_close_matches(name, TEMPLATE_VARS, n=1, cutoff=0.5)
            hint = f'Did you mean {{{near[0]}}}?' if near else f'You can use {known}.'
            raise InvalidTemplateError(f'varic doesn’t know {{{name}}}. {hint}', field)
    return t


def validate_branch_template(template: str, field: str = 'branch_template') -> str:
    """A `branch_template` that cannot cost a run, or InvalidTemplateError. '' is valid and
    means the built-in default."""
    t = _check_shared(template, field)
    if not t:
        return ''
    for name in PR_TITLE_ONLY_VARS:
        if name in template_vars(t):
            # A raw title carries spaces, slashes and punctuation, so `normalize_ref` would
            # quietly mangle it into something the user never wrote — at a mint site with
            # nobody watching. Say so where the typist is instead.
            raise InvalidTemplateError(
                f'{{{name}}} keeps the spaces and punctuation git refuses in a branch '
                f'name. Use {{slug}} — the same name, lowercased and hyphenated.',
                field,
            )
    worst = _fill(_with_id(t), _WORST_CASE)
    if len(worst) > BRANCH_MAX_LEN:
        # base_branch is a 200-char Postgres column and unbounded SQLite TEXT locally, so a
        # template that only overflows in cloud gives one project a desktop that works and
        # a cloud that 500s on every stream it creates. The message names the WORST CASE,
        # not the sample render, or the user shortens by 3 and is still broken.
        raise InvalidTemplateError(
            f'This can render up to {len(worst)} characters. Branch names have to stay '
            f'under {BRANCH_MAX_LEN} — shorten the fixed text or drop a variable.',
            field,
        )
    sample = normalize_ref(worst)
    why = ref_shape_error(sample)
    if why:
        # A name git refuses is a run that dies at `git worktree add` after the model has
        # been paid for, at a site with nobody to show the error to.
        raise InvalidTemplateError(ref_refusal(sample, why), field)
    return t


def validate_pr_title_template(template: str, field: str = 'pr_title_template') -> str:
    """A `pr_title_template` that cannot cost a pull request, or InvalidTemplateError.

    None of the ref-shape refusals apply — a title is prose — and no id is appended to one:
    uniqueness is a property of the branch, which is what actually collides."""
    t = _check_shared(template, field)
    if not t:
        return ''
    worst = re.sub(r'\s+', ' ', _fill(t, _WORST_CASE)).strip()
    if len(worst) > PR_TITLE_MAX_LEN:
        # `gh pr create` refuses the title outright, which leaves the branch pushed and no
        # pull request opened — work delivered with its review surface missing.
        raise InvalidTemplateError(
            f'This can render up to {len(worst)} characters. GitHub only accepts PR titles '
            f'up to {PR_TITLE_MAX_LEN} — shorten the fixed text or drop a variable.',
            field,
        )
    return t
