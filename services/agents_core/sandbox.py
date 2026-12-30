import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from credentials_core import private_reach
from setup_core import cage_argv
from setup_engine import container

from . import app_env, git_identity, memory, proxy, sandbox_net
from .login import OPENROUTER, Login
from .proc import FLAGS

IMAGE_FILE = Path(__file__).with_name('agent.Dockerfile')
LABEL = 'varic.agent'
HOST = 'host.docker.internal'
RELAY_HOST, RELAY_PORT = 'varic-proxy', 8080
HOME, WORK = '/agent/home', '/work/app'
TMP_HOME = '/tmp/home'
# A real host path: the container runtime resolves bind mounts on the host, so never a private /tmp.
RUN_DIR = Path.home() / '.varic' / 'agents-run'
ON_BOX = False
WRITES = {'write', 'edit', 'bash', 'powershell'}
# What crosses into the box, by name; values come from the docker CLI's own environment.
BOX_ENV = ('HOME', 'CODEX_HOME', 'NO_COLOR', 'TERM', 'PI_CODING_AGENT_DIR', 'PI_SKIP_VERSION_CHECK',
           'CLAUDE_CONFIG_DIR', 'OPENROUTER_API_KEY', 'GEMINI_API_KEY', 'VARIC_ENDPOINT_KEY', 'VARIC_TURN_TOKEN',
           'ANTHROPIC_API_KEY', 'ANTHROPIC_BASE_URL', 'CLAUDE_CODE_OAUTH_TOKEN', 'VARIC_GATE_URL', 'MCP_TOOL_TIMEOUT',
           'VARIC_TOOLS_URL', 'MCP_CONNECTION_NONBLOCKING')  # fmt: skip
GIT_HELPER_KEY = 'credential.https://github.com.helper'
GIT_HELPER = '!f() { echo username=x-access-token; echo "password=$VARIC_GITHUB_TOKEN"; }; f'
CLI_ENV = ('PATH', 'SYSTEMROOT', 'HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'TEMP', 'TMP',
           'DOCKER_HOST', 'XDG_RUNTIME_DIR')  # fmt: skip


class Unavailable(RuntimeError):
    pass


def relay_names(internet):
    """(network name stem, relay container) of this agent: one computer runs an agent per Local workspace,
    each with its own `RUN_DIR`, and a relay reaches only the agent that started it."""
    own = hashlib.sha256(str(RUN_DIR).encode()).hexdigest()[:10]
    kind = '-net' if internet else ''
    return f'varic-sandbox{kind}-{own}', f'varic-relay{kind}-{own}'


def _run(argv, **kw):
    if 'input' not in kw:
        kw.setdefault('stdin', subprocess.DEVNULL)
    return subprocess.run(argv, creationflags=FLAGS, **kw)


