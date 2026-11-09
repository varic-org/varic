"""The host half of `resolver_core`: a repo to search, a model to search it with.

`resolver_core` is Django-free by construction — its four seams (RepoTools, ModelRunner,
VerdictSink, ShotStore) are the only things a host supplies. This module supplies them for the cloud
plane and does nothing else. It deliberately contains NO policy: which band does what,
what the PR says, when to ask — all of that is in `extension_arc.py`, because policy that
hides inside a transport adapter is policy nobody finds again.

The checkout is the project's box (`box_repo`): the repo lives there, never on Varic. Two
honest limits, both of which land in the PR body rather than being papered over:

  * FIXED 2026-08-23: the checkout honours a branch. D4 makes the branch user-selectable
    and remembered per domain, and `branch_for` picks it — an explicit step setting first,
    then the packet's own `site.branch` IF `site.branch_source` says a human chose it, then
    the project default. It is still named in the PR body as the branch that was actually
    SEARCHED, never as the one that was asked for; the two differ whenever the client sent
    a placeholder, which until 2026-08-26 was every packet the shipped extension produced.
    A branch that does not exist does NOT fall back — the box's `sync` refuses it and the
    build fails with the reason, which is why the branch is logged before the checkout
    rather than after it.
  * the checkout is at the branch's HEAD, so the parked `build_sha`/deploy-drift item applies: production
    may be weeks behind what was searched. v1 accepts the drift (plan §10).
"""

import logging

from .ingest import entry_ref

logger = logging.getLogger('varic.devtools')

# Enough turns for grep → read → grep → answer with room to backtrack once. The budget is
# resolver_core's, not ours; this is only the host's choice of value.
MAX_STEPS = 12
# A step may turn the budget up for a repo that needs more digging, but not without limit:
# each step is a model call, and 12 was chosen as "enough to grep, read, grep, answer, and
# backtrack once". The ceiling is the honest cap on what one mark may cost.
MAX_STEPS_CEILING = 40


# HOW the code is found. One strategy exists: an agent with grep/read tools, iterating
# (plan §8.1 — a stuffed one-shot prompt is what failed before). It is a NAMED seam rather
# than an implicit default because the extension will grow others: a sourcemap-first pass
# for repos that ship maps, a testid-index lookup, a cheap exact-match path that skips the
# model entirely when the evidence is class A.
#
# An unknown name FAILS rather than falling back. A strategy that silently degrades to the
# default is a setting that looks applied and is not — the same defect as a check that
# cannot fail, and this repo has already paid for that once.
STRATEGY_AGENT = 'agent'
STRATEGIES = (STRATEGY_AGENT,)


# WHETHER THE AGENT LOOKS AT THE DESIGNER'S SCREENSHOT before it searches. On by default:
# it is the first thing a human looks at, and the text a picture makes readable is the best
# grep seed the mark carries.
#
# OFF IS A COST CHOICE, not a safety one, and there is nothing to be safe about — the image
# is evidence for the SEARCH and never for the answer. The band is still computed from repo
# facts by `resolver_core.evidence` and still clamps one way, so a picture cannot promote a
# weak mark into a silent change. What it costs is tokens: the model seam is stateless, so
# an attached image is re-sent on every turn of the budget.
SCREENSHOTS_OFF = 'off'


def wants_shots(opts: dict | None) -> bool:
    """Absent, blank, or anything but the OFF word means look. A missing key is a step
    nobody configured, and the default has to be the good behaviour."""
    return str((opts or {}).get('screenshots') or '').strip().lower() != SCREENSHOTS_OFF


def shot_store_for(build, opts: dict | None = None):
    """A `seams.ShotStore` over this build's crops, or None when the step opted out.

    None rather than an empty store: `resolve_entry` takes `shots=None` to mean "this host
    has no pictures", which is the same code path the desktop plane and every existing test
    already run. An empty store would look like a store that keeps answering no.
    """
    if not wants_shots(opts):
        return None
    from .shots import BuildShotStore

    return BuildShotStore(build)


class UnknownStrategy(Exception):
    """The step named a way of finding code that does not exist here."""


class ResolverUnavailable(Exception):
    """The arc cannot run at all — no checkout, or no key. NEVER a partial build: a mark
    resolved against a repo we could not read is worse than a build that says why it
    stopped."""


