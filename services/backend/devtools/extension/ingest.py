"""Envelope validation for a submitted packet — and, far more importantly, everything it
deliberately does NOT validate.

THE RULE (memo §1.1): **the envelope is closed and versioned; the payloads are open and
unvalidated.** A short, closed list of things can make a submission fail; everything else
the backend disagrees with becomes a `warnings[]` entry on a 202. The list is:

  1. the body is not JSON at all;
  2. a missing/unusable `schema`;
  3. a missing `build_id`;
  4. a missing `idempotency_key`;
  5. a missing or non-string `site.origin`;
  6. a missing `page`;
  7. a byte-cap breach;
  8. bytes Postgres cannot store — a NUL character anywhere, or the non-standard JSON
     constants `NaN`/`Infinity`/`-Infinity` (`json.loads` accepts all four; `jsonb` takes
     none of them);
  9. nesting deeper than MAX_PACKET_DEPTH.

8 and 9 are not editorial opinions about the payload — they are the difference between a
400 with a sentence and a 500 with a stack trace, because each one blows up in the
`json.loads` call or the INSERT rather than in any check. "Open payloads" means the
backend does not judge what the payload MEANS; it never meant that a payload can be
un-storable. Each of these was a live 500 reachable by any signed-up user (2026-08-21).

Never 400 on: an unknown top-level field, an unknown key anywhere inside an entry or a
target, an unknown `mode`, an unknown enum value, or a higher minor version. Each of
those is a Chrome Web Store release away from being fixable on the client, and days of a
designer's work already logged without it. A backend that rejects them is a backend that
has to ship in lockstep with a client it does not control — which is the single property
this whole shape exists to avoid.
"""

import hashlib
import json
import re

# Packet JSON only; screenshots go out of band (memo §5.5). Django's own
# DATA_UPLOAD_MAX_MEMORY_SIZE (4 MiB) is the outer wall; this is the contract.
MAX_PACKET_BYTES = 1024 * 1024
# The envelope contract this backend implements, and the oldest it will still serve.
# A client BELOW the floor is warned and processed as far as possible, never rejected.
# 2: superseded entries moved OUT of `entries` into their own array. MIN stays 1 — the
# extension ships as an unpacked zip with no auto-update, so envelope-1 installs linger and
# their inline shape must keep working. Both readings are handled by the SAME code:
# `superseded_ids` scans for supersedes-refs that point at entries still present, which an
# envelope-2 packet simply has none of.
ENVELOPE_VERSION = 2
MIN_ENVELOPE_VERSION = 1
# The modes the resolver knows today. An unknown mode is stored, warned about, and
# routed to the generic handler — it is NOT an error. This list exists to generate the
# warning, and for no other purpose.
# The wire vocabulary, and it MUST equal apps/extension/src/types/packet.ts's CaptureMode.
# These drifted once — the client emitted element/measurement/drawing/devtools_capture while
# this set said pick/measure/draw/devtools_diff, so only 'region' overlapped and every other
# entry took the unknown-mode warning path. Names are taken from the plan's own §5/§6 headings.
KNOWN_MODES = frozenset({'pick', 'measure', 'region', 'draw', 'devtools_capture'})
# Recognised envelope keys. Same deal: unknown ⇒ one warning, then carried through.
KNOWN_ENVELOPE_KEYS = frozenset(
    {
        'schema',
        'v',
        'capabilities',
        'build_id',
        'created_at',
        'idempotency_key',
        'site',
        'page',
        'environment',
        'build_hints',
        'assets',
        'targets',
        'entries',
        # Envelope 2. Provenance only; nothing reads it, which is the point — it is here so
        # that `entries` can be the live set without anything being thrown away.
        'superseded',
    }
)
# How many PAGES one build may cover.
#
# RAISED FROM 1 on 2026-08-24, because 1 was not actually being enforced against our own
# client and the failure was silent. A designer marks up /pricing, walks to /demo in the
# same tab and marks again: same origin, so the draft is kept by design. Every mark then
# inherited the ENVELOPE's page — the page the session began on — so `split_routes` saw one
# route, this cap never tripped, and the second page's marks were resolved against the first
# page's route. The route is the one fact that pins which instance of a shared component was
# meant, so that was a confident edit to a page nobody was looking at. Marks now carry their
# own `page` (`PacketEntry.page`), which is what makes this cap real.
#
# NOT UNBOUNDED. One build is still one stream, one branch and one reused pull request
# (OQ-5), and a reviewer opening a PR that spans fifteen pages of a site cannot hold it in
# their head. Ten is generous for one sitting and small enough that the PR stays readable;
# past it the honest answer is two builds.
MAX_ROUTES = 10
# Deep enough for any packet the client can plausibly produce (the deepest real path is
# entries[] -> intent -> a nested object, about six), shallow enough that `json.loads`
# never gets near CPython's recursion limit. 20k-deep nesting inside the byte cap is a
# RecursionError — a 500 — for the cost of ~40 KiB of "[[[[[".
MAX_PACKET_DEPTH = 64
# How long an entry id may be once it is a ROUTE id. The client's `entry_id` is open
# payload — any JSON type, any length — and by the time it reaches `routes[].entry_ids` it
# is a dict key, a `list[str]` on the 202 schema, and a `varchar` on every verdict row.
# Unbounded model- or client-authored text in all three is a DB error waiting for the one
# packet that sends it. 64 is `ExtensionVerdict.entry_id`'s own width.
MAX_ENTRY_ID = 64
# HOW AN OVER-LONG ID IS CAPPED, and it is not a slice. Truncation re-created the exact
# collision the positional namespace was introduced to close: two ids agreeing for their
# first 64 characters became ONE ref, and the ref is an IDENTITY KEY — on the verdict row,
# in `sink.rows`, in `extension_rehydrate.pairs_for`. So the front of the id is kept (a
# human debugging a build reads this) and the tail is replaced by a digest of the WHOLE id,
# which is what makes two ids that differ anywhere at all produce two refs.
_DIGEST_BYTES = 6
_DIGEST_KEEP = MAX_ENTRY_ID - 2 * _DIGEST_BYTES - 1
_DIGESTED_REF = re.compile(rf'^.{{{_DIGEST_KEEP}}}~[0-9a-f]{{{2 * _DIGEST_BYTES}}}$', re.S)

