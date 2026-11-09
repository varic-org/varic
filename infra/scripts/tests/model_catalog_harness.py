"""Leaf fixture for the `test_model_catalog_*` family (QM_SLICE_3_CATALOG.md).

Two things every sibling needs and none of them may compute twice: the repo paths
(`ROOT` is what locates `infra/scripts/gen_model_catalog.py`, so the `--check`
lockstep still resolves the generator after the move) and the loader for the
backend's generated copy.

This module imports nothing from its own family, so no sibling can form a cycle,
and it is not a `test_*` module, so discovery does not collect it.
"""

import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SERVICES = os.path.join(ROOT, 'services')
sys.path.insert(0, SERVICES)


def _load_backend_gen():
    """Import the backend's generated copy WITHOUT importing Django's devtools
    package — the module is pure stdlib, so load it straight off its path."""
    path = os.path.join(SERVICES, 'backend', 'devtools', 'model_catalog_gen.py')
    spec = importlib.util.spec_from_file_location('backend_model_catalog_gen', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
