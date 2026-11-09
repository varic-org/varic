"""integrations — every connector a workflow step can spend, one folder per kind.

`database/` holds one file per engine (`postgres.py`, …) behind a registry that discovers
them; `mcp/` holds one file per preset the Integrations tab offers as a card. `catalog.py`
describes both for the UI, and both planes serve it at the same path.

Plane-agnostic: no Django, no FastAPI, no orchestrator — `test_integrations_purity.py` is
what makes that a property. Same four import contexts as the other shared packages:
services/ on sys.path (repo), Django's settings append, the backend image's /app copy, and
the desktop bundle's Resources/py.
"""