# `site.branch_source` values that mean A HUMAN CHOSE THIS BRANCH. Remembered counts:
# D4 remembers a choice per domain, and a choice made once is still a choice. Everything
# else — `default`, absent, a value from a client newer than this backend — does not.
CHOSEN_BRANCH_SOURCES = frozenset({'user_selected', 'remembered_per_domain'})

# `ExtensionBuild.searched_branch` is CharField(200) and this value lands in it directly.
# git's own ref limit is far below this, so a longer string is not a branch anybody has.
MAX_BRANCH_CHARS = 200


def branch_for(build, override: str = '') -> str:
    """Which branch to search, in the order the people involved expect.

    1. **The step's own setting.** A workflow that pins a branch means it — config a
       payload can override is not config.
    2. **The packet's `site.branch`, but ONLY when `site.branch_source` says a human chose
       it.** A designer who marked up a page served from `uat1` and said `release/2.0` must
       not have their marks resolved against main.
    3. **The project default.** What every build did before any of this existed, and the
       answer to everything else — returned as '' so the checkout supplies it.

    RANK 2 USED TO READ `site.branch` ALONE, and the extension has never had a branch
    picker: `contentScript.ts` filled the field with the literal `'main'` and set
    `branch_source: 'default'` to say as much, while `panel.ts` told the designer on screen
    that choosing a branch is not built yet. So a placeholder was read as an answer, and a
    project whose default branch is `develop` got a second clone of `main`, a different
    tree, and confident edits to code nobody was looking at — or a clone failure outright
    where no `main` exists. The field that tells the two apart was already on the wire; it
    was simply not read. Anything that will not say where it came from is NOT a choice: the
    default-branch fallback is the only answer here that is never a confident lie.
    """
    # THE SAME TWO GUARDS THE PACKET BRANCH GETS BELOW, and for the same reason. A node's
    # `cfg` is JSON a human typed into the workflow builder, so `branch: 7` or a 500-character
    # string is no less reachable here than on the wire — and `(override or '')` is the value
    # ITSELF when it is a truthy non-string, so `.strip()` raised AttributeError. That raise
    # happens in `resolve_step`'s PRE-LOOP, outside the per-route guard, leaving the build
    # claimed RUNNING with no failure_reason and no way back: `_claim` only moves
    # ACCEPTED -> RUNNING, so nothing can ever re-claim it.
    if isinstance(override, str):
        chosen = override.strip()[:MAX_BRANCH_CHARS]
        if chosen:
            return chosen
    site = (getattr(build, 'packet', None) or {}).get('site') or {}
    if str(site.get('branch_source') or '').strip() not in CHOSEN_BRANCH_SOURCES:
        return ''
    # OPEN PAYLOAD, so neither the type nor the length is anybody's promise. `(x or '')` is
    # the value ITSELF when it is a truthy non-string, so `7` reached `.strip()` and raised
    # AttributeError; a 500-character string reached CharField(200) and raised DataError.
    # Both raise in `resolve_step`'s PRE-LOOP, outside the per-route guard — which leaves
    # the build claimed RUNNING with no failure_reason and no way back, because `_claim`
    # only moves ACCEPTED -> RUNNING and can never re-claim it. A branch that is not a
    # string is not a choice; one that is too long to store is not a branch that exists.
    raw = site.get('branch')
    if not isinstance(raw, str):
        return ''
    return raw.strip()[:MAX_BRANCH_CHARS]


def stamp_searched(build, branch: str) -> str:
    """Record the branch this build ACTUALLY READ. Idempotent, so a caller may say it once
    per page without paying for a write per page.

    WRITTEN AFTER A PAGE HAS BEEN SEARCHED, NEVER BEFORE. `extension_arc.resolve_step` used
    to persist this in its pre-loop, before `repo_tools_for` had been called at all — so a
    build that died at the clone still rendered ``Branch searched: `release/2.0` `` in its
    pull request and its audit note. On this plane that line IS the audit surface (memo
    §3.3), and the column's own documented meaning is the opposite: blank means the build
    never got as far as resolving. What the build ASKED FOR is not lost with the early write
    — `resolve_step` puts it in the failure reason, which is where the support question
    ("which branch did it try?") is actually asked.

    `''` means "let the checkout decide", which `box_repo.checkout` resolves to the project
    default — so the default is what gets STORED, because the body has to name the branch
    that was read and "the project default branch" is not a branch name.
    """
    value = (branch or build.project.default_branch or '')[:MAX_BRANCH_CHARS]
    if build.searched_branch != value:
        build.searched_branch = value
        build.save(update_fields=['searched_branch', 'updated_at'])
    return value


