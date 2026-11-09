"""The workflow invariant as a test: the vendor's API is never the MCP client (R336).

`.claude/rules/workflow-invariants.md`, rule 1 — *own the tool loop; never let a vendor's
API be the client*. Project sources shipped first on exactly one wire, Anthropic's
server-side connector (`betas=['mcp-client-2025-11-20']`, `mcp_servers=[…]` beside a
`mcp_toolset` per server), and that shape failed the WHOLE request when any one source was
down, did not say which, carried one Bearer token and no header map, and worked on one
vendor. `docs/private/OWNED_MCP_CLIENT_PLAN.md` replaced it with the client in `llm_core/sources/`;
this gate is what keeps it replaced.

AST-based, like `devtools/test_no_direct_vendor_clients.py`: prose may say `mcp_servers`
(this docstring does), code may not. What is forbidden in a production module:

  - the keyword `mcp_servers=` on any call EXCEPT the Agent SDK's own `ClaudeAgentOptions`
    — the bare name imported as `from claude_agent_sdk import ClaudeAgentOptions`, not an
    alias, not `x.ClaudeAgentOptions`, not a local `def` wearing the name — and even there
    the value must be IN-PROCESS servers (plan D4): a `create_sdk_mcp_server(...)` call, a
    dict of them, or a name this module bound to one (directly, or by unpacking a builder
    that was handed `create_sdk_mcp_server` as an argument, which is how `agent_sdk.py`
    gets `servers` from `toolset.register`). A dict or constant carrying `type: http|sse|
    stdio` or a `url` / `command` key is an external server handed to the SDK to dial;
  - the SDK's typed escape hatches: `McpHttpServerConfig`, `McpSSEServerConfig`,
    `McpStdioServerConfig`;
  - the beta namespace on any client: `betas=` as a keyword on any call, and `.beta` as
    an attribute anywhere — the connector lived on `client.beta.messages.create`;
  - the wire literals `'mcp_servers'` / `'mcp_toolset'` (a payload key, a tool type tag) and
    any `'mcp-client-…'` beta, as a constant, a bytes constant, or a `+` of constants;
  - `'pause_turn'` — a vendor-run session spanning turns was the only reason the loop
    resumed one, and the loop is ours now;
  - `'VARIC_SOURCES_CLIENT'` — the dark-launch key that chose between the two clients
    (plan D8). There is one client; a key that picks it is the connector's way back in.

A string assembled at run time (`f'mcp_{kind}'`, `B + suffix`) is beyond a static gate and
is not claimed; `betas=` and `.beta` are refused wholesale so the assembled string has no
call to ride on.

WHAT IS WALKED. Every package directory under `services/` — `backend`, `orchestrator`,
`llm_core`, `runner`, `setup_core`, `integrations`, every `*_core` — plus the loose modules
beside them, and the test fails if any package yields nothing: a gate over an empty haystack
is the rulebook's named trap. The set is READ OFF THE TREE, never listed here, so a new
package joins the scan by existing; this prose is an example, not the register. (`preview_core`
left it 2026-09-20 with the preview feature. It is named here only because deleting a package
leaves a source-free `__pycache__/` behind on every machine that ran it, and this gate is what
says so: "nothing scanned" is a stale directory to remove, not a reason to loosen the walk.)
Tests are exempt (a test that asserts the ABSENCE of `mcp_servers` on a request has to spell
it): `test_*.py`, `tests.py`, and anything under a `tests/` or `conformance/` directory,
harnesses included. A `*_harness.py` at a PRODUCTION path is
production and is scanned — `devtools/api/core_harness.py` is one.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_no_vendor_mcp_client
"""

import ast
import tempfile
import unittest
from pathlib import Path

_SERVICES = Path(__file__).resolve().parents[3]
_SKIP_DIRS = {'__pycache__', 'migrations', 'tests', 'conformance', 'node_modules', '.venv'}

_KEYWORD = 'mcp_servers'
_SDK_MODULE = 'claude_agent_sdk'
_SDK_OPTIONS = 'ClaudeAgentOptions'
_SDK_FACTORY = 'create_sdk_mcp_server'
_EXTERNAL_TYPES = {'http', 'sse', 'stdio'}
_EXTERNAL_KEYS = {'url', 'command'}
_NAMES = {'McpHttpServerConfig', 'McpSSEServerConfig', 'McpStdioServerConfig'}
_LITERALS = {'mcp_servers', 'mcp_toolset', 'pause_turn', 'VARIC_SOURCES_CLIENT'}
_LITERAL_PREFIX = 'mcp-client-'

