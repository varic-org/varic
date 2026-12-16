"""The MCP presets — one server the Integrations tab offers as a card, one file each.

A preset is FACTS, no code: the address, how the token travels, what the help says, the
words Browse's search matches (`base.py`). The row a user saves from a preset is an ordinary
by-address MCP connection — `{transport, url, headers}` plus the `preset` id beside `url`;
the one thing downstream reads off that id is the preset's `guide` line for the model
(`guide_for`). Otherwise the preset only spares the user the vendor's docs.

ADDING A PRESET IS ONE FILE. Drop `<vendor>.py` in this package exposing
`PRESET = Preset(...)` and it is registered: `preset_ids()` walks the package, and the
catalog both planes serve (`integrations.catalog`) offers it the next time it is asked.
"""

from .base import Preset
from .registry import PRESETS, guide_for, preset_for, preset_ids

__all__ = ['PRESETS', 'Preset', 'guide_for', 'preset_for', 'preset_ids']
