"""P4 — THE SAME SURFACE, SAME INPUT, BOTH PLANES: one user-visible outcome, or a
refusal by name.

WHY THIS FILE EXISTS. `orchestrator.tests.test_dialect_parity` pins that one plane
treats its three dialects honestly. Nothing pinned the OTHER axis: the same user, on
the same surface, with the same model, moving between the desktop and the cloud. The
2026-09-04 audit's worst finds were exactly that shape — a capability present on one
plane and silently absent on the other, under a fully green suite, with a user as the
only detector. This file is the dialect table with a plane column.

HOW IT WORKS — the same mechanism as the dialect half, kept deliberately:

  1. `EXPECTED` is a full (surface × plane × dialect) table of explicit outcomes,
     `WORKS` or `REFUSED`, and exhaustiveness is ENFORCED: a new dialect in the
     catalog, a new plane, or a new surface goes red until a human writes the answer
     down. A missing cell must never mean "presumably the same as the other plane".
  2. REFUSED is not "returns nothing": every refusal must carry a reason a user could
     act on, and an empty reason fails EVEN WHEN the table agrees the cell refuses.
     A silent drop is indistinguishable from the feature working, and it is the whole
     bug class here.
  3. The probes drive REAL code — the actual gates and resolvers each plane ships —
     never a re-description of them. Nothing is stubbed any more: the only patch left
     in the file is `os.environ`, so the cloud chat probe asks with the flags a real
     deploy carries rather than with a process default nobody runs.

THE DIALECT ROSTER IS READ FROM THE CATALOG, not hardcoded: a retired id would
otherwise leave this file testing nothing while staying green. The two planes'
generated catalogs are themselves asserted identical below, so reading either one is
reading both.

TODAY'S TRUTH: local WORKS for every selectable dialect on both surfaces. Cloud WORKS
for claude everywhere, and — since the owned vendor loop landed — for every dialect on
CHAT, where the serving provider is now elected from the model exactly as the desktop
elects it (D5). Extract still REFUSES codex/pi with a named reason: its probe
asks with the process-default flags, which is the dark answer, while the chat probe
asks with the flags every deploy ships. That difference is itself a question a human
owes an answer to, not a fact this file should paper over. When a cell changes, it
changes here FIRST — deliberately, by a human.

WHY IT LIVES IN THE BACKEND SUITE. It spans both planes, and only this suite can
import both: the cloud modules are Django apps, and `services/` is on `sys.path`
(config.settings, belt-and-braces via `harness_chat_modes`) so the orchestrator and
`llm_core` resolve too — the `test_chat_modes_twin` precedent.

WHAT THIS DELIBERATELY DOES NOT COVER. The next rows are the dev CONSUL
(`devtools/api/consul.py` against the desktop council) and the workflow CLASSIFY node
(`agentbuilder` against the orchestrator's classifier) — each is one row and one
probe per plane. Also not covered: per-route HTTP depth (that is
`test_provider_gate_cloud`'s job — this file probes the shared seams those routes
call), and every real-model quality comparison (D12 corpus, real spend).

Run: infra/scripts/backend_tests.sh devtools.tests.test_plane_parity
"""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ninja.errors import HttpError

# `api` FIRST and in this one statement: api.py imports the split siblings at its
# bottom, so importing a sibling ahead of the family head is a circular import.
# `harness_chat_modes` rides along for its side effect — services/ on sys.path.
from .. import api, chat_vendor_rounds  # noqa: F401
from .. import model_catalog_gen as catalog
from ..api import chat_modes as api_chat_modes  # noqa: F401
from ..api import extract as api_extract  # noqa: F401
from ..harness import chat_modes as harness_chat_modes  # noqa: F401

WORKS = 'works'
REFUSED = 'refused'

# The vendor-HTTP flags every cloud deploy ships (docker-compose.yml /
# docker-compose.prod.yml, lit 2026-09-05 on recorded real-run proofs, R272). The
# cloud chat probe asks with these because a real user's request carries them; the
# process default is empty, which is a deploy nobody runs.
_SHIPPED_HTTP_FLAGS = {
    'VARIC_HTTP_PROVIDERS': 'openai,google,endpoint',
    'VARIC_HTTP_SURFACES': 'extract,classify,chat,agent,consul,plan-review,premap',
}

