"""Varic installs the runtimes a repository declares, with a pinned mise (plan §1.4).

mise is a fetch-and-verify engine here and nothing more: never activated, no shims, and never
pointed at a repository. Its one risk is that it reads config, and a repository's `.mise.toml`
is code (`[env] _.source`, `[hooks]`). That is made impossible STRUCTURALLY rather than by
flags: every call runs from an empty Varic-owned folder that is no repository's ancestor, with
an environment built from nothing, naming `core:<tool>@<exact>` after `valid_version`. The
flags (`MISE_CEILING_PATHS`, override filenames, `MISE_PARANOID`, `MISE_SAFE`, no global or
system config) are defence in depth. Every `MISE_*` setting below reads back through
`mise settings get` on the pinned 2026.12.5 (`rust.rustup_home` is `MISE_RUSTUP_HOME`).

The binary is checked against its pin (sha256, `cli_versions.env`) before its first use; a
mise that is not the pinned one never runs. Cloud fills run inside `runtime_fill`'s container
from the cage image; the laptop runs the same calls natively, outside the sandbox (D4).
"""

from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass

from setup_core.runtimes import SIZE_MB, Need, Resolved, RuntimeStop, valid_version
from setup_engine import runtime_check, runtime_fill, runtime_store
from setup_engine.runtime_store import NATIVE, Store, du, slug

# Literal copies of infra/scripts/cli_versions.env (test_cli_version_lockstep checks them).
MISE_VERSION = '2026.12.5'
MISE_SHA256 = {
    'darwin-arm64': '77e95271456565d59bd4139a1f8a685ff6edce658e65255c96c2c5d17db4ca03',
    'darwin-x64': '582f71aeba34add163cb8be19e62bc5400ce9cf41ce4b12bee6fec106ebba4e2',
    'linux-arm64': '9a3e30e5dbfe6a46fbba02e87d01a80b0ad0d078dfab5d35ced41373d0ca9388',
    'linux-x64': 'a3c6367e05302bb28650da1937ea0c1f3aeef252a74bb1df84cb1c2bb670e1d8',
    # The mise.exe inside the release zip (unproven plane: Windows desktop).
    'windows-arm64': '1fcdc92a7ffaeb8a6aa9a8fccd8fdff62e265802ab29fd4295a45726cb9f5338',
    'windows-x64': '863c093c7b136e81cd2a47da85e9fbddc8e86c9fbb041b7985d8e9c660dffd3c',
}
PYENV_VERSION = '2.8.15'
PYENV_SHA256 = '85546cbdaa5f4431d98b6412e359ab2abb28f7d94df56bba35240b59c3b111f3'
RUBY_BUILD_VERSION = '20261209'
RUBY_BUILD_SHA256 = '4a1d6ff9b1d8ae234c2b18c32e12b133071be1d62017c1038dbed2a448114977'
_BUILDERS = {
    'python': ('pyenv', f'https://github.com/pyenv/pyenv/archive/refs/tags/v{PYENV_VERSION}.tar.gz',
               PYENV_SHA256, 'MISE_PYENV_REPO'),
    'ruby': ('ruby-build', 'https://github.com/rbenv/ruby-build/archive/refs/tags/'
             f'v{RUBY_BUILD_VERSION}.tar.gz', RUBY_BUILD_SHA256, 'MISE_RUBY_BUILD_REPO'),
}  # fmt: skip

