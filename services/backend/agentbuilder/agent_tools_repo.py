"""The repo-reading TOOLS a cloud agent step may call — `read_file` and `list_files`.

Split out of `agent_tools.py`, which keeps the Anthropic loop and the runtime that wraps
this. The seam is real: everything here is about reaching a repository through the
project's GitHub connector and wording the result for a model; nothing here knows what a
tool-use loop is. `_safe_tool_arg` and `_TOOL_FILE_LIMIT` moved with it because they are
only ever used by these bodies, and `agent_tools` re-exports both — several `exec_*`
modules and their suites import them from there.

THERE IS NO CHECKOUT ON THIS PLANE. Both tools are served by the project's GitHub
connector, through the same `read_source(...)` seam and the same connection resolution
(`_github_conn_id` + the registry's connector factory) that `ReadExec`'s `repo` capability
uses — so a project with a Connection, a ProjectCredential or the shared bot reads the
same way whichever of them does it.

WHY `list_files` EXISTS. `read_file` was the only tool in the catalog, so a step asked
about an unfamiliar repo had to invent exact repo-relative paths. On the first real Slack
question against `varic-org/checkout-sim` the model guessed every directory right and
every filename wrong, spent its budget on 404s, and answered out of README.md — while
telling the reader its source paths "returned 404", which a reader hears as "the code is
not there" rather than "I never found it". Sixteen files, one call away. See
`docs/BUILDING_SMART_FEATURES.md` R4 (tools, not handouts).
"""

from llm_core.tools.tree import render_listing

from .helpers import _github_conn_id, _trigger_field

# One file's worth of content handed back to the model. Truncation is MARKED, because a
# model reasoning about a file must not mistake the first half for the whole of it
# (same rule as `_summarize`).
_TOOL_FILE_LIMIT = 20_000


def _safe_tool_arg(value, limit=200):
    """A tool argument as it may appear in a TRACE or an error string.

    Tool arguments are written by the model, and a model can put anything in one —
    including a slab of the repository it has just been reading. The trace is persisted
    and rendered, so a value is collapsed to one line and capped, and a structured value
    is reported by its KEYS ONLY, never its contents. (Same discipline as
    orchestrator/workflow_engine._items_of, which puts only keys in its failure text.)
    """
    if isinstance(value, dict):
        keys = ', '.join(str(k) for k in list(value)[:10])
        return '{' + keys + '}'
    if isinstance(value, (list, tuple)):
        return f'[{len(value)} item(s)]'
    s = ' '.join(str(value).split())
    return s[:limit] + ('…' if len(s) > limit else '')


