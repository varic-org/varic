"""Shared boot driver for the `test_podman_*` family (docs/CAGE_DESIGN.md §2.3–§3.1).

`_MockRunner` is the one fixture more than one sibling needs: it runs a whole two-phase
`boot_and_capture` with `subprocess.run` mocked, dispatching on the `--phase` arg so phase 1
drops an install.json and phase 2 drops a result.json (plus any planted files) into the
out_dir it finds in the argv. That is what lets the flow, copy-out and error siblings assert
on the RECONSTRUCTED BootResult rather than on the argv.

Not to be confused with `cage/harness.py`, which is production code — the CLI basket runner
behind `python -m devtools.cage.harness`. This module holds test fixtures only.

Split out of `cage/test_podman.py` (723 lines). It is the LEAF: it imports nothing from its
own family, so no sibling can form a cycle, and it is not named `test_*`, so Django's
discovery never collects it. `_MockRunner` is a plain class, not a `TestCase`, so binding it
in three siblings adds no tests to anyone's census.
"""

import json
import os
from unittest import mock

from .podman import PodmanCageExecutor
from .scrubbed_env import build_scrubbed_env
from .types import REASON_OK, CageLimits


class _MockRunner:
    """Runs boot_and_capture with subprocess.run mocked. subprocess.run is called TWICE (install
    then capture); the fake dispatches on the --phase arg, dropping install.json for phase 1 and
    result.json (+PNGs) for phase 2 into the out_dir found in the argv."""

    @staticmethod
    def run(result_payload, screens, extra_files=None, rc=0, install_payload=None):
        install_payload = (
            install_payload
            if install_payload is not None
            else {
                'ok': True,
                'reason_code': REASON_OK,
                'reason': '',
                'detected_cmd': ['npm', 'run', 'dev'],
                'install_ms': 10,
            }
        )

        def fake_run(argv, **kw):
            out_dir = next(a.split(':')[0] for a in argv if a.endswith(':/out:rw'))
            phase = argv[argv.index('--phase') + 1]
            if phase == 'install':
                with open(os.path.join(out_dir, 'install.json'), 'w') as f:
                    f.write(
                        install_payload
                        if isinstance(install_payload, str)
                        else json.dumps(install_payload)
                    )
            else:
                for name, content in (extra_files or {}).items():
                    with open(os.path.join(out_dir, name), 'wb') as f:
                        f.write(content)
                with open(os.path.join(out_dir, 'result.json'), 'w') as f:
                    f.write(
                        result_payload
                        if isinstance(result_payload, str)
                        else json.dumps(result_payload)
                    )
            return mock.Mock(returncode=rc, stderr='')

        ex = PodmanCageExecutor(image='varic-cage:test')
        with mock.patch('devtools.cage.podman.subprocess.run', side_effect=fake_run):
            return ex.boot_and_capture(
                '/checkout', None, screens, build_scrubbed_env(None), CageLimits()
            )
