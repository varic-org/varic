"""Finding and checking the three CLIs, and the gate files a turn hands them."""

import json
import os
import shutil
import subprocess
from pathlib import Path

from . import varic_tools
from .codex_trust import Unavailable
from .proc import FLAGS

NPM = {
    'pi': '@earendil-works/pi-coding-agent',
    'claude': '@anthropic-ai/claude-code',
    'codex': '@openai/codex',
}
INSTALL = {
    'pi': f'npm install -g {NPM["pi"]} (Node >= 22.19)',
    'claude': f'npm install -g {NPM["claude"]}',
    'codex': f'npm install -g {NPM["codex"]}',
}


GATE_DIR = Path(__file__).parent
BOX_HOME = '/agent/home'


def gate_file(harness, home, name, source):
    shutil.copyfile(GATE_DIR / source, Path(home, name))
    return f'{BOX_HOME}/{name}' if harness.box else str(Path(home, name))


def tools_file(harness, home, name, source):
    varic_tools.write_tools(home, harness.tool_groups)
    return gate_file(harness, home, name, source)


def gate_hooks(command, events=('PreToolUse',)):
    """The gate as a hook on every tool (claude and codex read the same shape)."""
    hook = {'type': 'command', 'command': command, 'timeout': 7200}
    return {'hooks': {e: [{'matcher': '.*', 'hooks': [hook]}] for e in events}}


def claude_settings(gate=''):
    """What every claude turn starts with: no line naming another tool on its commits or
    pull requests, and the gate (`gate`, its hook command) when there is one."""
    return {'attribution': {'commit': '', 'pr': ''}, **(gate_hooks(gate) if gate else {})}


def command(name):
    path = shutil.which(os.environ.get(f'VARIC_{name.upper()}_BIN') or name)
    if not path:
        raise Unavailable(f'{name} is not installed. Install it with: {INSTALL[name]}')
    pkg = Path(path).parent / 'node_modules' / NPM[name]
    if os.name == 'nt' and path.lower().endswith(('.cmd', '.bat')) and pkg.is_dir():
        # npm's .cmd shim runs through cmd.exe, which ends an argument at its first newline.
        entry = pkg / json.loads((pkg / 'package.json').read_text())['bin'][name]
        return [shutil.which('node') or 'node', str(entry)]
    return [path]


def host_command(name, agent, on_box=False):
    try:
        return command(name)
    except Unavailable as exc:
        if on_box:
            raise Unavailable(f'{name} is not installed on this worker. Its owner can re-run the '
                              'installer (install_host_agent.sh upgrade).') from None  # fmt: skip
        if agent.get('sandbox', True):
            raise
        raise Unavailable(f'{exc}. Or turn the sandbox on: it has every CLI.') from None


def health():
    out = {}
    for name in INSTALL:
        try:
            argv = command(name)
            # stdin closed: Pi reads a piped stdin as input and would wait out the timeout.
            run = subprocess.run(argv + ['--version'], capture_output=True, timeout=15,
                                 stdin=subprocess.DEVNULL, creationflags=FLAGS)  # fmt: skip
            version = run.stdout.decode(errors='replace').strip() or None
            out[name] = {'installed': True, 'version': version, 'bin': argv[-1], 'message': ''}
        except (Unavailable, OSError, subprocess.SubprocessError) as exc:
            out[name] = {'installed': False, 'version': None, 'bin': None, 'message': str(exc)}
    return out
