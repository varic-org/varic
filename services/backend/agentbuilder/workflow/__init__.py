"""Generic workflow engine (Level 0 — Block 3).

The proof that the four frozen seams compose: a minimal executor that runs an
arbitrary DAG of NodeExecutors, resolving {{ ref }} bindings between them and
persisting a NodeRun per step. Level-1 fleshes the node types out.
"""

from .executor import run_workflow
from .nodes import STUB_NODES, ConstantNode, EchoNode
from .state import CycleError, topo_sort

__all__ = [
    'run_workflow',
    'topo_sort',
    'CycleError',
    'ConstantNode',
    'EchoNode',
    'STUB_NODES',
]