def branch_asked_for(reason: str, branch: str) -> str:
    """`reason`, plus the branch the build was trying to read when it stopped.

    The pre-loop write of `searched_branch` bought one real thing: a FAILED build that names
    its branch answers its own support ticket — "Varic could not check out this project's
    repository" with no branch named sends someone hunting through credentials when the
    answer is that the branch does not exist. It bought it by asserting the branch had been
    SEARCHED, which was not true. The fact belongs to the failure, so it is stated there.
    """
    named = (branch or '').strip()
    return f'{reason} The branch it asked for was “{named}”.' if named else reason


def repo_tools_for(project, branch: str = ''):
    """A `seams.RepoTools` over this project's code on its box, synced to `branch` (the
    project default when empty). The box refuses a branch origin does not have instead of
    substituting the default, so a build never searches one tree while its pull request
    asserts `Branch searched: <the other>` -- on a plane with no automated visual
    verification that line is the whole audit surface. No box, or a box with no channel, is
    a `ResolverUnavailable` naming why (`box_repo.checkout`)."""
    from .box_repo import checkout

    return checkout(project, branch, ResolverUnavailable)


def model_runner_for(project, model: str = ''):
    """A `seams.ModelRunner` on the step's model — or the project default's 'mid' tier when
    it names none — on the vendor that model belongs to, paid with the project's OWN
    credential for it: a workflow may choose which model reads the repo, never whose
    account pays. A model on the user's own server must have passed Test server (D5).
    Every refusal is a `ResolverUnavailable` with the sentence."""
    from llm_core import vendor_complete

    from .. import utility_llm, vendor_route
    from ..credresolve import anthropic_key_for
    from .model import AnthropicModelRunner, VendorModelRunner

    try:
        r = utility_llm.route(project, utility_llm.chosen(project, model, 'mid'), 'agent')
        if r.provider:
            base_url, key = vendor_route.target(
                project, r.provider, needs_tools=True, model=r.model
            )
            if not key and vendor_route.needs_a_key(r.provider):
                raise vendor_complete.VendorRefused(r.provider, _NO_KEY)
            return VendorModelRunner(r.provider, r.model, key, base_url)
    except vendor_complete.VendorRefused as exc:
        raise ResolverUnavailable(str(exc)) from None
    key = anthropic_key_for(project)
    if not key:
        from .. import local_box

        raise ResolverUnavailable(local_box.needs_api_key(project, _FINDING, _NO_KEY))
    return AnthropicModelRunner(key, r.model)


_FINDING = 'Finding the code for an extension build'
_NO_KEY = (
    'This project has no key for its AI, so no agent could be run to find the code. Add one '
    'in Settings → AI providers, then press Build again.'
)


