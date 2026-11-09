#!/usr/bin/env bash
# One claude per plane: delete the CLI claude-agent-sdk ships inside its wheel
# (claude_agent_sdk/_bundled, ~224 MB) so the SDK resolves the pinned claude on PATH, and fail
# if the installed SDK is not the one cli_versions.env pins.
#
#   bash infra/scripts/drop_sdk_bundled_cli.sh <python>           # delete it
#   bash infra/scripts/drop_sdk_bundled_cli.sh <python> --check   # fail if it is there
#
# Run after every pip install of the SDK into an environment that ships or runs: the desktop
# runtime (bundle-python.sh), the dev venv (dev.sh), a box's venv (install_host_agent.sh,
# local_box.sh).
set -euo pipefail
PY="${1:?usage: drop_sdk_bundled_cli.sh <python> [--check]}"
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/cli_versions.env"
"$PY" - "$CLAUDE_AGENT_SDK_VERSION" "$CLAUDE_VERSION" "${2:-}" <<'EOF'
import os, shutil, sys
from importlib.metadata import version

import claude_agent_sdk
from claude_agent_sdk._cli_version import __cli_version__

want_sdk, want_cli, mode = sys.argv[1:4]
have = version('claude-agent-sdk')
if (have, __cli_version__) != (want_sdk, want_cli):
    sys.exit(f'claude-agent-sdk {have} (built for claude {__cli_version__}) is installed; '
             f'cli_versions.env pins {want_sdk} (claude {want_cli})')
bundled = os.path.join(os.path.dirname(claude_agent_sdk.__file__), '_bundled')
if mode == '--check':
    if os.path.exists(bundled):
        sys.exit(f'{bundled} is there: a second claude ships beside the pinned one')
else:
    shutil.rmtree(bundled, ignore_errors=True)
EOF