# Strings first (so brackets inside them do not count), then the brackets that are left.
# Both C-level, so this stays cheap on a 1 MiB body; a Python loop over every byte is not.
_JSON_STRINGS = re.compile(rb'"(?:\\.|[^"\\])*"', re.S)
_JSON_BRACKETS = re.compile(rb'[\[\]{}]')


class EnvelopeError(Exception):
    """The envelope itself is unusable. The ONLY thing that becomes a 400."""


def _reject_constant(name: str):
    """`json.loads` accepts NaN/Infinity/-Infinity by default; Postgres `jsonb` rejects
    all three at INSERT (`DataError: Token "NaN" is invalid`), which lands as a 500 long
    after the request was declared valid. Refuse them at PARSE time instead, where the
    error still has a place to point at."""
    raise EnvelopeError(
        f'{name} is not valid JSON — numbers must be finite. '
        'Send null for a value the client could not measure.'
    )


def max_json_depth(raw: bytes) -> int:
    """Nesting depth of `raw`, WITHOUT parsing it. Has to be computed first: the thing it
    guards against is `json.loads` itself recursing off the stack."""
    depth = deepest = 0
    for bracket in _JSON_BRACKETS.findall(_JSON_STRINGS.sub(b'', raw)):
        if bracket in (b'[', b'{'):
            depth += 1
            deepest = max(deepest, depth)
        else:
            depth -= 1
    return deepest


def parse_packet(raw: bytes) -> dict:
    """Bytes -> packet, raising EnvelopeError for everything that would otherwise be a
    500. The depth check runs BEFORE the parse for the reason above."""
    depth = max_json_depth(raw or b'')
    if depth > MAX_PACKET_DEPTH:
        raise EnvelopeError(
            f'The build packet nests {depth} levels deep; the cap is {MAX_PACKET_DEPTH}.'
        )
    try:
        return json.loads(raw or b'{}', parse_constant=_reject_constant)
    except ValueError:
        raise EnvelopeError('The build packet must be valid JSON.')