def resolve_route(build, route: dict, sink, opts: dict | None = None):
    """Resolve every ACTIVE mark on ONE route. Returns [(entry, Resolution)].

    One mark failing never stops the rest (plan §8.3): resolver_core turns a refusal into
    a typed verdict, not an exception.

    `opts` is the STEP's configuration — branch, model, budget, screenshots — and every key
    is optional. What it may NOT contain is anything that touches the evidence class: the
    band is computed from objective repo facts and clamped one-way, and a setting that
    could raise one would put confidently-wrong edits into pull requests.
    """
    from resolver_core import parse_packet
    from resolver_core.resolve import resolve_entry

    opts = opts or {}
    strategy = (opts.get('strategy') or STRATEGY_AGENT).strip() or STRATEGY_AGENT
    if strategy not in STRATEGIES:
        raise UnknownStrategy(
            f'This step asks for the {strategy!r} way of finding code, which this Varic '
            f'does not have. Available: {", ".join(STRATEGIES)}.'
        )
    packet = parse_packet(build.packet)
    branch = branch_for(build, opts.get('branch') or '')
    steps = _budget(opts.get('max_steps'))
    # LOGGED BEFORE THE CHECKOUT, not after. A clone that fails is exactly when the branch
    # it tried matters most — "could not check out this repository" with no branch named
    # sends someone hunting through credentials when the answer is that the branch does
    # not exist. Found by watching a real build fail with the branch reported as the
    # project default it was not.
    logger.info(
        'resolving build %s on branch %r (steps=%s, model=%r, screenshots=%s)',
        getattr(build, 'build_id', '?'),
        branch or '<project default>',
        steps,
        opts.get('model') or '<default>',
        wants_shots(opts),
    )
    repo = repo_tools_for(build.project, branch=branch)
    model = model_runner_for(build.project, model=opts.get('model') or '')
    # AFTER the checkout, deliberately. The store waits a few seconds for a crop still
    # uploading, and the clone has just spent longer than that — so by the time the first
    # mark asks for its picture the race is usually already won and nothing waits at all.
    shots = shot_store_for(build, opts)

    out = []
    for ref, entry in route_marks(packet, route):
        try:
            resolution = resolve_entry(
                packet,
                entry,
                repo=repo,
                model=model,
                sink=mark_sink(sink, ref),
                max_steps=steps,
                shots=shots,
            )
        except Exception:
            # ONE MARK, ONE FAILURE. `resolver_core` turns a REFUSAL into a typed verdict,
            # which is what this docstring's promise rested on — but a refusal is not the
            # failure that bites. `seams.ModelRunner` raises on transport failure, nothing
            # between here and `resolve_step`'s blanket except caught it, and so a 429 on
            # mark 3 of 5 failed the whole build with marks 4 and 5 never attempted.
            logger.exception(
                'extension build %s: mark %r could not be resolved',
                getattr(build, 'build_id', '?'),
                entry.entry_id,
            )
            record_unresolved(sink, packet, entry, ref, MARK_FAILED)
            continue
        out.append((entry, resolution))
    return out


# What a mark says when the search could not be run for it at all. Plain language, because
# it is printed in the pull request next to the marks that did work.
MARK_FAILED = (
    'Varic could not run the search for this mark — the model API did not answer. '
    'Nothing was changed for it; the other marks on this build were unaffected.'
)
PAGE_FAILED = (
    'Varic could not search the page this mark was made on. Nothing was changed for it; '
    'the other pages of this build were resolved as normal.'
)


def pages_failed(paths: list) -> str:
    """The build's own account of which page(s) it could not search.

    A partial failure that does not NAME the page is a support ticket — the designer sees
    a failed build beside a pull request containing some of their work and has no way to
    tell which marks are missing. This is shown on the poll (`failure_reason`).
    """
    named = ', '.join(str(p) for p in paths if p)
    where = f' on {named}' if named else ''
    return (
        f'Varic could not search {len(paths)} page(s) of this build{where}. '
        'The marks made there were skipped; every other page was resolved as normal.'
    )


def pages_unsearched(reason: str, routes: list) -> str:
    """`reason`, plus every page the build never got as far as looking at.

    `ResolverUnavailable` and `UnknownStrategy` are whole-build facts — no checkout, no key,
    no such strategy — so the FIRST one ends the run instead of being retried once per page.
    That is right. What it must not do is end the run silently: when the first one lands on
    a LATER page, the earlier pages' marks are already queued, so the pull request opens
    anyway — and `extension_pr.compose` describes what the corpus HOLDS, which means its
    route list still names every page the ingest found and its tally counts only the marks
    that happened to resolve. A partial build presenting as a complete one is precisely what
    this plane cannot afford, because the reviewer is the only verification it has (§3.3).
    """
    named = ', '.join(
        p
        for p in (
            str((route or {}).get('path') or (route or {}).get('route_id') or '')
            for route in routes
        )
        if p
    )
    if not named:
        return reason
    return (
        f'{reason} These page(s) were never searched: {named}. Any marks made on them are '
        'not in this pull request.'
    )


def unresolved_route(build, route: dict, sink) -> int:
    """Record every ACTIVE mark on `route` as one the resolver could not answer for.

    The page-level twin of the per-mark guard in `resolve_route`. When a whole page fails,
    its marks have no verdict rows — and a mark with no row can be neither queued nor
    stamped SKIPPED, so continuing to the next page without this would move the silent drop
    one level out rather than close it.

    Rows this sink has ALREADY written are left alone. Today a generic failure out of
    `resolve_route` can only happen before its (now guarded) loop, so there are none; the
    check is what keeps that from becoming a load-bearing assumption about a function in
    another module.

    That check reads the REF, because `sink.rows` is keyed by the ref. It used to read
    `entry.entry_id`, which is `''` for every unnamed mark — so one nameless mark recorded
    under `''` made its equally nameless sibling look already-handled, and the sibling got
    no row on the page that failed.
    """
    from resolver_core import parse_packet

    packet = parse_packet(build.packet)
    recorded = getattr(sink, 'rows', {}) or {}
    marks = [(ref, e) for ref, e in route_marks(packet, route) if ref not in recorded]
    for ref, entry in marks:
        record_unresolved(sink, packet, entry, ref, PAGE_FAILED)
    return len(marks)