def _up(rt):
    """`--version` answers with Docker Desktop closed; `info` needs the daemon."""
    try:
        return _run([rt.bin, 'info'], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def detect():
    """(the container runtime or None, whether its daemon answers). A running one wins; else
    Docker, which setup can start (Docker Desktop); else whatever is installed."""
    found = [
        rt for name in container.SUPPORTED if (rt := container.detect(run=_run, candidates=(name,)))
    ]
    for rt in found:
        if _up(rt):
            return rt, True
    found.sort(key=lambda rt: rt.name != 'docker')
    return (found[0] if found else None), False


def runtime():
    rt, up = detect()
    return rt if up else None


def tag():
    return 'varic-agent:' + hashlib.sha256(IMAGE_FILE.read_bytes()).hexdigest()[:12]


def has_image(rt):
    return _run([rt.bin, 'image', 'inspect', tag()], capture_output=True).returncode == 0


def _old_images(rt):
    out = _run([rt.bin, 'images', 'varic-agent', '--format', '{{.Repository}}:{{.Tag}}'],
               capture_output=True, text=True).stdout or ''  # fmt: skip
    return [t for t in out.split() if t != tag()]


_BUILD = threading.Lock()
_RELAY = threading.Lock()
BUILD_S = 1800
# A build step's own line: docker's plain progress (`#5 [2/3] RUN …`) or podman's (`STEP 2/3: RUN …`).
STEP = re.compile(r'^#\d+ \[\d+/\d+\] \S|^STEP \d+/\d+: ')


def _build(rt, name, progress, *, recipe=None):
    proc = subprocess.Popen([rt.bin, 'build', '-t', name, '-'], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=FLAGS)  # fmt: skip
    timer = threading.Timer(BUILD_S, proc.kill)
    timer.start()
    try:
        proc.stdin.write(IMAGE_FILE.read_bytes() if recipe is None else recipe)
        proc.stdin.close()
        tail = []
        for raw in proc.stdout:
            line = raw.decode(errors='replace').strip()
            tail = [*tail[-9:], line]
            if STEP.match(line):
                progress(line)
        if proc.wait():
            raise RuntimeError(f'Could not build the agent sandbox image: {" ".join(tail)[-400:]}')
    finally:
        timer.cancel()


def image(rt, progress=lambda line: None):
    """Build the image unless it is there; `progress` hears each build step as it starts."""
    name = tag()
    with _BUILD:
        if not has_image(rt):
            _build(rt, name, progress)
            for old in _old_images(rt):
                _run([rt.bin, 'rmi', old], capture_output=True, timeout=120)
    return name


def _models(provider, entry):
    return {'models.json': json.dumps({'providers': {provider: entry}})}


def _plan(login):
    env = login.env
    if login.harness == 'pi' and login.provider == 'openrouter':
        key = env['OPENROUTER_API_KEY']
        # Where pi would dial: its models.json's base (a relay, a proxy), else OpenRouter's.
        given = login.files.get('models.json')
        base = json.loads(given)['providers']['openrouter']['baseUrl'] if given else ''
        return (base or login.base_url or OPENROUTER, {'Authorization': f'Bearer {key}'},
                lambda url, tok: ({'OPENROUTER_API_KEY': tok}, _models('openrouter', {'baseUrl': url})))  # fmt: skip
    if login.harness == 'pi' and login.provider == 'google':
        key = env['GEMINI_API_KEY']
        return (login.base_url or 'https://generativelanguage.googleapis.com/v1beta', {'x-goog-api-key': key},
                lambda url, tok: ({'GEMINI_API_KEY': tok}, _models('google', {'baseUrl': url})))  # fmt: skip
    if login.harness == 'pi' and login.provider == 'endpoint':
        entry = json.loads(login.files['models.json'])['providers']['endpoint']
        key = env['VARIC_ENDPOINT_KEY']
        # The header pi's own SDK sends on that wire: x-api-key for the Messages API.
        auth = ({'x-api-key': key} if entry['api'] == 'anthropic-messages'
                else {'Authorization': f'Bearer {key}'})  # fmt: skip
        return (entry['baseUrl'], auth,
                lambda url, tok: ({'VARIC_ENDPOINT_KEY': tok}, _models('endpoint', {**entry, 'baseUrl': url})))  # fmt: skip
    if login.harness == 'codex':
        auth = _codex_auth(login)
        tokens = auth.get('tokens')
        api = auth.get('auth_mode') == 'apikey' or not tokens
        key = env.get('OPENAI_API_KEY') or (api and auth.get('OPENAI_API_KEY'))
        if key:
            return (login.base_url or 'https://api.openai.com/v1', {'Authorization': f'Bearer {key}'},
                    lambda url, tok: ({'VARIC_TURN_TOKEN': tok}, {}))  # fmt: skip
        if _expires(login) - time.time() < MARGIN:
            return None
        headers = {'Authorization': f'Bearer {tokens["access_token"]}',
                   'chatgpt-account-id': tokens.get('account_id', '')}  # fmt: skip
        return ('https://chatgpt.com/backend-api/codex', headers,
                lambda url, tok: ({'VARIC_TURN_TOKEN': tok}, {}))  # fmt: skip
    if login.harness == 'claude' and env.get('ANTHROPIC_API_KEY'):
        return (login.base_url or 'https://api.anthropic.com', {'x-api-key': env['ANTHROPIC_API_KEY']},
                lambda url, tok: ({'ANTHROPIC_API_KEY': tok, 'ANTHROPIC_BASE_URL': url}, {}))  # fmt: skip
    if login.harness == 'claude' and env.get('CLAUDE_CODE_OAUTH_TOKEN'):
        headers = {'Authorization': f'Bearer {env["CLAUDE_CODE_OAUTH_TOKEN"]}'}
        return ('https://api.anthropic.com', headers,
                lambda url, tok: ({'CLAUDE_CODE_OAUTH_TOKEN': tok, 'ANTHROPIC_BASE_URL': url}, {}))  # fmt: skip
    return None


MARGIN = 300


def _codex_auth(login):
    try:
        auth = json.loads(login.files.get('auth.json') or '{}')
    except ValueError:
        return {}
    return auth if isinstance(auth, dict) else {}


def _expires(login):
    try:
        body = _codex_auth(login)['tokens']['access_token'].split('.')[1]
        exp = json.loads(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4)))['exp']
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return 0
    return exp if isinstance(exp, (int, float)) else 0


