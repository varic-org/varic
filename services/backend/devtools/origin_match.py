"""Wildcard site origins: what a pattern may be, and what it matches.

A LEAF. It imports nothing from this app — not the models, not `api`, not `urlguard` — so the
rules below can be read and tested without a database. `ProjectSiteOrigin` calls it from
`save()`, `origin_claim` calls it to refuse a bad pattern, and `extension_auth.resolve_origin`
calls it to match. One implementation, three callers.

WHY WILDCARDS EXIST. A preview host is not one origin, it is a family: `uf-1234.example.com`,
`uf-1236.example.com`, one per branch, none of them known when the project is set up. Claiming
them one at a time is not a workflow, it is a chore that never ends, and every unclaimed one
is a Build that 404s.

THE SHAPE, and every clause of it is a refusal of something worse:

  * `*` IS THE LEFTMOST LABEL, WHOLE, AND ONLY THERE. `https://*.example.com` — never
    `uf-*.example.com`, never `*.*.example.com`, never `https://*`. This is TLS's rule and CORS's
    rule, and it is what makes "does this host match" answerable by counting labels rather
    than by running a regex over a hostname an attacker chose.
  * THE SCHEME AND THE PORT ARE EXACT. `https://*.example.com` does not match
    `http://a.example.com`, and it does not match `https://a.example.com:8443`. An origin is a
    (scheme, host, port) triple (RFC 6454) and a wildcard is about the HOST alone; letting it
    blur the other two would mean a claim on a public site quietly covered someone's local
    dev server on the same name.
  * IT MATCHES EXACTLY ONE LABEL, never a dot. `*.example.com` covers `uf-1234.example.com` and does
    NOT cover `a.b.example.com`. Multi-level coverage is a different, larger claim and it should
    have to be asked for.
  * AT LEAST TWO LABELS MUST REMAIN. `*.example.com` is allowed; `*.so` and `*.com` are not.
    That is a structural floor, not a public-suffix list — see the honesty note below.
  * IT NEVER MATCHES THE BARE DOMAIN. `*.example.com` does not cover `example.com`; that is a
    separate origin and needs its own claim. A wildcard is about subdomains.

WHAT MAKES ANY OF THIS SAFE, and it is not a rule about wildcards.

A SITE ORIGIN IS A WORKSPACE BOUNDARY, ALWAYS — see `ProjectSiteOrigin`. Claims used to be
globally unique when the host was public and scoped per workspace only when it was private
(D-A3 phase 2). Every claim is scoped now, and that is what makes wildcards possible at all
rather than a land-grab: under a global rule, whoever asked first for `*.vercel.app`,
`*.pages.dev`, `*.github.io` or `*.onrender.com` would have received every other customer's
preview deploys that nobody had claimed exactly, and nothing in this repo can tell a shared
host from a domain the claimant owns — there is no public suffix list here, and a hand-kept
denylist of shared hosts is a gate that passes silently the day somebody launches the next
one.

Scoped, none of that is reachable. Two workspaces may both hold `*.example.com`, or both hold
`https://acme.com`; each resolves only for its own members, and neither can receive the
other's builds. Tenancy was never protected by the uniqueness — it is protected by
`Project.access_q`, which `resolve_origin` applies before anything here is consulted. What
global uniqueness actually bought was a claim on a NAME across all of Varic, and the cost of
that was squatting: one account could permanently deny a domain to the customer who owns it.

The two-label floor below is therefore a guard against sloppiness rather than against theft —
`*.co.uk` is not the disaster it would be under a global claim, because it grants its holder
nothing outside their own workspace.

A wildcard that claims a domain ACROSS Varic would need ownership proof, and the column for
it already exists: `verified_at`, "NULL until a DNS/meta-tag challenge actually proved
ownership". That is what a global claim should require if one is ever wanted again.
"""

WILDCARD = '*'
#: A wildcard must leave at least this many labels behind it — `*.example.com` is two.
MIN_LABELS_AFTER_STAR = 2


class PatternError(ValueError):
    """The pattern cannot be claimed. Its message is shown to the claimant verbatim."""


def is_wildcard(origin: str) -> bool:
    """Whether `origin` is a pattern rather than a single origin. Cheap and total."""
    return f'//{WILDCARD}.' in origin


def split_star(origin: str) -> tuple[str, str] | None:
    """`https://*.example.com` -> `('https://', 'example.com')`, or None when there is no leading star.

    Returned as the two halves the caller actually needs — the prefix up to and including
    `//`, and the base host+port — so no caller re-parses the string a second way.
    """
    marker = f'//{WILDCARD}.'
    at = origin.find(marker)
    if at == -1:
        return None
    return origin[: at + 2], origin[at + len(marker) :]


def assert_pattern(origin: str) -> None:
    """Raise `PatternError` when `origin` uses `*` in a way that is not claimable.

    Runs on ANY origin, not just wildcards: a `*` anywhere other than the one legal place is
    a refusal, and saying so is what stops `uf-*.example.com` being stored as a literal hostname
    that can never match a real page.
    """
    if WILDCARD not in origin:
        return
    split = split_star(origin)
    if split is None:
        raise PatternError(
            f"'{origin}' can't be claimed. A wildcard has to be the whole first label — "
            f"'https://*.example.com' — not part of one."
        )
    _, base = split
    if WILDCARD in base:
        raise PatternError(
            f"'{origin}' can't be claimed. Only one wildcard is allowed, and it has to be "
            f"the first label — 'https://*.example.com'."
        )
    host = base.split(':', 1)[0]
    labels = [label for label in host.split('.') if label]
    if len(labels) < MIN_LABELS_AFTER_STAR:
        raise PatternError(
            f"'{origin}' covers too much. A wildcard needs a domain under it — "
            f"'https://*.example.com' works, 'https://*.com' doesn't."
        )


def matches(pattern: str, origin: str) -> bool:
    """Whether the concrete `origin` is covered by `pattern`.

    BOTH ARE ALREADY NORMALIZED — same lowercasing, same punycode, same default-port
    stripping (`ProjectSiteOrigin.normalize`). Comparing anything else here would be a second
    spelling rule beside the one the unique constraints are built on, which is exactly the
    near-miss hazard that function's docstring is about.

    A non-wildcard pattern matches only itself, so one call answers both cases and no caller
    has to branch first.
    """
    if pattern == origin:
        return True
    split = split_star(pattern)
    if split is None:
        return False
    prefix, base = split
    if not origin.startswith(prefix):
        return False
    rest = origin[len(prefix) :]
    # SCHEME AND PORT EXACT: the tail after the wildcard label must be the pattern's base,
    # byte for byte, and that carries the port with it.
    if not rest.endswith(f'.{base}'):
        return False
    label = rest[: -len(base) - 1]
    # EXACTLY ONE LABEL, and a non-empty one: `*.example.com` covers `a.example.com`, not
    # `a.b.example.com` and not `.example.com`.
    return label != '' and '.' not in label and ':' not in label


def specificity(pattern: str) -> tuple[int, int]:
    """Sort key for choosing among several matching patterns — HIGHER WINS.

    `(exact, labels)`. An exact claim always beats a wildcard, because it is a statement
    about one host and the wildcard is a statement about a family. Among wildcards the longer
    base wins, so `*.example.com` loses to `*.eu.example.com` for `a.eu.example.com` — the more specific
    claim is the one its holder was more deliberate about.
    """
    split = split_star(pattern)
    if split is None:
        return (1, 0)
    _, base = split
    return (0, len([label for label in base.split(':', 1)[0].split('.') if label]))