class _AgentTools:
    """The catalog tools one agent step may call, and the runtime that executes them.

    Failures come BACK TO THE MODEL as error results instead of failing the node: a step
    that has already read five files and reasoned about them must not throw all of that
    away because the sixth path was a typo.

    Only `read` band tools exist here. Nothing in this class writes, runs a command, or
    reaches any host other than the one the connector already talks to.
    """

    def __init__(self, project, github, ctx, tool_ids):
        self.project = project
        self.github = github  # (connection_id) -> GitHubConnector
        self.ctx = ctx
        self.ids = list(tool_ids)
        self._resolved = None  # (connector, repo, ref, ref_from), resolved once, reported once

    def schemas(self):
        from .agent_tools import _tool_schemas

        return _tool_schemas(self.ids)

    def withdraw(self, name):
        """A vendor refused this tool's schema: it leaves the offer for good."""
        self.ids = [i for i in self.ids if i != name]

    def call(self, name, args):
        """(text_for_the_model, is_error). Never raises."""
        args = args if isinstance(args, dict) else {}
        body = {'read_file': self._read_file, 'list_files': self._list_files}.get(name)
        if body is None:
            # Cannot normally happen — the model is only offered what `schemas()` lists —
            # but an unrecognised name must read as "no", never as an unchecked passthrough.
            self.ctx.emit(
                {'kind': 'tool', 'tool': _safe_tool_arg(name, 60), 'error': 'unknown tool'}
            )
            return (f'{_safe_tool_arg(name, 60)} is not a tool this step has.', True)
        return body(args)

    # --- reaching the repository at all ----------------------------------------
    def _reach(self, tool, safe):
        """`(connector, repo, ref, refusal)` — the connector both tools need, or the
        sentence to hand the model instead. Shared because a step that cannot reach the
        repository must hear the same thing whichever tool it called first."""
        try:
            connector, repo, ref, _from = self._target()
        except Exception as exc:  # noqa: BLE001 — a tool failure is a RESULT, not a raise
            self.ctx.emit(
                {'kind': 'tool', 'tool': tool, 'path': safe, 'error': _safe_tool_arg(exc, 140)}
            )
            return (
                None,
                '',
                None,
                (
                    f"{tool} cannot reach this project's repository: {_safe_tool_arg(exc, 200)}",
                    True,
                ),
            )
        if not (connector and repo):
            missing = 'a repository' if not repo else 'GitHub access'
            self.ctx.emit(
                {'kind': 'tool', 'tool': tool, 'path': safe, 'error': f'missing {missing}'}
            )
            return (
                None,
                '',
                None,
                (
                    f'{tool} cannot run: this project has no {missing} configured. '
                    'Say so rather than guessing what the repository contains.',
                    True,
                ),
            )
        return connector, repo, ref, None

    # --- read_file -------------------------------------------------------------
    def _read_file(self, args):
        path = args.get('path')
        safe = _safe_tool_arg(path)
        if not isinstance(path, str) or not path.strip():
            keys = ', '.join(str(k) for k in args) or 'none'
            self.ctx.emit(
                {'kind': 'tool', 'tool': 'read_file', 'error': 'no path', 'arg_keys': keys}
            )
            return (f'read_file needs a `path` string; the call had keys: {keys}.', True)
        path = path.strip()
        connector, repo, ref, refusal = self._reach('read_file', safe)
        if refusal:
            return refusal
        try:
            content = connector.read_source('repo', {'repo': repo, 'path': path, 'ref': ref})
        except Exception as exc:  # noqa: BLE001 — a tool failure is a RESULT, not a raise
            self.ctx.emit(
                {
                    'kind': 'tool',
                    'tool': 'read_file',
                    'repo': repo,
                    'ref': ref or 'default',
                    'path': _safe_tool_arg(path),
                    'error': _safe_tool_arg(exc, 140),
                }
            )
            return (f'read_file failed for {path}: {_safe_tool_arg(exc, 200)}', True)
        content = content or ''
        self.ctx.emit(
            {
                'kind': 'tool',
                'tool': 'read_file',
                'repo': repo,
                'ref': ref or 'default',
                'path': _safe_tool_arg(path),
                'chars': len(content),
            }
        )
        if len(content) > _TOOL_FILE_LIMIT:
            cut = len(content) - _TOOL_FILE_LIMIT
            content = content[:_TOOL_FILE_LIMIT] + f'\n…[truncated {cut} chars]'
        return (content or '(this file is empty)', False)

    # --- list_files ------------------------------------------------------------
    def _list_files(self, args):
        """The discovery half. `path` is OPTIONAL — a first call must not need knowledge
        the step does not have yet, which is the whole defect this tool closes."""
        raw = args.get('path')
        path = raw.strip().strip('/') if isinstance(raw, str) else ''
        safe = _safe_tool_arg(path or '.')
        connector, repo, ref, refusal = self._reach('list_files', safe)
        if refusal:
            return refusal
        try:
            paths, truncated = connector.read_source(
                'repo.tree', {'repo': repo, 'path': path, 'ref': ref}
            )
        except Exception as exc:  # noqa: BLE001 — a tool failure is a RESULT, not a raise
            self.ctx.emit(
                {
                    'kind': 'tool',
                    'tool': 'list_files',
                    'repo': repo,
                    'ref': ref or 'default',
                    'path': safe,
                    'error': _safe_tool_arg(exc, 140),
                }
            )
            return (
                f'list_files failed for {path or "the repository root"}: '
                f'{_safe_tool_arg(exc, 200)}',
                True,
            )
        self.ctx.emit(
            {
                'kind': 'tool',
                'tool': 'list_files',
                'repo': repo,
                'ref': ref or 'default',
                'path': safe,
                'files': len(paths),
                'truncated': bool(truncated),
            }
        )
        # GitHub GIVES UP on a very large tree and says so in the payload. Passing that
        # off as a complete listing would be the confident-and-wrong answer this tool
        # exists to end, so it is stated FIRST and it names the move that fixes it.
        incomplete = (
            'INCOMPLETE: GitHub could not return this whole tree in one call (the '
            'repository is too large). What follows is the part it returned, not all of '
            'it — pass a folder as `path` to list that folder directly.'
            if truncated
            else ''
        )
        return (
            render_listing(
                [_safe_tool_arg(p, 400) for p in paths],
                f'{path}/' if path else '',
                incomplete=incomplete,
            ),
            False,
        )

    # --- where a file is read FROM ---------------------------------------------
    def _target(self):
        if self._resolved is None:
            cid = _github_conn_id(self.project, self.ctx)
            connector = self.github(cid)
            repo = self._repo()
            ref, ref_from = self._ref(connector, repo) if (connector and repo) else (None, '')
            self._resolved = (connector, repo, ref, ref_from)
            if connector and repo:
                self.ctx.emit(
                    {
                        'kind': 'tools_target',
                        'repo': repo,
                        'ref': ref or 'default',
                        # WHERE the ref came from, so an answer can say which code it read.
                        # Without this the trace says "default" for two different things:
                        # a run that chose the default branch and a run that never had a
                        # branch to choose. A Slack mention is always the second.
                        'ref_from': ref_from,
                        'tools': self.ids,
                    }
                )
        return self._resolved

    def _inp(self):
        inp = self.ctx.config.get('input')
        return inp if isinstance(inp, dict) else {}

    def _repo(self):
        inp = self._inp()
        return (
            self.ctx.config.get('repo')
            or inp.get('repo')
            or _trigger_field(self.ctx.run, 'repo')
            or getattr(self.project, 'github_repo', '')
            or ''
        ).strip()

    def _ref(self, connector, repo):
        """`(ref, where_it_came_from)` — the ref every tool on this step reads at.

        A step reviewing a PR must read the code IT IS REVIEWING, not whatever the default
        branch happens to hold — those differ by exactly the change under review, which is
        the only part that matters. The webhook trigger already carries the head branch
        (`branch`); a manual run carries only a number, so the head is looked up once.

        THE LAST RUNG IS DELIBERATE, NOT A FALL-THROUGH. A Slack mention carries no branch
        of any kind — not in the config, not in the input, not on the trigger — so every
        rung above misses and the step used to read the implicit default with `ref=None`
        and report the word "default", which is not something a reader can check. So the
        repository is asked for the default branch BY NAME. Failing that is not fatal:
        `ref=None` still reads the implicit default, exactly as before, and the source
        says the name is unknown rather than pretending otherwise.
        """
        inp = self._inp()
        for value, source in (
            (self.ctx.config.get('ref'), "this step's configured ref"),
            (inp.get('head_branch'), "the step's input (head_branch)"),
            (inp.get('branch'), "the step's input (branch)"),
            (_trigger_field(self.ctx.run, 'branch'), 'the trigger (branch)'),
            (_trigger_field(self.ctx.run, 'head_branch'), 'the trigger (head_branch)'),
        ):
            branch = value.strip() if isinstance(value, str) else ''
            if branch:
                return branch, source
        number = (
            inp.get('pr_number') or inp.get('number') or _trigger_field(self.ctx.run, 'pr_number')
        )
        if number:
            try:
                meta = connector.client.get_pr_meta(repo, int(number))
                head = ((meta.get('head') or {}).get('ref') or '').strip()
                if head:
                    return head, "the pull request's head branch"
            except Exception as exc:  # noqa: BLE001 — a lookup miss falls back, loudly
                self.ctx.emit(
                    {
                        'kind': 'tools_ref',
                        'note': 'could not resolve the PR head branch; '
                        'reading the default branch instead',
                        'error': _safe_tool_arg(exc, 140),
                    }
                )
        try:
            default = connector.client.default_branch(repo)
        except Exception:  # noqa: BLE001 — naming the ref is a nicety, never a failure
            default = ''
        default = default.strip() if isinstance(default, str) else ''
        if default:
            return default, "the repository's default branch (nothing named a branch)"
        self.ctx.emit(
            {
                'kind': 'tools_ref',
                'note': 'nothing named a branch and the default branch could not be '
                'named; reading the repository default',
            }
        )
        return None, "the repository's default branch (name unknown)"
