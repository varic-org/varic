"""Shared fixture for the cloud multi-runtime dispatch suite (`test_runtime_dispatch_*.py`).

A LEAF: it imports nothing from its own family — not even `main` or `runtime` — so no
sibling can form a cycle, and it is not a `test_*` module so discovery does not collect it.
Carries no TestCase, so binding its name in four modules adds no test to the census.

Lived at the top of the 930-line `test_runtime_dispatch.py` before the split.
"""

import inspect
import json
import os


class _Spy:
    """Stands in for a registered runtime and records what the façade handed it.

    CRITICALLY it binds every call against the REAL adapter's signature first. An
    earlier version accepted **kwargs and swallowed everything, which made the whole
    suite green while run_model raised TypeError on its own default dialect. A spy
    that accepts more than the thing it replaces tests nothing.

    IT ALSO CARRIES THE REAL PROFILE, for the mirror-image reason. It used to build
    `type('P', (), {'id': rid})()` — an id and nothing else — which was fine only while
    `RuntimeProfile.can()` had no caller on this path. `run_model` now asks the profile
    before honouring a `tools=` restriction (E1), and a spy declaring FEWER capabilities
    than the runtime it replaces gets refused where the real one would have run: a spy
    that declares less than the thing it replaces tests something that does not exist,
    exactly as one that accepts more does.

    `runtime` is the registered adapter this stands in for; the spy takes its profile
    and its signature, so the only thing faked is the subprocess."""

    def __init__(self, rid, runtime):
        real_run = runtime.run
        self.profile = runtime.profile
        self._sig = inspect.signature(real_run)
        self.calls = []
        self.models = []
        self.raise_on_run = None

        def run(**kwargs):
            self._sig.bind(**kwargs)  # raises exactly as the real adapter would
            self.calls.append(kwargs)
            # pi's models.json lives in the jail run_model removes on return: read it now.
            home = (kwargs.get('env') or {}).get('PI_CODING_AGENT_DIR')
            if home:
                with open(os.path.join(home, 'models.json'), encoding='utf-8') as f:
                    self.models.append(json.load(f))
            if self.raise_on_run:
                raise self.raise_on_run
            return f'ran-on-{rid}'

        # PRESENT the real signature too, so run_model's own kwarg filtering is
        # exercised against reality instead of an accept-everything stub.
        run.__signature__ = self._sig
        self.run = run
        # The stream readers are the real adapter's: only the subprocess is faked.
        self.assistant_text = runtime.assistant_text
        self.metrics = runtime.metrics
        self.classify_stream_failure = runtime.classify_stream_failure