#: `[network / size, size]` per range the relay drops: `credentials_core.private_reach.STRICT_V4`,
#: the one table. The operator's allowlist (R797) is deliberately NOT read: an agent's sandbox
#: never reaches a private address, listed or not.
_STRICT_NETS = ','.join(
    f'[{int(n.network_address) >> (32 - n.prefixlen)},{2 ** (32 - n.prefixlen)}]'
    for n in private_reach.STRICT_V4
)

RELAY_JS = (
    r"""
const net=require('net'),dns=require('dns');
const UP=[%s],EGRESS=%d;
const NETS=["""
    + _STRICT_NETS
    + r"""],v4=ip=>ip.split('.').reduce((a,o)=>a*256+(+o),0);
const bad=ip=>ip.includes(':')||NETS.some(([n,m])=>Math.floor(v4(ip)/m)===n);
const pipe=(a,b)=>{a.pipe(b).pipe(a);const x=()=>{a.destroy();b.destroy()};a.on('error',x);b.on('error',x)};
net.createServer(c=>{c.on('error',()=>{});c.once('data',buf=>{c.pause();
  const head=buf.toString('latin1'),m=head.match(/^(\w+) (\S+) HTTP/),no=()=>c.end('HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n');
  if(!m)return c.destroy();const[,method,target]=m;
  if(target.startsWith('/')||/^http:\/\/varic-proxy[:/]/.test(target)){
    const data=Buffer.from(head.replace(/^(\w+) http:\/\/varic-proxy(:\d+)?/,'$1 '),'latin1');
    const u=net.connect(...UP,()=>{u.write(data);pipe(c,u)});u.on('error',()=>c.destroy());return}
  if(!EGRESS)return no();let host,port;
  if(method==='CONNECT'){[host,port]=target.split(':');port=+port||443}
  else{try{const x=new URL(target);host=x.hostname;port=+x.port||80}catch{return no()}}
  dns.lookup(host,{family:4},(e,ip)=>{if(e||bad(ip))return no();
    const u=net.connect(port,ip,()=>{method==='CONNECT'?c.write('HTTP/1.1 200 Connection Established\r\n\r\n'):u.write(buf);pipe(c,u)});
    u.on('error',()=>c.destroy())})})}).listen(%d);
"""
)