#: Each tool by its backend, named on every call so no registry lookup ever picks one.
BACKEND = {
    'python': 'core:python', 'node': 'core:node', 'go': 'core:go', 'java': 'core:java',
    'rust': 'core:rust', 'ruby': 'core:ruby', 'maven': 'aqua:apache/maven',
    'gradle': 'aqua:gradle/gradle',
}  # fmt: skip
#: Build-tool extras ride on Java (`tool:maven`); their versions are plain X.Y.Z.
EXTRA_LINE = {'maven': '3.9', 'gradle': '8'}
SMOKE = {
    'python': ('python3', '-V'), 'node': ('node', '-v'), 'go': ('go', 'version'),
    'java': ('java', '-version'), 'rust': ('rustc', '-V'), 'ruby': ('ruby', '-v'),
    'maven': ('mvn', '-v'), 'gradle': ('gradle', '--version'),
}  # fmt: skip
#: Past `-V`: a compile whose extensions failed still prints its version (no `socket`, no bundle).
LOADS = {
    'python': ('-c', 'import ssl, zlib, sqlite3, ctypes'),
    'ruby': ('-e', 'require "socket"; require "openssl"; require "zlib"; require "psych"'),
}
#: Only these have a compile path; everything else is prebuilt or a named stop.
COMPILES = ('python', 'ruby')
#: Every backend this mise has except `core` and `aqua` (`mise backends ls`, 2026.12.5).
DISABLED = (
    'asdf,cargo,conda,dotnet,forgejo,gem,github,gitlab,go,npm,packslip,pypi,spinel,spm,http,s3,vfox'
)
SYSTEM_PATH = '/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin'
_EXTRA_VERSION = re.compile(r'^\d+\.\d+(\.\d+)?$')
_VERSION_OUT = re.compile(r'(?:go|version "|v)?(\d+\.\d+(?:\.\d+)?)')


@dataclass(frozen=True)
class StoreConfig:
    root: str
    inner: str
    mise_bin: str
    plane: str
    image: str = ''
    runtime_bin: str = ''
    user: str = ''
    max_gb: float = 20
    store_key: str = ''  # the store's folder when not the image's (a repository's own image)


def mise_env(*, data: str, build: str, neutral: str, plane: str, compile_: bool = False,
             builders: dict | None = None) -> dict:  # fmt: skip
    """The COMPLETE environment of a mise call. Nothing is inherited but the locale."""
    env = {
        'PATH': SYSTEM_PATH,
        'HOME': f'{build}/home',
        'TMPDIR': f'{build}/tmp',
        'MISE_DATA_DIR': f'{data}/mise',
        'MISE_CACHE_DIR': f'{build}/cache',
        'MISE_STATE_DIR': f'{build}/state',
        'MISE_CONFIG_DIR': f'{build}/config',
        'MISE_GLOBAL_CONFIG_FILE': f'{build}/none.toml',
        'MISE_SYSTEM_CONFIG_FILE': f'{build}/none.toml',
        'MISE_CEILING_PATHS': neutral,
        'MISE_IGNORED_CONFIG_PATHS': neutral,
        'MISE_OVERRIDE_CONFIG_FILENAMES': '.varic-none.toml',
        'MISE_OVERRIDE_TOOL_VERSIONS_FILENAMES': '.varic-none',
        'MISE_IDIOMATIC_VERSION_FILE_ENABLE_TOOLS': '',
        'MISE_TRUSTED_CONFIG_PATHS': '',
        'MISE_PARANOID': '1',
        'MISE_SAFE': '1',
        'MISE_YES': '1',
        'MISE_EXPERIMENTAL': '0',
        'MISE_ENV': '',
        'MISE_REGISTRY_FLOATING': '0',
        'MISE_AUTO_INSTALL': '0',
        'MISE_EXEC_AUTO_INSTALL': '0',
        'MISE_NOT_FOUND_AUTO_INSTALL': '0',
        'MISE_TASK_RUN_AUTO_INSTALL': '0',
        'MISE_DISABLE_BACKENDS': DISABLED,
        'MISE_PYTHON_COMPILE': '1' if compile_ else '0',
        'MISE_RUBY_COMPILE': '1' if compile_ else '0',
        'MISE_NODE_COMPILE': '0',
        # node:22 carries gpg; a Mac has none, and node.verify (SHASUMS) still holds there.
        'MISE_NODE_GPG_VERIFY': '1' if plane == 'cage' else '0',
        'MISE_JAVA_SHORTHAND_VENDOR': 'temurin',
        'MISE_RUSTUP_HOME': f'{data}/rustup',
        'MISE_CARGO_HOME': f'{data}/cargo',
        'RUSTUP_INIT_SKIP_PATH_CHECK': 'yes',
        'MISE_FETCH_REMOTE_VERSIONS_TIMEOUT': '20s',
        'MISE_HTTP_TIMEOUT': '60s',
        'MISE_DISABLE_HINTS': '*',
        'NO_COLOR': '1',
        **(builders or {}),
    }
    if os.name == 'nt':  # unproven plane: a Windows binary finds its DLLs through these
        root = os.environ.get('SYSTEMROOT', r'C:\Windows')
        env.update(PATH=os.path.join(root, 'System32'), SYSTEMROOT=root)
    for key in ('LANG', 'LC_ALL'):
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def mise_argv(verb: str, tool: str, version: str = '') -> list:
    """`mise install --yes core:python@3.9.21`: one tool, exact, its backend named. The
    `mise` here is a placeholder the plane swaps for its own path to the pinned binary."""
    spec = BACKEND[tool]
    if verb == 'ls-remote':
        return ['mise', 'ls-remote', spec]
    if not (valid_version(tool, version) if tool in SMOKE and tool not in EXTRA_LINE
            else _EXTRA_VERSION.match(version)):  # fmt: skip
        raise RuntimeStop(f'`{version}` is not a version Varic installs for {tool}.')
    if verb == 'install':
        return ['mise', 'install', '--yes', f'{spec}@{version}']
    return ['mise', verb, f'{spec}@{version}']