def _has_nul(node) -> bool:
    """A NUL in ANY string, key or value. Postgres text and jsonb both refuse it
    (`ValueError: A string literal cannot contain NUL` / `DataError: … cannot be
    converted to text`), and it arrives as a perfectly legal `\\u0000` escape that
    `json.loads` is happy to decode. Iterative, because the input may be MAX_PACKET_DEPTH
    deep and a recursive walk would trade one crash for another."""
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, str):
            if '\x00' in current:
                return True
        elif isinstance(current, dict):
            for key, value in current.items():
                if isinstance(key, str) and '\x00' in key:
                    return True
                stack.append(value)
        elif isinstance(current, list):
            stack.extend(current)
    return False


def _warn(code, detail='', at=''):
    return {'code': code, 'detail': detail, 'at': at}


def validate_envelope(packet: dict, byte_len: int) -> list[dict]:
    """Raise EnvelopeError for the six fatal cases; return warnings for everything else."""
    if not isinstance(packet, dict):
        raise EnvelopeError('The build packet must be a JSON object.')
    if _has_nul(packet):
        raise EnvelopeError('The build packet contains a NUL character, which cannot be stored.')
    if byte_len > MAX_PACKET_BYTES:
        raise EnvelopeError(
            f'Packet is {byte_len} bytes; the cap is {MAX_PACKET_BYTES}. '
            'Upload screenshots out of band and reference them by asset_id.'
        )

    warnings = []
    schema = packet.get('schema')
    if not isinstance(schema, dict) or not isinstance(schema.get('envelope'), int):
        raise EnvelopeError('schema.envelope (an integer) is required.')
    envelope = schema['envelope']
    client = schema.get('client')
    if client is not None and not isinstance(client, str):
        raise EnvelopeError('schema.client must be a string when present.')
    if envelope < MIN_ENVELOPE_VERSION:
        # A message, not a 400 (memo §5.1). Process what we can.
        warnings.append(
            _warn(
                'client_too_old', f'Envelope {envelope} is below the floor {MIN_ENVELOPE_VERSION}.'
            )
        )
    elif envelope > ENVELOPE_VERSION:
        # The client is NEWER than this backend. Also not a 400 — a higher minor version
        # is precisely the case the open-payload rule was written for.
        warnings.append(
            _warn(
                'server_older_than_client', f'This backend implements envelope {ENVELOPE_VERSION}.'
            )
        )

    if not packet.get('build_id'):
        raise EnvelopeError('build_id is required.')
    if not packet.get('idempotency_key'):
        # Not optional: without it a retry mints a second build, and a browser retrying
        # a request that already spent money is the failure this endpoint most fears.
        raise EnvelopeError('idempotency_key is required.')
    site = packet.get('site')
    if not isinstance(site, dict) or not site.get('origin'):
        raise EnvelopeError('site.origin is required.')
    # A TYPE check, not a value judgement: site.origin is the authorization subject and is
    # about to be handed to ProjectSiteOrigin.normalize, which calls .strip() on it. A dict
    # there was an AttributeError deep in the model layer — a 500 for a malformed body.
    if not isinstance(site['origin'], str):
        raise EnvelopeError('site.origin must be a string.')
    page = packet.get('page')
    if not isinstance(page, dict):
        raise EnvelopeError('page is required.')
    # The same TYPE check site.origin gets, for the same reason: these two are pulled OUT
    # of the open payload and written to typed columns (`page_path` is truncated with a
    # slice, `url` is adapted onto a TextField), so a dict here was a 500 in the DB layer
    # rather than a 400. Everything else under `page` stays open and unvalidated.
    for field in ('path', 'url'):
        if field in page and not isinstance(page[field], str):
            raise EnvelopeError(f'page.{field} must be a string.')

    for key in packet:
        if key not in KNOWN_ENVELOPE_KEYS:
            warnings.append(_warn('unknown_field', 'Stored, not interpreted.', key))

    entries = packet.get('entries')
    if entries is not None and not isinstance(entries, list):
        # Still not fatal: an entries blob we cannot read means zero routes, which the
        # caller sees as an empty routes[] rather than a rejection.
        warnings.append(_warn('entries_not_a_list', 'Expected a list; stored verbatim.', 'entries'))
        entries = []
    for i, entry in enumerate(entries or []):
        if not isinstance(entry, dict):
            warnings.append(_warn('entry_not_an_object', 'Stored verbatim.', f'entries[{i}]'))
            continue
        mode = entry.get('mode')
        if mode and mode not in KNOWN_MODES:
            warnings.append(
                _warn(
                    'unknown_mode',
                    f'No resolver for mode {mode!r} yet; stored.',
                    f'entries[{i}].mode',
                )
            )
    return warnings


