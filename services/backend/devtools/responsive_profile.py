"""The responsive profile under its backend name: this module IS
`rulebook_core.responsive_profile` (a `sys.modules` alias)."""

import sys

from rulebook_core import responsive_profile as _core

sys.modules[__name__] = _core