def relay(rt, image_tag, internet):
    """The network of a new run, with the relay on it, started when it is not up.

    Docker Desktop: the relay dials the host's loopback through its VM (host-gateway). Linux: it
    dials the proxy's unix socket, bind-mounted from RUN_DIR, because a host firewall (ufw) drops a
    container's connection to a host port."""
    with _RELAY:
        base, name = _relay(rt, image_tag, internet)
        try:
            return sandbox_net.open_run(rt, _run, base, name, RELAY_HOST)
        except sandbox_net.TooOld:
            raise Unavailable('The sandbox needs Docker 28 or newer: update Docker on this ' + (
                'worker.' if ON_BOX else 'computer, or turn off Run in a sandbox for this agent.')) from None  # fmt: skip
        except sandbox_net.NoRoom as exc:
            raise Unavailable(f'The sandbox could not get a network ({exc}). If there are too many, '
                              f'run "{rt.bin} network prune" to remove unused ones.') from None  # fmt: skip


def _relay(rt, image_tag, internet):
    network, name = relay_names(internet)
    if sys.platform == 'linux':
        proxy.unix_socket(str(RUN_DIR))
        up, generation = "'/run/varic/proxy.sock'", f'{network}-unix-{os.getpid()}'
        reach = ['--mount', f'type=bind,source={RUN_DIR},target=/run/varic']
    else:
        port = proxy.port()
        up, generation = f"{port},'{HOST}'", f'{network}-{port}'
        reach = ['--add-host', f'{HOST}:host-gateway']
    fmt = '{{index .Config.Labels "varic.agent.relay"}} {{.State.Running}}'
    now = _run([rt.bin, 'inspect', '-f', fmt, name], capture_output=True, text=True).stdout.strip()
    if now == f'{generation} true':
        return network, name
    _run([rt.bin, 'rm', '-f', name], capture_output=True)
    sandbox_net.sweep(rt, _run, network, name)
    script = RELAY_JS % (up, int(internet), RELAY_PORT)
    _run([rt.bin, 'run', '-d', '--name', name, '--label', f'varic.agent.relay={generation}',
          *cage_argv.hardening_args(pids=128, mem_mb=256, cpus='1', tmp_mb=16),
          '--network', 'podman' if rt.name == 'podman' else 'bridge', *reach,
          image_tag, 'node', '-e', script],
         capture_output=True, check=True)  # fmt: skip
    sandbox_net.rejoin(rt, _run, name, RELAY_HOST)
    return network, name


def _git_config(folder, key):
    try:
        got = _run(['git', '-C', folder, 'config', '--get', key], capture_output=True, text=True,
                   timeout=10)  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return ''
    return got.stdout.strip() if got.returncode == 0 else ''


def _passwd(uid, gid):
    """An /etc/passwd that names the box's user: whoami, git and ssh look it up."""
    path = RUN_DIR / 'passwd'
    text = f'root:x:0:0:root:/root:/bin/bash\nagent:x:{uid}:{gid}:agent:/tmp/home:/bin/bash\n'
    if not path.exists() or path.read_text() != text:
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return path


def bind(source, target, mode=''):
    """Docker reads a --mount value as CSV: a field with a comma or a quote is quoted."""

    def field(v):
        return f'"{v.replace(chr(34), chr(34) * 2)}"' if ',' in v or '"' in v else v

    return ['--mount', f'type=bind,{field(f"source={source}")},{field(f"target={target}")}{mode}']


def user(rt):
    """Rootful docker writes as root: a container that writes the person's files runs as them."""
    return (
        ['--user', f'{os.getuid()}:{os.getgid()}']
        if hasattr(os, 'getuid') and rt.name == 'docker'
        else []
    )


def to_box(agent, home):
    """How a host path reads inside a turn's box: the harness home, the project and the memory
    folder swapped for where the box binds them."""
    mount = agent.get('mount') or agent['workdir']
    mem = agent.get('memory') or ''

    def path(v):
        v = v.replace(home, HOME).replace(mount, WORK)
        return (v.replace(mem, memory.MEM) if mem else v).replace('\\', '/')

    return path


def binds(agent, home):
    """(host, box) folders a turn's box binds: the project, the harness home, then memory and the
    skill folders."""
    mount = agent.get('mount') or agent['workdir']
    mem = agent.get('memory')
    return [(mount, WORK), (home, HOME), *(memory.mounts(mem, HOME) if mem else [])]