def _platform() -> str:
    system = {'Darwin': 'darwin', 'Windows': 'windows'}.get(platform.system(), 'linux')
    arch = 'arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x64'
    return f'{system}-{arch}'


_CHECKED: dict = {}
_REMOTE: dict = {}
_IMAGE: dict = {}


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def check_mise(path: str, plat: str = '') -> None:
    """The pinned mise or nothing: its sha256 against `cli_versions.env`, once per process."""
    plat = plat or _platform()
    if _CHECKED.get((path, plat)):
        return
    try:
        got = sha256_of(path)
    except OSError as exc:
        raise RuntimeStop(
            f"Varic's runtime installer is missing ({path}: {exc.strerror})."
        ) from None
    if got != MISE_SHA256.get(plat):
        raise RuntimeStop(
            f"Varic's runtime installer at {path} is not the pinned mise {MISE_VERSION} for "
            f'{plat}, so Varic will not run it. Reinstall Varic, then set up again.'
        )
    _CHECKED[(path, plat)] = True


def _tail(text: str) -> str:
    lines = [ln.strip() for ln in (text or '').splitlines() if ln.strip()]
    lines = [ln for ln in lines if not ln.startswith(('mise ERROR Version', 'mise ERROR Run with'))]
    lines = [ln for ln in lines if not ln.startswith('from ')] or lines
    return ' / '.join(lines[-2:])[:400]


