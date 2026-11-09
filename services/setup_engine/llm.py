"""What setup needs to know about models, and nothing else.

This module used to be the two forced-schema calls behind the v1 planner -- plan blind, then
execute -- which was deleted on 2026-09-20 having never once produced a working setup. What the
v2 agent needs from here is only the name of the cheap model and a way to say "no model can be
reached" out loud, so that is all this is.

The old docstring carried a careful account of when "schema-forced" was true and when it was
only contracted. It went with the calls it described. If a forced-schema path ever comes back,
that account has to come back with it -- it was the honest half of a claim that was false on
most installs.
"""

from __future__ import annotations

import logging

from llm_core.catalog import ladder as _ladder
from llm_core.runtime.scrub import NO_AI, AuthoredRefusal

log = logging.getLogger('setup_engine.llm')


class PlannerUnavailable(AuthoredRefusal):
    """No model can be reached. Said by name rather than degraded into a stub plan.

    An `AuthoredRefusal` (still a RuntimeError) so the one clause that passes a written-
    for-a-person sentence through covers this and the credential family together, instead
    of a tuple of type names that a fourth sibling would silently fall out of."""


#: A setup with no model named and none to infer: refused, never run on a vendor nobody chose.
NO_MODEL = NO_AI

#: Messages that ended without a verified result before setup moves to the stronger model.
STEP_UP_AFTER = 2


def setup_model(project=None, providers=None) -> str:  # noqa: ARG001 -- the seam tests name
    """The model setup starts on: the middle tier of the provider the project connected
    (`llm_core.catalog.ladder`). `providers` is that project's connected providers; none
    given is no model at all, '' -- never a vendor nobody chose.

    It was the cheap lane until 2026-10-08. Five live runs on one Django + Next.js repo are
    the evidence that moved it: on the cheap model the agent looped on restarts, set
    `SECRET_KEY` where it had been told `DJANGO_SECRET_KEY`, ignored steering, and passed its
    own run on a page that answers without signing in.
    """
    return _ladder.ladder('setup', providers)[0] or ''


def stronger_model(model: str) -> str:
    """The same provider's best model, for a setup that keeps failing; '' when `model` is
    already it or the catalog does not know."""
    try:
        return _ladder.stronger(model)
    except Exception:  # noqa: BLE001 — no step up is not a failure
        return ''