def box_home(env):
    """The HOME a harness gets in its box (`env` as the box sees it): its own when it sets one
    under HOME (codex), else a scratch folder."""
    return env['HOME'] if env.get('HOME', '').startswith(HOME) else TMP_HOME


class Box:
    def __init__(self, rt, tag, token, login, url, network, internet):
        self.rt, self.tag, self.token, self.login, self.url = rt, tag, token, login, url
        self.network, self.internet = network, internet
        self.name = ''

    def wrap(self, args, env, agent, home, name):
        self.name = name

        path = to_box(agent, home)
        work, own, *mems = binds(agent, home)
        mount = work[0]

        def swap(v):
            # A JSON argument (--settings, --mcp-config) is swapped leaf by leaf: turning its
            # escape backslashes into slashes made it invalid, and claude refused every turn.
            return _json_swap(v, path)

        inner = {k: swap(v) for k, v in env.items() if k in BOX_ENV}
        inside = box_home(inner)
        inner.pop('HOME', None)
        mode = '' if set(agent['tools']) & WRITES and not agent.get('review') else ',readonly'
        argv = [self.rt.bin, 'run', '--rm', '-i', '--name', name, '--label', LABEL,
                *cage_argv.hardening_args(pids=512, mem_mb=4096, cpus='2', tmp_mb=1024),
                '--tmpfs', f'{TMP_HOME}:rw,exec,size=1024m,mode=1777', '--env', f'HOME={inside}',
                '--env', 'npm_config_cache=/tmp/npmcache', '--env', 'IS_SANDBOX=1',  # claude as root
                *bind(*work, mode), *bind(*own),
                '--workdir', swap(agent['workdir']), '--network', self.network, *self.egress()]  # fmt: skip
        argv += [x for src, dst in mems for x in bind(src, dst, ',readonly')]
        if hasattr(os, 'getuid') and self.rt.name == 'docker':
            uid, gid = os.getuid(), os.getgid()
            argv += ['--user', f'{uid}:{gid}', '--env', 'USER=agent',
                     '--mount', f'type=bind,source={_passwd(uid, gid)},target=/etc/passwd,readonly']  # fmt: skip
        config = []
        crlf = _git_config(mount, 'core.autocrlf')
        if crlf:  # else git in the box sees every file of a Windows checkout as changed
            config.append(('core.autocrlf', crlf))
        if agent.get('git_token') and self.internet:
            # git fetch, pull and push on github.com work in the box. The value goes in by name
            # (`--env KEY`), never on the command line, and is scrubbed from everything shown.
            inner['VARIC_GITHUB_TOKEN'] = agent['git_token']
            config.append((GIT_HELPER_KEY, GIT_HELPER))
            argv += ['--env', 'GIT_TERMINAL_PROMPT=0']
        for key, value in git_identity.env(mount, own_only=True).items():
            argv += ['--env', f'{key}={value}']
        if config:
            argv += ['--env', f'GIT_CONFIG_COUNT={len(config)}']
            for i, (key, value) in enumerate(config):
                argv += [
                    '--env',
                    f'GIT_CONFIG_KEY_{i}={key}',
                    '--env',
                    f'GIT_CONFIG_VALUE_{i}={value}',
                ]
        inner |= app_env.under(agent.get('app_env'), inner)
        argv += [x for k in inner for x in ('--env', k)]
        outer = {k: v for k, v in os.environ.items() if k.upper() in CLI_ENV}
        return argv + [self.tag, *[swap(a) for a in args]], outer | inner

    def egress(self):
        if not self.internet:
            return []
        relay_url = f'http://{RELAY_HOST}:{RELAY_PORT}'
        env = {'HTTP_PROXY': relay_url, 'HTTPS_PROXY': relay_url, 'NO_PROXY': f'{RELAY_HOST},localhost',
               'NODE_USE_ENV_PROXY': '1'}  # fmt: skip
        env |= {k.lower(): v for k, v in env.items() if k != 'NODE_USE_ENV_PROXY'}
        return [x for k, v in env.items() for x in ('--env', f'{k}={v}')]

    def close(self):
        proxy.revoke(self.token)
        try:
            if self.name:
                _run([self.rt.bin, 'rm', '-f', self.name], capture_output=True, timeout=30)
        finally:
            with _RELAY:
                sandbox_net.close_run(self.rt, _run, self.network, relay_names(self.internet)[1])


