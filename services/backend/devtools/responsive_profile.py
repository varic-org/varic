"""Shim — the profile's single source is services/rulebook_core/responsive_profile.py
(Phase E dedup, docs/private/CLICKABLE_TWIN_PLAN.md; this file was previously a byte-identical
mirror enforced by ResponsiveProfileMirrorTest). sys.modules alias ⇒ this IS the core
module. services/runner/responsive_profile.py remains a byte-copy pinned to the core
file (the runner deploys standalone and can't import this package)."""

import sys

from rulebook_core import responsive_profile as _core

sys.modules[__name__] = _core
