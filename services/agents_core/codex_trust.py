import hashlib
import json
import os
import re
import subprocess
import threading

from .proc import FLAGS


def codex_trust(hooks_file, hooks):
    """config.toml lines that make codex trust exactly these hooks (and so no other hook, such as
    a repo's own .codex/hooks.json). Codex keys a hook by `<file>:<event>:<group>:<n>` and trusts
    it by the sha256 of its normalised definition (codex 0.156.1, hooks/engine/discovery.rs; unchanged on 0.177.3)."""
    out = []
    for event, groups in hooks['hooks'].items():
        name = re.sub(r'(?<!^)(?=[A-Z])', '_', event).lower()
        for g, group in enumerate(groups):
            for n, h in enumerate(group['hooks']):
                handler = {'type': 'command', 'command': h['command'], 'timeout': h['timeout'],
                           'async': False}  # fmt: skip
                same = {'event_name': name, 'hooks': [handler]}
                if group.get('matcher') is not None:
                    same['matcher'] = group['matcher']
                text = json.dumps(same, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
                key = json.dumps(f'{hooks_file}:{name}:{g}:{n}', ensure_ascii=False)
                digest = hashlib.sha256(text.encode()).hexdigest()
                out.append(f'[hooks.state.{key}]\ntrusted_hash = "sha256:{digest}"\n')
    return '\n'.join(out)


CODEX_PIN = '0.177.3'
TRUSTED = set()


def check_codex_trust(argv, env, cwd, hooks_file, count):
    """Ask this codex (`app-server`, hooks/list) whether it will run varic's gate hooks. A codex
    that keys or hashes its trust differently would run the turn without the gate, so it fails."""
    try:
        found = os.stat(argv[0])
        stamp = (tuple(argv), found.st_size, found.st_mtime_ns)
    except OSError:
        stamp = None
    if stamp in TRUSTED:
        return
    asks = [{'id': 1, 'method': 'initialize', 'params': {'clientInfo': {'name': 'varic', 'version': '1'}}},
            {'method': 'initialized'}, {'id': 2, 'method': 'hooks/list', 'params': {'cwds': [cwd]}}]  # fmt: skip
    hooks = []
    try:
        with subprocess.Popen([*argv, 'app-server'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env, cwd=cwd, text=True,
                              encoding='utf-8', creationflags=FLAGS) as p:  # fmt: skip
            timer = threading.Timer(60, p.kill)
            timer.start()
            try:
                p.stdin.write(''.join(json.dumps({'jsonrpc': '2.0', **a}) + '\n' for a in asks))
                p.stdin.flush()
                for line in p.stdout:
                    reply = json.loads(line)
                    if reply.get('id') == 2:
                        hooks = [h for d in reply['result']['data'] for h in d['hooks']]
                        break
            finally:
                timer.cancel()
                p.kill()
    except Exception:
        hooks = []
    same = os.path.normcase(os.path.normpath(hooks_file))
    mine = [h for h in hooks if os.path.normcase(os.path.normpath(h.get('sourcePath', ''))) == same]
    if len(mine) != count or any(h.get('trustStatus') != 'trusted' for h in mine):
        raise Unavailable(
            f'varic’s approval gate needs codex {CODEX_PIN}, and the codex at {argv[0]} is '
            f'{_version(argv, env) or "a version that does not say"}, so the turn did not '
            f'start. Install it with: npm install -g @openai/codex@{CODEX_PIN}. If another codex '
            'comes first on PATH (the desktop app bundles its own), set VARIC_CODEX_BIN to the '
            'path of the one you installed.'
        )
    if stamp:
        TRUSTED.add(stamp)


def _version(argv, env):
    try:
        run = subprocess.run([*argv, '--version'], capture_output=True, text=True, timeout=15,
                             stdin=subprocess.DEVNULL, env=env, creationflags=FLAGS)  # fmt: skip
        return run.stdout.strip()[:80]
    except (OSError, subprocess.SubprocessError):
        return ''


class Unavailable(ValueError):
    pass