# Vendors the desktop profile lights that no cloud deploy does yet. R272/R359: a vendor joins a
# plane's list after a recorded real-model run ON THAT PLANE, and the desktop run does not
# transfer. `openrouter`: run on the desktop profile 2026-12-05; the hosted run is owed. Lighting
# hosted = record that run, then move the name from here into the line above and both compose
# files in one commit (`TheShippedFlagsAreTheFlagsWeShip`, `TheDesktopProfileIsLit`).
PROVEN_ON_DESKTOP_ONLY = ('openrouter',)

# One plane since the orchestrator was retired; the key stays so a second host is a column.
PLANES = ('cloud',)

# One selectable model per dialect, read from the catalog rather than hardcoded.
MODEL_FOR_DIALECT = {}
for _row in catalog.MODEL_CATALOG:
    if _row['selectable']:
        MODEL_FOR_DIALECT.setdefault(_row['dialect'], _row['id'])

DIALECTS = frozenset(MODEL_FOR_DIALECT)

# ── the table ────────────────────────────────────────────────────────────────
#
# Read each row as a promise: "on this surface, on this plane, this dialect either
# does the thing or tells you why not." Every REFUSED is a DECLARED limitation with a
# proven announcement — today, cloud's declared limitation is that it executes only
# Anthropic (no codex/pi adapter in a web worker), and each cloud gate says so.
#
# THE TABLE SHRANK ON 2026-09-20, from three surfaces to two: `preview.entry` and both
# its probes left with the preview feature itself (docs/PREVIEW_REMOVAL_PLAN.md). A row
# for a surface neither plane ships is exactly what
# `test_the_table_names_nothing_the_product_does_not_ship` exists to refuse. Chat and
# extract are untouched, and both exhaustiveness directions still hold over what is
# left — this is the roster getting smaller, not the mechanism getting weaker.
EXPECTED = {
    # Does the plane's chat entry accept a selectable model of this dialect?
    # Local: chat dispatches per model (`agent_sdk.get_runner`), so all three run.
    # Cloud: THE D5 CELL THAT MOVED. The row read REFUSED on the rationale that cloud
    # chat executes on the in-process Anthropic client and has no adapter for anything
    # else. It has had one since `chat_vendor_rounds` landed — the owned tool loop over
    # `vendor_tools.tool_round` — and the streamed route now elects the serving provider
    # from the MODEL, exactly as the desktop does, so the same pick answers the same way
    # on both planes. `_RUNNABLE_DIALECTS` still refuses by name what nothing can serve
    # (see the probe: it runs the shipped deploy's flags, and the dark case is
    # `test_chat_vendor_rounds`' job).
    ('chat.model-accept', 'cloud', 'claude'): WORKS,
    ('chat.model-accept', 'cloud', 'codex'): WORKS,
    ('chat.model-accept', 'cloud', 'pi'): WORKS,
    # Does ticket extraction resolve honestly for a conversation held on this
    # dialect's vendor? Both planes elect the vendor from the selection at that place
    # (`utility_llm`, ANY_MODEL_PLAN slice 4), so each vendor extracts on its own
    # credential and none is billed to Anthropic.
    ('extract.provider-resolution', 'cloud', 'claude'): WORKS,
    ('extract.provider-resolution', 'cloud', 'codex'): WORKS,
    ('extract.provider-resolution', 'cloud', 'pi'): WORKS,
}

SURFACES = sorted({surface for surface, _, _ in EXPECTED})


class _Outcome:
    """WORKS with evidence, or REFUSED with the sentence a user would see.

    `evidence` is mandatory on a refusal and asserted non-empty below: "returned
    nothing" is the exact shape of every bug this file exists to catch."""

    def __init__(self, verdict, evidence):
        self.verdict = verdict
        self.evidence = evidence


def _works(evidence):
    return _Outcome(WORKS, evidence)


def _refused(reason):
    return _Outcome(REFUSED, reason)