class Installer:
    """One plane's store and the mise that fills it. `run` is `subprocess.run` (a seam)."""

    def __init__(self, cfg: StoreConfig, *, emit=None, run=subprocess.run, network: str = '',
                 proxy: str = '', oci_runtime: str = ''):  # fmt: skip
        self.cfg = cfg
        self.emit = emit or (lambda ev: None)
        self._run = run
        self.network, self.proxy, self.oci_runtime = network, proxy, oci_runtime
        self.store = Store(
            cfg.root,
            NATIVE if cfg.plane == 'native' else slug(cfg.store_key or cfg.image),
            cfg.max_gb,
        )
        #: Lock fds this run holds (SH): GC never evicts what a running setup uses.
        self.held: list = []

    # -- where things are ------------------------------------------------------------------
    def _inner(self, host_path: str) -> str:
        """A store path as the COMMAND sees it (the cage's mount), from its host path."""
        rel = os.path.relpath(host_path, self.store.dir)
        return self.cfg.inner if rel == '.' else os.path.join(self.cfg.inner, rel)

    def _host(self, inner_path: str) -> str:
        rel = os.path.relpath(inner_path, self.cfg.inner)
        return os.path.normpath(os.path.join(self.store.dir, rel))

    def _exec(self, argv: list, *, build: str, env: dict, timeout_s: float):
        """Run `argv` (mise or a smoke) where this plane fills: natively, or in a fill container."""
        if self.cfg.plane == 'native':
            if argv[0] == 'mise':
                check_mise(self.cfg.mise_bin)
                argv = [self.cfg.mise_bin, *argv[1:]]
            return self._run(argv, cwd=f'{build}/neutral', env=env, capture_output=True,
                             text=True, timeout=timeout_s)  # fmt: skip
        if argv[0] == 'mise':
            check_mise(self.cfg.mise_bin, _platform().replace('darwin', 'linux'))
            argv = [runtime_fill.MISE, *argv[1:]]
        full = runtime_fill.fill_argv(
            self.cfg.runtime_bin, image=self.cfg.image, store_dir=self.store.dir,
            mise_bin=self.cfg.mise_bin, build=build, env=env, argv=argv, user=self.cfg.user,
            network=self.network, proxy=self.proxy, oci_runtime=self.oci_runtime,
        )  # fmt: skip
        return self._run(full, capture_output=True, text=True, timeout=timeout_s)

    def _env(self, build: str, *, compile_: bool = False, builders=None) -> dict:
        native = self.cfg.plane == 'native'
        b = build if native else runtime_fill.BUILD
        return mise_env(data=self.cfg.inner, build=b, neutral=f'{b}/neutral',
                        plane=self.cfg.plane, compile_=compile_, builders=builders)  # fmt: skip

    def _scratch(self):
        build = self.store.build_dir()
        return build, lambda: shutil.rmtree(build, ignore_errors=True)

    # -- the four calls ---------------------------------------------------------------------
    def available(self, lang: str, need: Need | None = None) -> list:  # noqa: ARG002
        """Every version mise has PREBUILT for this platform, oldest first; cached per process."""
        key = (self.cfg.plane, self.cfg.image, lang)
        if key not in _REMOTE:
            build, done = self._scratch()
            try:
                got = self._exec(mise_argv('ls-remote', lang), build=build,
                                 env=self._env(build), timeout_s=120)  # fmt: skip
            except subprocess.TimeoutExpired:
                raise RuntimeStop(f'Varic could not list the {lang} versions there are '
                                  '(timed out). Check this machine reaches the internet, then '
                                  'set up again.') from None  # fmt: skip
            finally:
                done()
            if got.returncode != 0:
                raise RuntimeStop(f'Varic could not list the {lang} versions there are: '
                                  f'{_tail(got.stderr or got.stdout)}')  # fmt: skip
            _REMOTE[key] = [v.strip() for v in got.stdout.splitlines() if v.strip()]
        return list(_REMOTE[key])

    def lookup(self, lang: str, version: str) -> Resolved | None:
        """A complete entry in the store, held SH for this run, or None."""
        if not valid_version(lang, version) or self.store.read(lang, version) is None:
            return None
        fd = self.store.lock(lang, version, exclusive=False)
        data = self.store.read(lang, version)
        if data is None:
            os.close(fd)
            return None
        self.held.append(fd)
        self.store.touch(lang, version)
        return self._resolved(lang, version, data, 'store')

    def ensure(self, lang: str, version: str, *, compile_ok: bool, extras=(),
               timeout_s: int = 1800) -> Resolved:  # fmt: skip
        """Install `lang@version` (prebuilt, or compiled when `compile_ok`) and its extras.
        RuntimeStop names what failed; the agent never starts after one."""
        hit = self.lookup(lang, version)
        if hit is not None:
            return hit
        mise_argv('install', lang, version)  # the wall, before any lock or folder exists
        fd = self.store.lock(lang, version, exclusive=True)
        try:
            data = self.store.read(lang, version)
            if data is None:
                self.store.gc(SIZE_MB.get(lang, 200))
                data = self._fill(lang, version, compile_ok, extras, timeout_s)
            self.store.share(fd)
        except BaseException:
            os.close(fd)
            raise
        self.held.append(fd)
        return self._resolved(lang, version, data, data.get('how') or 'prebuilt')

    def image_has(self, need: Need) -> Resolved | None:
        """What this plane already runs: the cage image's own runtime, or the person's PATH."""
        program, flag = SMOKE[need.lang]
        if self.cfg.plane == 'native' and need.lang == 'java' and platform.system() == 'Darwin':
            return runtime_check.machine_java(need, self._run)
        if self.cfg.plane == 'native':
            found = shutil.which(program, path=os.environ.get('PATH', ''))
            if not found:
                return None
            try:
                got = self._run([found, flag], capture_output=True, text=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                return None
            how, bins = 'machine', (os.path.dirname(found),)
        else:
            key = (self.cfg.image, need.lang)
            if key not in _IMAGE:
                argv = runtime_fill.probe_argv(
                    self.cfg.runtime_bin, image=self.cfg.image, script=f'{program} {flag} 2>&1',
                    user=self.cfg.user, network=self.network, oci_runtime=self.oci_runtime,
                )  # fmt: skip
                try:
                    _IMAGE[key] = self._run(argv, capture_output=True, text=True, timeout=120)
                except (OSError, subprocess.SubprocessError):
                    return None
            got, how, bins = _IMAGE[key], 'image', ()
        m = _VERSION_OUT.search(f'{got.stdout or ""}{got.stderr or ""}')
        if got.returncode != 0 or not m:
            return None
        return Resolved(need.lang, m.group(1), need.spec, need.source, how, bin_dirs=bins)

    def release(self) -> None:
        for fd in self.held:
            os.close(fd)
        self.held = []

    # -- a fill ----------------------------------------------------------------------------
    def _fill(self, lang, version, compile_ok, extras, timeout_s) -> dict:
        build, done = self._scratch()
        try:
            builders = self._builders(lang, build) if compile_ok else {}
            env = self._env(build, compile_=compile_ok, builders=builders)
            how = 'compiled' if compile_ok else 'prebuilt'
            paths, bins, extra_env = self._install(lang, version, build, env, timeout_s)
            for extra in extras:
                kind, _, name = extra.partition(':')
                if kind == 'tool' and name in EXTRA_LINE:
                    p, b, _ = self._install(name, self._newest(name), build, env, timeout_s)
                    paths, bins = paths + p, bins + b
                elif lang == 'rust' and kind in ('component', 'target'):
                    self._rustup(kind, name, version, build, env, timeout_s)
            size = sum(du(os.path.join(self.store.dir, p)) for p in paths)
            data = self.store.mark(lang, version, {
                'how': how, 'mise_version': MISE_VERSION, 'size_bytes': size,
                'paths': paths, 'bin_dirs': bins, 'env': extra_env,
            })  # fmt: skip
            return data
        finally:
            done()

    def _install(self, tool, version, build, env, timeout_s):
        """mise install + where, then a smoke run of the binary. Returns (rel paths, inner bin
        dirs, env pairs). Leftovers of an earlier dead fill are wiped first."""
        try:
            got = self._exec(mise_argv('install', tool, version), build=build, env=env,
                             timeout_s=timeout_s)  # fmt: skip
        except subprocess.TimeoutExpired:
            raise RuntimeStop(
                self._failed(tool, version, f'it took over {timeout_s // 60} min')
            ) from None
        if got.returncode != 0:
            self._wipe(tool, version)
            raise RuntimeStop(self._failed(tool, version, _tail(got.stderr or got.stdout)))
        if tool == 'rust':
            home = os.path.join(self.store.dir, 'rustup', 'toolchains')
            names = (
                [n for n in sorted(os.listdir(home)) if n.startswith(f'{version}-')]
                if os.path.isdir(home)
                else []
            )
            if not names:
                raise RuntimeStop(self._failed(tool, version, 'no toolchain folder after install'))
            rel = os.path.join('rustup', 'toolchains', names[0])
            inner = self._inner(os.path.join(self.store.dir, rel))
            bins = [f'{inner}/bin']
            pairs = [['RUSTUP_HOME', self._inner(os.path.join(self.store.dir, 'rustup'))],
                     ['RUSTUP_TOOLCHAIN', names[0]]]  # fmt: skip
        else:
            where = self._exec(
                mise_argv('where', tool, version), build=build, env=env, timeout_s=60
            )
            inner = (where.stdout or '').strip().splitlines()[-1:] or ['']
            host = self._host(inner[0])
            if (
                where.returncode != 0
                or not inner[0].startswith(self.cfg.inner)
                or not os.path.isdir(host)
            ):
                raise RuntimeStop(
                    self._failed(tool, version, _tail(where.stderr) or 'mise has no folder for it')
                )
            rel = os.path.relpath(host, self.store.dir)
            home = inner[0]
            if tool == 'java' and os.path.isdir(os.path.join(host, 'Contents', 'Home')):
                home = f'{home}/Contents/Home'
            bins = [f'{home}/bin']
            pairs = {'java': [['JAVA_HOME', home]], 'go': [['GOTOOLCHAIN', 'local']]}.get(tool, [])
        program, flag = SMOKE[tool]
        program = 'python' if tool == 'python' and version.startswith('2.') else program
        try:
            smoke = self._exec([f'{bins[0]}/{program}', *LOADS.get(tool, (flag,))], build=build,
                               env=env, timeout_s=120)  # fmt: skip
        except OSError as exc:  # natively, a binary the install did not make
            self._wipe(tool, version)
            raise RuntimeStop(self._failed(tool, version, f'it has no {program} ({exc.strerror})'))
        if smoke.returncode != 0:
            self._wipe(tool, version)
            out = f'{smoke.stderr or ""}{smoke.stdout or ""}'
            raise runtime_check.missing_extension(
                tool, version, out, self.cfg.plane
            ) or RuntimeStop(self._failed(tool, version, f'it does not run: {_tail(out)}'))
        if tool == 'go':
            b = build if self.cfg.plane == 'native' else runtime_fill.BUILD
            try:
                pairs += runtime_check.go_hello(
                    lambda argv, e: self._exec(argv, build=build, env=e, timeout_s=300),
                    f'{bins[0]}/go', host=f'{build}/tmp', inner=f'{b}/tmp', env=env,
                )  # fmt: skip
            except RuntimeStop as exc:
                self._wipe(tool, version)
                raise RuntimeStop(self._failed(tool, version, exc.sentence)) from None
        return [rel], bins, pairs

    def _wipe(self, tool: str, version: str) -> None:
        runtime_store.wipe(self.store.dir, tool, version)

    def _newest(self, tool: str) -> str:
        line = EXTRA_LINE[tool]
        found = [
            v for v in self.available(tool) if v.startswith(line + '.') and _EXTRA_VERSION.match(v)
        ]
        if not found:
            raise RuntimeStop(f'Varic found no {tool} {line}.x to install.')
        return max(found, key=lambda v: tuple(int(x) for x in v.split('.')))

    def _rustup(self, kind, name, version, build, env, timeout_s) -> None:
        if not re.match(r'^[a-z0-9_.-]+$', name):
            raise RuntimeStop(f'`{name}` is not a Rust {kind} Varic installs.')
        inner = self.cfg.inner
        argv = [f'{inner}/cargo/bin/rustup', kind, 'add', '--toolchain', version, name]
        renv = {**env, 'RUSTUP_HOME': f'{inner}/rustup', 'CARGO_HOME': f'{inner}/cargo'}
        got = self._exec(argv, build=build, env=renv, timeout_s=timeout_s)
        if got.returncode != 0:
            raise RuntimeStop(self._failed('rust', version, f'{kind} {name}: {_tail(got.stderr)}'))

    def _builders(self, lang: str, build: str) -> dict:
        """The pinned python-build / ruby-build (`runtime_check.fetch_builder`), by mise's key."""
        if lang not in _BUILDERS:
            return {}
        name, url, sha, key = _BUILDERS[lang]
        repo = runtime_check.fetch_builder(name, url, sha, build)
        inside = repo if self.cfg.plane == 'native' else f'{runtime_fill.BUILD}/{name}'
        return {key: inside}

    def _failed(self, tool: str, version: str, why: str) -> str:
        where = 'on this machine' if self.cfg.plane == 'native' else 'on the cloud sandbox'
        return f'Varic could not install {tool} {version} {where}: {why}.'

    def _resolved(self, lang, version, data, how) -> Resolved:
        return Resolved(
            lang, version, '', '', how,
            bin_dirs=tuple(data.get('bin_dirs') or ()),
            env=tuple(tuple(p) for p in data.get('env') or ()),
            size_mb=int(data.get('size_bytes') or 0) // (1024 * 1024),
        )  # fmt: skip