# THE POSITIONAL NAMESPACE, and it is RESERVED. A fallback that shares a shape with a name
# the client can send is not a fallback: `[{"entry_id": "e_1"}, {}]` gave the first mark its
# own id and the second the position `e_1`, two marks under one name, and one of them
# silently overwrote the other on the verdict row. So the shape is one the client’s minter
# cannot produce (`nextId` yields `e_<base36 time><base36 counter>`), and an id of this
# shape arriving from a client is DECLINED rather than trusted — see `entry_ref`.
POSITIONAL_REF = 'e#{}'
_POSITIONAL_REF = re.compile(r'^e#\d+$')


def entry_ref(entry_id, index: int) -> str:
    """The ONE name an entry is known by after ingest — its own id, or its position.

    THE TWO ENDS HAVE TO AGREE, and until 2026-08-26 they did not. This function put a
    positional name in `routes[].entry_ids` for an entry the client gave no id; the packet
    parser (`resolver_core.packet.parse_entry`) coerces that same field with `as_str`,
    which yields `''` for anything that is not a string. `extension_resolve.resolve_route`
    then filtered the parsed entries against the reported ids, `'' not in {'e#0'}` was
    True, and the mark was never resolved, never given a verdict row, and so could not
    even be stamped SKIPPED. The 202 told the designer their mark was received and then
    nothing whatsoever happened to it.

    So the rule is stated once, here, and BOTH ends call it: a usable string id is the
    entry's name (capped, see MAX_ENTRY_ID); anything else — missing, null, a number, a
    dict — is named by its POSITION, which is the only thing the two ends can still agree
    on after `as_str` has thrown the value away. That is why a numeric `7` becomes `e#0`
    rather than `'7'`: `'7'` is a name nothing downstream would ever answer to.

    THE FALLBACK NAMESPACE IS RESERVED, which is what makes this rule INJECTIVE and not
    merely agreed. A ref of the positional shape belongs to the entry at that index and to
    no other — a client id of that shape is declined for the same reason `7` is, because an
    entry at position 0 calling itself `e#3` is claiming a position it does not hold. The
    guarantee matters: the name is an IDENTITY KEY on the verdict row, and two marks that
    share one key are two marks with one outcome between them. The capped shape below is
    reserved the same way, for the same reason.

    AN OVER-LONG ID IS DIGESTED, NOT TRUNCATED (2026-08-26). `[:64]` gave two ids that agree
    for 64 characters ONE ref — the same two-marks-one-verdict-row defect this namespace
    exists to prevent, arriving through the cap rather than through the fallback. The cap
    itself stays: `ExtensionVerdict.entry_id` really is 64 wide, and unbounded client- or
    model-authored text in a varchar is a DB error waiting for the one packet that sends it.

    TWO ENTRIES SENDING THE SAME ID ARE ONE NAME, and that is a decision rather than an
    oversight. The client is the namer; `supersedes` is how a re-capture says "this replaces
    that", so an id repeated without it is the client contradicting itself and nothing here
    can tell which mark was meant. Naming the later one by its POSITION would be injective,
    but it cannot be done in this function — the ref is a pure function of one id and one
    index, and a rule that has to see the sibling must be applied identically at all FIVE
    ends that compute a ref (`split_routes`, `extension_resolve.route_marks`,
    `extension_rehydrate.pairs_for`, `extension_arc._page_by_entry`, `extension_pr.compose`).
    An end that missed it would silently re-create the collapse, which is worse than the
    honest reading recorded here.
    """
    ref = entry_id if isinstance(entry_id, str) else ''
    if len(ref) > MAX_ENTRY_ID:
        digest = hashlib.blake2s(ref.encode(), digest_size=_DIGEST_BYTES).hexdigest()
        return f'{ref[:_DIGEST_KEEP]}~{digest}'
    if not ref or _POSITIONAL_REF.match(ref) or _DIGESTED_REF.match(ref):
        return POSITIONAL_REF.format(index)
    return ref