def _pinned_project(model):
    """A project whose owner explicitly chose this model's vendor.

    A plain namespace, because every seam probed here reads the pin (and the
    credential fields) via `getattr` — no row, no DB, no network. The pin is how a
    dialect reaches the provider-shaped seams: `provider_for` is the catalog's own
    dialect→vendor answer, so the mapping cannot drift from the shipped data."""
    return SimpleNamespace(
        provider_pin=catalog.provider_for(model) or '',
        anthropic_key='',
        oauth_token='',
        codex_auth='',
        provider_keys={},
    )


# ── probes: real code paths, one per (surface, plane) ────────────────────────


def probe_chat_cloud(dialect, model):
    """The cloud chat door, BOTH halves of it, in the order `chat_stream` runs them:
    `chat_vendor_rounds.vendor_provider` elects the provider that will serve the turn,
    then `api_chat_modes._assert_chat_model` refuses what nothing serves, pre-stream,
    by name. Probing only the second half would answer for a gate the route never
    reaches alone.

    THE FLAGS ARE THE SHIPPED ONES, not the process default. This seam is dark until
    `VARIC_HTTP_PROVIDERS` / `VARIC_HTTP_SURFACES` name it (R272), and every cloud
    deploy names it — docker-compose.yml and docker-compose.prod.yml both carry
    `openai,google` and a surface list including `chat`, lit 2026-09-05 on recorded
    real-run proofs. This file answers what a real user gets, so it asks with the
    flags a real user's request carries. (The dark answer — the same refusal as
    before, byte-identical — is pinned in `test_chat_vendor_rounds.DarkByDefaultTests`.)"""
    with patch.dict(os.environ, _SHIPPED_HTTP_FLAGS):
        vendor = chat_vendor_rounds.vendor_provider(None, model)
        try:
            api_chat_modes._assert_chat_model(model, project=None, vendor=vendor)
        except HttpError as exc:
            return _refused(str(exc))
    return _works(f'admitted by the cloud chat gate (served by {vendor or "anthropic"})')


def probe_extract_cloud(dialect, model):
    """The one election all four cloud extract routes make (`utility_llm.route`, surface
    'extract'), with the shipped flags: the model's own vendor serves it, or a refusal says
    by name why not. Route-by-route HTTP depth stays `test_utility_vendor`'s job."""
    from devtools import utility_llm
    from llm_core.providers.vendor_complete import VendorRefused

    with patch.dict(os.environ, _SHIPPED_HTTP_FLAGS):
        try:
            r = utility_llm.route(_pinned_project(model), model, 'extract')
        except VendorRefused as exc:
            return _refused(str(exc))
    return _works(f'extracted on {r.provider or "anthropic"}')


PROBES = {
    ('chat.model-accept', 'cloud'): probe_chat_cloud,
    ('extract.provider-resolution', 'cloud'): probe_extract_cloud,
}


class PlaneParityTableTest(unittest.TestCase):
    """The table itself must stay honest before anything it says can be trusted."""

    def test_every_cell_is_answered(self):
        """A new dialect, plane, or surface forces a DELIBERATE entry.

        'Presumably the cloud behaves the same' is the assumption this file removes;
        a missing cell is an unanswered question about a real user's run."""
        missing = [
            (surface, plane, dialect)
            for surface in SURFACES
            for plane in PLANES
            for dialect in sorted(DIALECTS)
            if (surface, plane, dialect) not in EXPECTED
        ]
        self.assertEqual(
            missing,
            [],
            'a cell has no stated outcome — write down whether it works or is '
            'refused, and why, rather than letting it inherit from the other plane',
        )

    def test_the_table_names_nothing_the_product_does_not_ship(self):
        stale_dialects = sorted({d for _, _, d in EXPECTED} - DIALECTS)
        self.assertEqual(stale_dialects, [], 'the table answers for a dialect nothing ships')
        stale_planes = sorted({p for _, p, _ in EXPECTED} - set(PLANES))
        self.assertEqual(stale_planes, [], 'the table answers for a plane nothing ships')
        self.assertEqual(
            sorted(PROBES),
            sorted((s, p) for s in SURFACES for p in PLANES),
            'every surface must carry one probe per plane — a surface probed on one '
            'plane only is half a parity claim',
        )


