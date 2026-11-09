"""A batch that runs on the user's own server takes its tickets one at a time.

A self-hosted server (MLX, Ollama, vLLM on one GPU) answers parallel requests by batching
them on the same hardware: no faster in total, and each answer worse. Measured on a real run,
three tickets in parallel on one MLX server: all three pre-maps timed out and all three workers
degenerated into loops. Hosted vendors keep the batch's parallelism.

VARIC_OWN_SERVER_CONCURRENCY raises the cap for a server that really serves in parallel.
"""

import os
import sys

main = sys.modules['runner.main']

DEFAULT = 1
MAX_CHAINS = 4
#: A self-hosted thinking model reads and thinks far slower than a hosted vendor: the fixed
#: 180 s pre-map/review/fix limits cut a real MLX review mid-answer (S5-004, 2026-10-21).
SLOWDOWN = 4


def on_own_server(model_config: dict) -> bool:
    """Any role of this batch (worker, review, a pinned persona) on `endpoint/…`."""
    models = [model_config.get('worker'), model_config.get('review_model')]
    models += list((model_config.get('agent_models') or {}).values())
    prefix = main._catalog.ENDPOINT_PREFIX
    return any(isinstance(m, str) and m.startswith(prefix) for m in models)


def call_timeout(model, seconds: int) -> int:
    """`seconds` for a hosted model; SLOWDOWN times that on the user's own server."""
    if isinstance(model, str) and model.startswith(main._catalog.ENDPOINT_PREFIX):
        return seconds * SLOWDOWN
    return seconds


def cap() -> int:
    try:
        return max(1, int(os.environ.get('VARIC_OWN_SERVER_CONCURRENCY') or DEFAULT))
    except ValueError:
        return DEFAULT


def workers(model_config: dict, chains: int) -> int:
    """How many of the batch's chains run at once. Prints why when the server caps it."""
    n = min(MAX_CHAINS, chains)
    if n <= 1 or not on_own_server(model_config):
        return n
    held = min(n, cap())
    if held < n:
        print(
            '[varic-runner] Running one at a time on your own server'
            if held == 1
            else f'[varic-runner] Running {held} at a time on your own server',
            f'({chains} ready to run): a self-hosted server shares one machine across parallel '
            'requests, so running them together is no faster and each answer gets worse.',
            flush=True,
        )
    return held