def record_unresolved(sink, packet, entry, ref: str, reason: str) -> None:
    """Write a mark the resolver could not answer for into the corpus, as a refusal.

    A MARK WITH NO ROW IS INVISIBLE to every step after this one. `extension_rehydrate`
    pairs rows to entries, so a mark with no row cannot be ticketed and cannot be stamped
    SKIPPED either — it is simply gone, while the 202 has already told the designer it was
    received. Recording it here is what keeps `queue_step`'s partition exhaustive when the
    resolver itself is what failed.

    A REFUSAL, because that is the shape `resolver_core` already uses for "could not
    answer": `Resolution.applies` is False for it, `extension_marks.skip_reason` prints it
    verbatim, and no new concept has to be invented. `sink` may be None — the step-level
    tests drive `resolve_route` without one — in which case there is nothing to record on.

    `ref` names the mark; the verdict's own `entry_id` is what the packet parser made of
    what the client sent, and the row is keyed on the ref (`extension_verdicts`).
    """
    from resolver_core.evidence import CLASS_C
    from resolver_core.verdict import ResolutionVerdict

    target = mark_sink(sink, ref)
    if target is None:
        return
    target.record(
        ResolutionVerdict(
            packet_id=packet.packet_id,
            entry_id=entry.entry_id,
            route=entry.page_path or packet.route,
            mode=entry.mode,
            evidence_class=CLASS_C,
            refused=True,
            refusal_reason=reason,
        )
    )


def mark_sink(sink, ref: str):
    """The seat at the verdict table reserved for the mark called `ref`, or None.

    A `resolver_core` verdict carries no position and no route, so the sink cannot work out
    which mark it is being handed — the caller walking the packet is the only place that
    knows. Naming the mark is therefore the ONLY way to get something with a `record`
    method, and `RouteVerdicts` itself deliberately has none.
    """
    return sink.for_mark(ref) if sink is not None else None


def route_marks(packet, route: dict) -> list:
    """The ACTIVE marks `route` claims, each with the name the INGEST gave it.

    The filter used to read `entry.entry_id not in wanted`, and the two sides of that
    comparison came from two different rules. `extension_ingest.split_routes` substitutes a
    positional name for an entry whose `entry_id` is missing or is not a string;
    `resolver_core.packet.parse_entry` coerces that same field to `''`. So `'' not in
    {'e#0'}` skipped the mark, no verdict row was ever written for it, and nothing
    downstream could even record it as a skip — the 202 said "received" and that was the
    last anyone heard of it.

    `entry_ref` is the single rule both ends now apply, which is why the position has to be
    carried here: the packet parser has already thrown away everything else that could tell
    the two entries apart. `active_entries` is intersected BY IDENTITY rather than by value
    for the same reason — two nameless entries are equal dataclasses, and a value-keyed set
    would collapse them onto one.

    It returns `(ref, entry)` rather than the entry alone because the ref cannot be
    recovered once the loop has moved on — it needs the POSITION — and every caller that
    keys anything on a mark (the verdict row, `sink.rows`, the already-recorded check) has
    to key it on the same string this filter matched.
    """
    wanted = set(route.get('entry_ids') or [])
    active = {id(e) for e in packet.active_entries()}
    marks = [(entry_ref(entry.entry_id, i), entry) for i, entry in enumerate(packet.entries)]
    return [
        (ref, entry)
        for ref, entry in marks
        if id(entry) in active and (not wanted or ref in wanted)
    ]


def _budget(value) -> int:
    """The step's search budget, clamped. A zero would resolve nothing and report it as a
    clean miss; an unbounded one is a blank cheque against somebody's model bill."""
    try:
        steps = int(value)
    except (TypeError, ValueError):
        return MAX_STEPS
    return max(1, min(steps, MAX_STEPS_CEILING))