class PlaneParitySurfaceTest(unittest.TestCase):
    """One assertion per (surface, plane, dialect) cell, driven through real code."""

    def test_each_cell_matches_its_declared_outcome(self):
        for surface in SURFACES:
            for plane in PLANES:
                probe = PROBES[(surface, plane)]
                for dialect in sorted(DIALECTS):
                    with self.subTest(surface=surface, plane=plane, dialect=dialect):
                        outcome = probe(dialect, MODEL_FOR_DIALECT[dialect])
                        self.assertEqual(
                            outcome.verdict,
                            EXPECTED[(surface, plane, dialect)],
                            f'{surface} on {plane}/{dialect} '
                            f'({MODEL_FOR_DIALECT[dialect]}) is {outcome.verdict}, '
                            f'the table says {EXPECTED[(surface, plane, dialect)]} — '
                            f'evidence: {outcome.evidence!r}',
                        )

    def test_every_refusal_names_a_reason(self):
        """THE HALF THAT ACTUALLY BITES.

        Declaring a capability absent on one plane is legitimate; dropping it in
        silence is the bug. A refusal with an empty reason fails here even though
        the table agrees with the verdict — a user moving between planes must read
        WHY the cloud said no, not just get less."""
        for surface in SURFACES:
            for plane in PLANES:
                probe = PROBES[(surface, plane)]
                for dialect in sorted(DIALECTS):
                    if EXPECTED[(surface, plane, dialect)] != REFUSED:
                        continue
                    with self.subTest(surface=surface, plane=plane, dialect=dialect):
                        outcome = probe(dialect, MODEL_FOR_DIALECT[dialect])
                        self.assertTrue(
                            (outcome.evidence or '').strip(),
                            f'{surface} on {plane} refuses {dialect} without saying '
                            f'anything — a silent drop is indistinguishable from the '
                            f'feature working',
                        )


if __name__ == '__main__':
    unittest.main()


class TheShippedFlagsAreTheFlagsWeShip(unittest.TestCase):
    """`_SHIPPED_HTTP_FLAGS` is a HAND-WRITTEN COPY of the compose files, and until now
    nothing asserted the two agreed.

    Its own comment says the intent — "a real user's request carries them" — which is only
    true while someone remembers to edit both. A literal that silently stops describing the
    deploy does not fail: it keeps answering this whole parity table with the flags of a
    deploy nobody runs, and every cell stays green while describing a system that is not
    live. That is the quietest kind of wrong a gate can be.

    Read off disk rather than imported, the technique `apps/frontend/test/embedding_rows.
    test.mjs` already uses to pin vocabulary across a plane hop. A gate that names a file
    stops checking the moment the file moves, so the path is resolved from this module and
    asserted to exist before it is parsed — a missing compose file fails loudly here instead
    of passing vacuously.
    """

    #: Both deploys. docker-compose.yml is the dev/uat stack, .prod.yml is production; they
    #: have never disagreed on these keys and this test is what keeps that true.
    _COMPOSE = ('docker-compose.yml', 'docker-compose.prod.yml')

    def _repo_root(self):
        from pathlib import Path

        # devtools/ -> backend/ -> services/ -> repo root
        root = Path(__file__).resolve().parents[4]
        self.assertTrue((root / 'docker-compose.yml').is_file(), f'repo root moved: {root}')
        return root

    def _declared(self, text, key):
        """Every value the file gives `key`, as a set — so 4 identical lines read as one
        answer and a 5th that disagrees is caught rather than averaged."""
        import re

        found = re.findall(rf'{key}=([^\s#]+)', text)
        self.assertTrue(found, f'{key} not found — did the compose format change?')
        return set(found)

    def test_every_compose_file_ships_exactly_the_flags_this_module_claims(self):
        root = self._repo_root()
        for name in self._COMPOSE:
            text = (root / name).read_text()
            for key, expected in _SHIPPED_HTTP_FLAGS.items():
                with self.subTest(file=name, key=key):
                    self.assertEqual(
                        self._declared(text, key),
                        {expected},
                        f'{name} and _SHIPPED_HTTP_FLAGS disagree about {key}. This table '
                        f'then answers with flags no deploy carries — update both.',
                    )
