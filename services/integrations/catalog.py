"""What this package can serve, described for the UI — ONE function, both planes.

`GET /api/devtools/projects/<id>/integrations/catalog/` returns exactly this on the cloud
(`devtools/api/integrations_catalog.py`) and on the desktop (`orchestrator/web_integrations.py`),
so the Integrations tab's engine picker and preset cards are never a hand-kept list in
TypeScript that drifts from the connectors that actually run. An engine is described by the
three fields a form needs; a preset is described whole, because every field of it is copy.
"""

from dataclasses import asdict

from .database import engine_for, engine_ids
from .hosted import hosted
from .mcp import preset_for, preset_ids
from .tracker import trackers


def describe() -> dict:
    engines = [engine_for(i) for i in engine_ids()]
    return {
        'engines': [{'id': e.id, 'name': e.name, 'default_port': e.default_port} for e in engines],
        'presets': [_preset(preset_for(i)) for i in preset_ids()],
        # Servers Varic RUNS for a connection (MongoDB's), offered beside the engines.
        'hosted': [{'id': h.id, 'name': h.name} for h in hosted().values()],
        # Which connections read and create issues: a tracker riding a preset's connection,
        # or (`preset` '') the GitHub one.
        'trackers': [
            {'id': t.id, 'name': t.name, 'preset': t.preset, 'needs': t.needs}
            for t in trackers().values()
        ],
    }


def _preset(preset):
    # A list, not the dataclass's tuple: the answer is JSON on both planes.
    return {**asdict(preset), 'auth_modes': list(preset.auth_modes)}