_FACTORY_BUILT = object()  # a name bound by unpacking a builder handed the SDK factory


def _callee(call):
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def _folded(node):
    """The string a constant expression spells: a str/bytes constant, or `+` of them."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bytes):
            return node.value.decode('utf-8', 'replace')
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _folded(node.left), _folded(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _sdk_options_is_the_bare_import(tree):
    """True iff `ClaudeAgentOptions` in this module can only mean the SDK's class: imported
    unaliased from `claude_agent_sdk`, and never rebound by a def, a class or an assignment."""
    imported = any(
        isinstance(n, ast.ImportFrom)
        and n.module == _SDK_MODULE
        and any(a.name == _SDK_OPTIONS and a.asname is None for a in n.names)
        for n in ast.walk(tree)
    )
    if not imported:
        return False
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if n.name == _SDK_OPTIONS:
                return False
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and t.id == _SDK_OPTIONS:
                    return False
    return True


def _bindings(tree):
    """`{name: value node}` for every simple assignment in the module, and the marker
    `_FACTORY_BUILT` for a name unpacked from a call that was handed the SDK factory."""
    out = {}
    for n in ast.walk(tree):
        if not isinstance(n, ast.Assign):
            continue
        for t in n.targets:
            if isinstance(t, ast.Name):
                out[t.id] = n.value
            elif isinstance(t, ast.Tuple) and isinstance(n.value, ast.Call):
                handed = any(isinstance(a, ast.Name) and a.id == _SDK_FACTORY for a in n.value.args)
                for elt in t.elts:
                    if isinstance(elt, ast.Name):
                        out[elt.id] = _FACTORY_BUILT if handed else n.value
    return out


def _external(dict_node):
    keys = {k.value for k in dict_node.keys if isinstance(k, ast.Constant)}
    if keys & _EXTERNAL_KEYS:
        return True
    for k, v in zip(dict_node.keys, dict_node.values, strict=True):
        if isinstance(k, ast.Constant) and k.value == 'type':
            if isinstance(v, ast.Constant) and v.value in _EXTERNAL_TYPES:
                return True
    return False


def _not_in_process(value, bindings, depth=0):
    """Why this `mcp_servers=` value is not provably in-process servers, or ''."""
    if depth > 4:
        return 'is bound too deep to follow'
    if value is _FACTORY_BUILT:
        return ''
    if isinstance(value, ast.Call):
        return '' if _callee(value) == _SDK_FACTORY else f'calls {_callee(value) or "?"}()'
    if isinstance(value, ast.Dict):
        if _external(value):
            return 'declares an external server (type/url/command)'
        for v in value.values:
            why = _not_in_process(v, bindings, depth + 1)
            if why:
                return why
        return ''
    if isinstance(value, ast.Name):
        if value.id not in bindings:
            return f'{value.id} is not bound to {_SDK_FACTORY} in this module'
        return _not_in_process(bindings[value.id], bindings, depth + 1)
    if isinstance(value, ast.Constant):
        return 'is a constant'
    return 'is not an in-process server'


def offenders(tree):
    """`[(lineno, what)]` — every way a module hands a source to a vendor to dial."""
    out = []
    allow_sdk = _sdk_options_is_the_bare_import(tree)
    bindings = _bindings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            callee = _callee(node)
            for kw in node.keywords:
                if kw.arg == 'betas':
                    out.append((node.lineno, f'passes betas= to {callee or "a call"}()'))
                if kw.arg != _KEYWORD:
                    continue
                exempt = allow_sdk and isinstance(node.func, ast.Name) and callee == _SDK_OPTIONS
                if not exempt:
                    out.append((node.lineno, f'passes {_KEYWORD}= to {callee or "a call"}()'))
                    continue
                why = _not_in_process(kw.value, bindings)
                if why:
                    out.append((node.lineno, f'{_SDK_OPTIONS}({_KEYWORD}=…) {why}'))
        elif isinstance(node, ast.Name) and node.id in _NAMES:
            out.append((node.lineno, f'names {node.id}'))
        elif isinstance(node, ast.Attribute):
            if node.attr in _NAMES:
                out.append((node.lineno, f'names {node.attr}'))
            elif node.attr == 'beta':
                out.append((node.lineno, 'reaches .beta'))
        else:
            spelled = _folded(node) if isinstance(node, (ast.Constant, ast.BinOp)) else None
            if spelled is not None and (
                spelled in _LITERALS or spelled.startswith(_LITERAL_PREFIX)
            ):
                out.append((node.lineno, f'spells {spelled!r}'))
    return sorted(set(out))


def _production_modules(root):
    """Every `.py` under `root` that is not a test: `test_*.py`, `tests.py`, and anything
    under a `tests/` or `conformance/` directory are exempt — a harness in a test tree
    included. A harness anywhere else is production and is walked."""
    for path in sorted(root.rglob('*.py')):
        rel = path.relative_to(root)
        if _SKIP_DIRS & set(rel.parts[:-1]):
            continue
        if rel.name.startswith('test_') or rel.name == 'tests.py':
            continue
        yield path


def _roots():
    return sorted(d for d in _SERVICES.iterdir() if d.is_dir() and d.name not in _SKIP_DIRS)


class NoVendorMcpClient(unittest.TestCase):
    def test_production_code_hands_no_source_to_a_vendor(self):
        found = []
        roots = _roots()
        self.assertGreater(len(roots), 5, 'services/ has fewer packages than the repo does')
        loose = [p for p in _SERVICES.glob('*.py') if not p.name.startswith('test_')]
        for root in roots:
            modules = list(_production_modules(root))
            self.assertGreater(len(modules), 0, f'{root.name}: nothing scanned')
            for path in modules + (loose if root is roots[0] else []):
                tree = ast.parse(path.read_text(encoding='utf-8'))
                rel = path.relative_to(_SERVICES)
                found.extend(f'{rel}:{lineno} {what}' for lineno, what in offenders(tree))
        self.assertEqual(
            found,
            [],
            'a source is dialled by the owned client in llm_core.sources, never by a '
            "vendor's API — the invariant in .claude/rules/workflow-invariants.md:\n"
            + '\n'.join(found),
        )

    def test_a_harness_at_a_production_path_is_scanned(self):
        """`_harness.py` is a TEST-tree naming convention, not a production exemption:
        `devtools/api/core_harness.py` is production. Planted, so the rule cannot rot."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'pkg' / 'tests').mkdir(parents=True)
            (root / 'pkg' / 'conformance').mkdir()
            (root / 'pkg' / 'x_harness.py').write_text("k = 'mcp_toolset'\n")
            (root / 'pkg' / 'tests' / 'y_harness.py').write_text("k = 'mcp_toolset'\n")
            (root / 'pkg' / 'conformance' / '_z_harness.py').write_text("k = 'mcp_toolset'\n")
            (root / 'pkg' / 'test_w.py').write_text("k = 'mcp_toolset'\n")
            walked = [p.relative_to(root).as_posix() for p in _production_modules(root)]
        self.assertEqual(walked, ['pkg/x_harness.py'])
        self.assertEqual(offenders(ast.parse("k = 'mcp_toolset'\n")), [(1, "spells 'mcp_toolset'")])

    def test_the_detector_sees_the_connector_it_exists_to_refuse(self):
        """The shape that shipped, verbatim: every part of it is named, so a gate that
        went blind to one part would fail here before it passed for the wrong reason."""
        tree = ast.parse(
            'import os\n'
            "key = os.environ.get('VARIC_SOURCES_CLIENT')\n"
            'resp = client.beta.messages.create(\n'
            "    betas=['mcp-client-2025-11-20'],\n"
            "    mcp_servers=[{'type': 'url', 'name': 'logs', 'url': u}],\n"
            "    tools=[{'type': 'mcp_toolset', 'mcp_server_name': 'logs'}],\n"
            ')\n'
            "if resp.stop_reason == 'pause_turn':\n"
            "    payload['mcp_servers'] = servers\n"
            'cfg = McpHttpServerConfig(url=u)\n'
            "old = ['mcp-' + 'client-2025-04-04', b'mcp_servers']\n"
        )
        self.assertEqual(
            [what for _line, what in offenders(tree)],
            [
                "spells 'VARIC_SOURCES_CLIENT'",
                'passes betas= to create()',
                'passes mcp_servers= to create()',
                'reaches .beta',
                "spells 'mcp-client-2025-11-20'",
                "spells 'mcp_toolset'",
                "spells 'pause_turn'",
                "spells 'mcp_servers'",
                'names McpHttpServerConfig',
                "spells 'mcp-client-2025-04-04'",
                "spells 'mcp_servers'",
            ],
        )

    def test_the_beta_namespace_is_refused_however_it_is_reached(self):
        """A beta string built at run time has nothing to ride on: the keyword and the
        attribute are refused on their own, whatever the value."""
        self.assertEqual(
            offenders(ast.parse("client.messages.create(betas=[B + '-2025-11-20'])\n")),
            [(1, 'passes betas= to create()')],
        )
        self.assertEqual(
            offenders(ast.parse('ns = client.beta\nns.messages.create(model=m)\n')),
            [(1, 'reaches .beta')],
        )

    def test_the_in_process_sdk_servers_are_not_the_connector(self):
        """D4: the local Claude path hands the Agent SDK the owned client's tools as an
        in-process server, under the SDK's own keyword. Exactly `agent_sdk.py`'s shape
        passes — the bare import, a name unpacked from the builder that was handed the
        factory — and so does a factory call bound directly. Prose is never an offence."""
        sdk = 'from claude_agent_sdk import ClaudeAgentOptions, create_sdk_mcp_server\n'
        for src in (
            sdk + 'servers, allowed = toolset.register(tool, create_sdk_mcp_server)\n'
            'opts = ClaudeAgentOptions(mcp_servers=servers)\n',
            sdk + 'srv = create_sdk_mcp_server("orch", tools=[])\n'
            'opts = ClaudeAgentOptions(mcp_servers={"orch": srv})\n',
            sdk
            + 'opts = ClaudeAgentOptions(mcp_servers={"orch": create_sdk_mcp_server("orch")})\n',
            '"""(mcp_servers, allowed) for one turn."""\n',
        ):
            self.assertEqual(offenders(ast.parse(src)), [], src)

    def test_the_sdk_exemption_is_exactly_the_bare_import_with_in_process_values(self):
        """Every way of wearing the SDK's name without being it, and every way of handing
        it an external server, is refused."""
        sdk = 'from claude_agent_sdk import ClaudeAgentOptions\n'
        cases = {
            'an alias': 'from claude_agent_sdk import ClaudeAgentOptions as O\n'
            'O(mcp_servers={"x": cfg})\n',
            'attribute-qualified': 'vendor.ClaudeAgentOptions(mcp_servers={"x": cfg})\n',
            'no import at all': 'ClaudeAgentOptions(mcp_servers={"x": cfg})\n',
            'a local def': sdk + 'def ClaudeAgentOptions(**kw):\n    return kw\n'
            'ClaudeAgentOptions(mcp_servers={"x": cfg})\n',
            'a rebinding': sdk + 'ClaudeAgentOptions = shim\n'
            'ClaudeAgentOptions(mcp_servers={"x": cfg})\n',
            'an http dict': sdk
            + 'ClaudeAgentOptions(mcp_servers={"logs": {"type": "http", "url": u}})\n',
            'a stdio dict': sdk
            + 'ClaudeAgentOptions(mcp_servers={"m": {"type": "stdio", "command": "npx"}})\n',
            'a dict through a name': sdk + 'servers = {"logs": {"type": "sse", "url": u}}\n'
            'ClaudeAgentOptions(mcp_servers=servers)\n',
            'an unbound name': sdk + 'ClaudeAgentOptions(mcp_servers=servers)\n',
            'a constant': sdk + 'ClaudeAgentOptions(mcp_servers="logs")\n',
            'another builder': sdk + 'servers = build_servers(u)\n'
            'ClaudeAgentOptions(mcp_servers=servers)\n',
            'unpacked from a builder not handed the factory': sdk
            + 'servers, allowed = toolset.register(tool)\n'
            'ClaudeAgentOptions(mcp_servers=servers)\n',
        }
        for name, src in cases.items():
            got = offenders(ast.parse(src))
            self.assertTrue(got, f'{name}: not refused\n{src}')
            self.assertTrue(all('mcp_servers' in what for _l, what in got), (name, got))


if __name__ == '__main__':
    unittest.main()