def _json_swap(v, swap):
    """`swap` over an argument; over every string inside it when the argument is a JSON object
    or list, re-encoded after, so the result is still JSON."""
    if v[:1] not in '{[':
        return swap(v)
    try:
        doc = json.loads(v)
    except ValueError:
        return swap(v)

    def walk(x):
        if isinstance(x, dict):
            return {walk(k): walk(y) for k, y in x.items()}
        if isinstance(x, list):
            return [walk(y) for y in x]
        return swap(x) if isinstance(x, str) else x

    return json.dumps(walk(doc))


def open_box(login, internet=True, note=print, required=False):
    """A Box for this login, or None to run the turn on the host: the sandbox is not set up
    (and not `required`), or a ChatGPT sign-in about to expire, which the CLI refreshes there
    (said as a step; never on a box or when `required`). Raises Unavailable, with what to do,
    when it is set up or required and cannot run this turn. A turn builds the image only to
    update one the person already agreed to (setup() is the first)."""
    off = 'or turn off Run in a sandbox for this agent'
    rt = runtime()
    ready = rt and has_image(rt)
    old = rt and not ready and _old_images(rt)
    if not (ready or old):
        if not (required or ON_BOX):
            return None
        if ON_BOX:
            why = 'its image is not built' if rt else 'no container runtime is running'
            raise Unavailable(f'The sandbox is not available on this worker: {why}.')
        do = 'Set up the sandbox on the Agents page' if rt else 'Start Docker Desktop'
        raise Unavailable(f'The sandbox is not available on this computer: {do}, {off}.')
    plan = _plan(login)
    if not plan:
        _host_or_raise(login, off, required, note)
        return None
    if old:
        note('Updating the sandbox — a one-time download of a few minutes.')
        image(rt)
    upstream, headers, boxed = plan
    network = relay(rt, tag(), internet)
    token = proxy.register(upstream, headers, tally=login.provider in proxy.TALLIED)
    url = proxy.url(token, RELAY_HOST, RELAY_PORT)
    env, files = boxed(url, token)
    boxed_login = Login(login.harness, login.provider, env, files)
    return Box(rt, tag(), token, boxed_login, url, network, internet)


def tapped(login):
    """(token, login) for a turn on this computer whose CLI states no price: it dials the
    pass-through on 127.0.0.1, which forwards to where it would have gone and tallies the cost."""
    upstream, headers, boxed = _plan(login)
    token = proxy.register(upstream, headers, tally=True)
    env, files = boxed(proxy.url(token, '127.0.0.1'), token)
    return token, Login(login.harness, login.provider, env, files)


def _host_or_raise(login, off, required, note):
    if not (login.harness == 'codex' and login.files.get('auth.json')):
        raise Unavailable(f"{login.harness.capitalize()} with {login.provider} can't run in the "
                          'sandbox yet: turn off Run in a sandbox or pick another provider.')  # fmt: skip
    if not _expires(login):
        raise Unavailable(f'The sandbox cannot read this ChatGPT sign-in: sign in again in AI '
                          f'providers, {off}.')  # fmt: skip
    if required or ON_BOX:
        raise Unavailable(f'The ChatGPT sign-in is about to expire, and the sandbox cannot renew '
                          f'it: sign in again in AI providers, {off}.')  # fmt: skip
    note('Ran on this computer: the ChatGPT sign-in is about to expire, and codex renews it here.')
