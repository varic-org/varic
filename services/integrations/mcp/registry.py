"""Which presets exist: every module in this package exposing `PRESET`. Same rule as
`database/registry.py` — no list, a scan — and the same shape: a lookup reads the scan it
made, never the shared dict another thread may be refilling."""

from ..discover import discover
from .base import Preset

PRESETS: dict[str, Preset] = {}


def presets() -> dict[str, Preset]:
    """A fresh scan — the caller's own dict, sorted by id."""
    found = discover(__package__, 'PRESET', Preset)
    PRESETS.clear()
    PRESETS.update(found)
    return found


def preset_for(preset_id: str) -> Preset | None:
    return presets().get(preset_id)


def preset_ids() -> list[str]:
    return list(presets())


def guide_for(preset_id) -> str:
    """The preset's ONE line on how to ask its server well (CubeAPM: LogsQL, PromQL, a time
    range) — what `llm_core.sources.source_line` ADDS to the server's own words, never puts in
    their place. '' for no preset, an unknown one, or one with nothing to add."""
    if not isinstance(preset_id, str) or not preset_id:
        return ''
    preset = preset_for(preset_id)
    return preset.guide if preset is not None else ''