def superseded_ids(entries) -> set:
    """Every entry id a later capture REPLACED — the ingest's copy of `active_entries`.

    ENVELOPE 2 MAKES IT INERT rather than empty, and the distinction matters to anyone
    reading it: a live entry still CARRIES its `supersedes` ref, so this still returns that
    id — it just no longer matches anything in `entries`, because the client parked the
    replaced entry in the packet's `superseded` array. The filter therefore removes nothing,
    which is the point: `entries` is the live set by construction. Kept, and still
    load-bearing, for the envelope-1 installs that send the inline shape.

    `resolver_core.Packet.active_entries` is the rule (plan §6.4: a re-capture supersedes,
    and the replaced entry stays in `entries` as provenance). It cannot be called from here
    — this module runs before the packet is parsed, and it is the thing that decides what
    the parse will be asked about — so the rule is restated in the parser's own terms: a
    non-empty STRING `supersedes`, matched against a string `entry_id`. Both sides go
    through `as_str` downstream, so anything else is not a reference either end can honour.
    """
    return {
        entry['supersedes']
        for entry in entries or []
        if isinstance(entry, dict)
        and isinstance(entry.get('supersedes'), str)
        and entry['supersedes']
    }


def split_routes(packet: dict) -> list[dict]:
    """Group entries by page path (plan D6: the route context is already loaded, so
    grouping by page reuses it instead of re-establishing it per mark).

    An entry may carry its own `page.path`; otherwise it inherits the envelope's. Order
    is first-seen, so route_id is stable for a given packet.

    `entry_ids` IS THE WORK, and the 202 is a promise about it. A SUPERSEDED entry is not
    work: `extension_resolve.route_marks` intersects with `active_entries`, so it is never
    resolved, never given a verdict row, and therefore cannot even be stamped SKIPPED —
    while the 202 had already told the designer it was received. That gap was reachable by
    the commonest packet the client produces, not by an exotic one: a DevTools re-capture
    of an element the designer already marked. Provenance is not lost — the superseded
    entry is still in the stored packet, where the corpus can see it.

    A PAGE WHOSE MARKS WERE ALL SUPERSEDED DROPS OUT ENTIRELY rather than becoming a route
    with an empty `entry_ids`. That is not tidiness: `route_marks` reads an empty
    `entry_ids` as "no filter" and would resolve every active mark in the packet against
    that page's route — a mark answered for a page nobody marked it on.
    """
    default_path = (packet.get('page') or {}).get('path') or '/'
    entries = packet.get('entries') or []
    replaced = superseded_ids(entries)
    by_path: dict[str, list[str]] = {}
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        entry_id = entry.get('entry_id')
        # `in` on a set is a HASH, and `entry_id` is open payload — a list or a dict there
        # is a TypeError, which is a 500 on the accept. Only a string can be superseded.
        if isinstance(entry_id, str) and entry_id in replaced:
            continue
        # An entry's own page.path is open payload — it is NOT validated above, so it can
        # be any JSON type. It is about to become a dict key, and an unhashable one is a
        # 500. Ignore anything that is not a string and inherit the envelope's path.
        entry_page = entry.get('page')
        entry_path = entry_page.get('path') if isinstance(entry_page, dict) else None
        path = entry_path if isinstance(entry_path, str) and entry_path else default_path
        by_path.setdefault(path, []).append(entry_ref(entry.get('entry_id'), i))
    if not by_path:
        by_path[default_path] = []
    return [
        {'route_id': f'r_{n}', 'path': path, 'entry_ids': ids}
        for n, (path, ids) in enumerate(by_path.items())
    ]
