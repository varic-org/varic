from django.db import models

from core.models import TimestampedModel

from ... import origin_match
from ...urlguard import UrlGuardError, canonical_host, is_private_host, validate_url


class ProjectSiteOrigin(TimestampedModel):
    """The origin → project map (CHROME_EXTENSION_ARCHITECTURE §2.1).

    THIS IS AN AUTHORIZATION BOUNDARY, NOT A LOOKUP CONVENIENCE. The extension token
    identifies a HUMAN, not a project; `site.origin` is what selects the project the
    build is filed against. Without this table a token belonging to workspace A could
    file a PR against workspace B's repo simply by asserting an origin.

    **PUBLIC origins are unique GLOBALLY; PRIVATE ones per scope** (D-A3 phase 2,
    migration 0105 — superseding the original global-unique-for-everything, whose
    reasoning stands for public origins: since origin→project IS how the request is
    authorized, two workspaces both claiming `https://app.acme.com` is a conflict to
    REJECT loudly at claim time, not an ambiguity to resolve at ingest time by guessing
    which claimant the caller meant). For `http://localhost:3000` the global unique was
    instead a permanent platform-wide denial — the first workspace to claim the most
    obvious dev-time origin owned it for every customer forever — so private origins
    (`urlguard.is_private_host`) are unique per `scope_key` via the two conditional
    constraints below. `scope_key` is denormalized rather than a plain
    unique_together over workspace because `Project.workspace` is NULLABLE (see
    project.py — nullable only so the 0079 backfill could run in three steps) and a
    unique_together over a nullable column does not constrain NULL rows at all in
    Postgres. Ingest disambiguates identical private rows by the caller's access plus
    the packet's project_hint (`extension_auth.resolve_origin`).

    SOFT DELETE: origin rows are RELEASED when a project is soft-deleted
    (api_projects.delete_project, same transaction — REVERSED after the original
    keep-for-restore behavior was hit live). The unique constraints
    below cannot see deleted_at, so a kept row squatted the globally-unique public
    origin for the whole purge grace window, 409-blocking the successor claim — and a
    claim is an authorization SLOT, not recoverable data: restore has no UI, and a
    restored project can re-claim in seconds. The claim route additionally reaps any
    pre-fix stray whose holder is soft-deleted (origin_claim.claim). Ingest
    still carries its OWN `deleted_at__isnull=True` guard — belt and braces for a
    stray inside the window between delete and reap.
    """

    # CASCADE: this row is derived entirely from the project and has no meaning without
    # it. RESTRICT/PROTECT would make purge_deleted_projects fail on any project that
    # ever had an origin, and a dangling row would keep a domain claimed forever against
    # the uniqueness constraints below — permanently blocking any other workspace from claiming
    # it, with no UI anywhere that could delete the orphan.
    project = models.ForeignKey('Project', on_delete=models.CASCADE, related_name='site_origins')
    # Scheme + host + optional port, normalized (see `normalize`). The db_index is
    # load-bearing rather than decorative — it is hit once per submitted build, before
    # anything else happens. Uniqueness moved to the two conditional constraints in
    # Meta; the plain index stays because the partial unique indexes those create do
    # not cover the unconditional equality lookup on the ingest hot path.
    origin = models.CharField(max_length=500, db_index=True)
    # Computed in save() from the host via `urlguard.is_private_host` — NEVER set by a
    # caller. Selects which of the two uniqueness constraints below governs the row.
    is_private = models.BooleanField(default=False)
    # The uniqueness scope for private origins: `w{workspace_id}`, falling back to
    # `u{owner_id}` for the nullable-workspace projects (see the docstring). Computed in
    # save(), NEVER set by a caller. HAZARD: this is a denormalized copy, so a project
    # that later MOVES workspace (or a workspaceless project that gains one, 0079-style)
    # keeps its stale scope_key until the row is re-saved — its private claims stay
    # keyed to the old scope. No such move path exists today; whoever builds one owes
    # a re-save of the project's site_origins.
    scope_key = models.CharField(max_length=64)
    # Branch the extension defaults to for this domain (plan D4: default main,
    # user-selectable, remembered per domain). The extension may override per build.
    # BLANK MEANS "FOLLOW THE PROJECT". It defaulted to 'main', and since every reader does
    # `origin_row.default_branch or project.default_branch`, that literal outranked the real
    # project default for every row nobody explicitly set — which is every row, because there
    # is no route that can set it. See `origin_claim.claim`.
    default_branch = models.CharField(max_length=200, blank=True, default='')
    # Set when ownership of the domain was actually proven (DNS/meta-tag challenge).
    # NULL = claimed but unverified, which is all v1 does; the column exists now so the
    # verification story is a backfill rather than a migration on a hot table later.
    verified_at = models.DateTimeField(null=True, blank=True)
    # SET_NULL, not CASCADE: deleting the human who typed the domain in must not silently
    # revoke the whole workspace's mapping and break every extension install pointed at it.
    created_by = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )

    class Meta:
        ordering = ['origin']
        constraints = [
            # ONE RULE, AND IT IS THE WHOLE TENANCY STORY: an origin is claimable once per
            # workspace, and a workspace's claim says nothing about anyone else's.
            #
            # THIS REPLACED A GLOBAL RULE. Public origins used to be unique across all of
            # Varic and only private ones were scoped. Two things were wrong with that. It
            # made wildcards unshippable — `*.vercel.app` on a global rule captures every
            # other customer's preview deploys, and there is no public suffix list here to
            # tell a shared host from a domain the claimant owns. And it was never what
            # protected tenancy: `resolve_origin` applies `Project.access_q` before it
            # consults a single row, so a claim has only ever been reachable by its own
            # workspace's members. What global uniqueness actually bought was SQUATTING — one
            # account permanently denying a domain to its real owner.
            #
            # `is_private` is no longer part of any constraint. The column stays because it
            # records what the host IS and the refusal copy still reads it; it just no
            # longer decides who may hold a name.
            models.UniqueConstraint(fields=['scope_key', 'origin'], name='unique_origin_per_scope'),
        ]

    def __str__(self):
        return f'{self.origin} → {self.project_id}'

    # RFC 6454 §4: the default port is not part of a serialized origin. `location.origin`
    # in a browser omits it, so `https://app.acme.com:443` and `https://app.acme.com` are
    # the same subject arriving under two spellings.
    DEFAULT_PORTS = {'http': 80, 'https': 443}

    @staticmethod
    def normalize(origin: str) -> str:
        """A wildcard is normalized by its BASE, then the star is put back.

        `*` is not a hostname and every screen below would refuse it — `urlsplit` would hand
        it through, `canonical_host` would fail IDNA on it, and the row would store a
        spelling no page can ever produce. So the leftmost `*.` is held aside, the rest goes
        through exactly the collapsing every other origin gets (lowercase, punycode, default
        port, trailing root label), and the star is re-attached. That is what keeps
        `https://*.EXAMPLE.com.` and `https://*.example.com` one row rather than two.
        """
        split = origin_match.split_star((origin or '').strip())
        if split is None:
            return ProjectSiteOrigin._normalize_plain(origin)
        prefix, base = split
        # Rebuild without the star, normalize, then re-insert it as the first label.
        plain = ProjectSiteOrigin._normalize_plain(f'{prefix}{base}')
        at = plain.find('//')
        if at == -1:
            return plain
        return f'{plain[: at + 2]}{origin_match.WILDCARD}.{plain[at + 2 :]}'

    @staticmethod
    def _normalize_plain(origin: str) -> str:
        """scheme://host[:port], lowercased, no path/query/fragment, no trailing slash, no
        default port, no trailing DNS root label.

        Both sides must agree on ONE spelling or the unique constraint is decorative:
        `https://App.Acme.com/` and `https://app.acme.com` are the same authorization
        subject and must not be two rows.

        THE COLLAPSING IS A TENANT BOUNDARY, NOT TIDINESS. Every spelling this function
        fails to collapse is a separate claimable row, so a second workspace can claim a
        near-miss of a domain it does not own and quietly receive builds meant for the
        holder. Two such near-misses were live and both are browser-reachable spellings
        the browser itself produces: `https://app.acme.com:443` (explicit default port)
        and `https://app.acme.com.` (fully-qualified name with the root label — a real URL
        that resolves, and `location.origin` returns it verbatim on such a page).
        """
        from urllib.parse import urlsplit

        raw = (origin or '').strip()
        parts = urlsplit(raw)
        try:
            port = parts.port
        except ValueError:
            # urlsplit defers parsing the port until it is read, so a non-numeric one
            # (`https://h:abc`) raises HERE, on untrusted input, from inside the resolve
            # path. Unparseable ⇒ leave it alone: it matches no claim and 404s.
            return raw.rstrip('/').lower()
        if not parts.scheme or not parts.hostname:
            return raw.rstrip('/').lower()
        scheme = parts.scheme.lower()
        # ONE trailing dot, the DNS root label — not rstrip, which would also eat the
        # empty labels of a malformed `host..` that is not the same name at all.
        host = parts.hostname.lower()
        if host.endswith('.'):
            host = host[:-1]
        # AND PUNYCODE, because the browser has already done it. `urlsplit` performs no
        # domain-to-ASCII, but the WHATWG URL parser does — so `location.origin` on
        # `https://köln.de` is ALWAYS `https://xn--kln-sna.de`, and a designer who pasted the
        # unicode spelling out of their address bar into Settings stored a row the panel could
        # never match. The result was a permanent "Project not connected" with nothing in a log
        # to explain it (this route is deliberately not logged). Worse, `origin` is unique
        # GLOBALLY: the punycode spelling of a domain one workspace holds in unicode stayed
        # claimable by anyone else, permanently denying the real owner the only spelling that
        # works. `urlguard.canonical_host` already does exactly this step for the SSRF pin and
        # cites the same failure; this is that call, not a second implementation of it.
        try:
            host = canonical_host(host)
        except UrlGuardError:
            # Unrepresentable ⇒ leave it alone. It matches no claim and 404s, which is the
            # same answer every other unparseable shape above gets.
            return raw.rstrip('/').lower()
        # RE-BRACKET a v6 literal: `.hostname` strips the brackets, and without them the
        # rebuilt origin (`http://::1:3000`) is unparseable — so a v6 origin used to fall
        # through every later screen as "not a valid URL" instead of reaching the literal-IP
        # screen that owns it.
        netloc = f'[{host}]' if ':' in host else host
        if port and port != ProjectSiteOrigin.DEFAULT_PORTS.get(scheme):
            netloc = f'{netloc}:{port}'
        return f'{scheme}://{netloc}'

    def save(self, *args, **kwargs):
        from urllib.parse import urlsplit

        self.origin = self.normalize(self.origin)
        # resolve=False: syntactic + literal-IP screening only, matching the shape the
        # project-Settings caller uses. DNS at save time would make claiming a domain
        # depend on it resolving from THIS box at THIS moment, and the resolving guard
        # runs at every fetch anyway.
        # (validate_url already rejects any scheme other than http/https.)
        # A WILDCARD IS SCREENED THROUGH A PROBE, not waved past. `*` is not a hostname, so
        # every syntactic screen would either refuse it or — worse — accept it and store a
        # spelling no browser can produce. Substituting one ordinary label puts the pattern
        # through the SAME checks a concrete origin gets (scheme, credentials, literal IPs,
        # v4-mapped v6, the lot), which is the point: a wildcard must not be a way around
        # urlguard. `assert_pattern` has already refused the shapes that are not claimable.
        origin_match.assert_pattern(self.origin)
        probe = self.origin
        split = origin_match.split_star(self.origin)
        if split is not None:
            probe = f'{split[0]}wildcard.{split[1]}'
        validate_url(probe, resolve=False)
        # Both computed HERE so admin-created rows get them too — the admin was always
        # a way private rows could exist, which is why the 0105 backfill recomputes
        # rather than assuming is_private=False.
        # Read off the PROBE for the same reason it was validated there: `urlsplit` on a
        # starred host answers about `*`, not about the domain underneath it.
        self.is_private = is_private_host(urlsplit(probe).hostname or '')
        workspace_id = self.project.workspace_id
        self.scope_key = f'w{workspace_id}' if workspace_id else f'u{self.project.owner_id}'
        super().save(*args, **kwargs)
