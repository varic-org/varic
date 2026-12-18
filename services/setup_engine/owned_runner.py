"""Setup on the user's own server or on Gemini: Varic's own tool loop, one turn per call.

Why the owned loop and not pi: setup's shell is Varic's -- every command meets the classifier,
the cards and the sandbox. Claude hosts it in-process and codex mounts it as the runtime that
owns its tools; for a server or Gemini the loop is Varic's already (`vendor_tools.tool_round`,
which speaks both wires the connect found, and Google's), so the shell is called directly. Nothing has to be
installed on a box, no extension bridges a second process to the shell, and the model sees the
same tools Claude does. `RunnerSession` keeps the conversation across turns, as for codex.

`endpoint` is the connection as the plane hands it over: `{base_url, token, wire, accepts,
tool_support, window, execution_mode}`. On a box `base_url` is Varic's relay and `token` the
unit's job token; the server's own key never reaches the box (R435). A hosted vendor
(`provider='google'`) is the project's `key` instead, spent at the vendor -- or, on a box, at
`relay`, Varic's proxy for that vendor, the key a job token good only there.

Stop ends the loop itself, not only the conversation's wait on it: `cancel` is checked before
every round and every read, and a round in flight is let go the moment it is set (a silent
server would otherwise hold the loop for the round's whole timeout).
"""

from __future__ import annotations

import functools
import re
import types

#: Model rounds one turn may take before it is ended with what it has.
MAX_ROUNDS = 80
#: Times one turn re-fits itself after the server said the request was too long for it.
REFITS = 3
#: The most one round asks a hosted vendor to write. OpenRouter reserves credit for all of it
#: before it answers: a setup run died at 32,000 on "requires more credits, or fewer
#: max_tokens" (2026-12-18), while setup's longest logged answers are about 4,000 tokens.
HOSTED_MAX_TOKENS = 16_000
#: What a trimmed tool result is replaced with when the window runs short.
TRIMMED = '[earlier output trimmed to fit the model window]'

_PATH = {'type': 'object', 'properties': {'path': {'type': 'string'}}}
CATALOG = (
    {
        'name': 'read_file',
        'description': 'Read a file in the project, by its path relative to the project root.',
        'input_schema': {**_PATH, 'required': ['path']},
    },
    {
        'name': 'list_files',
        'description': 'List the files under a folder of the project (default: the root).',
        'input_schema': _PATH,
    },
    {
        'name': 'grep_code',
        'description': 'Search the project for a regular expression; `path` narrows it.',
        'input_schema': {
            'type': 'object',
            'properties': {'pattern': {'type': 'string'}, 'path': {'type': 'string'}},
            'required': ['pattern'],
        },
    },
)


def _read(name: str, args: dict, root: str) -> str:
    from llm_core import tools

    if name == 'read_file':
        return tools.read_file(str(args.get('path') or ''), project_root=root)
    if name == 'list_files':
        return tools.list_files(args.get('path') or None, project_root=root)
    return tools.grep_code(
        str(args.get('pattern') or ''), path=args.get('path') or None, project_root=root
    )


def refit(exc, window, refits: int):
    """The window to fit the next try into, after `exc`; None when it was not the server
    refusing a too-long request, it named no window, or this turn has re-fitted enough. The
    server's own number wins over one Varic did not know or got wrong; already at it, the
    server counts denser than Varic's estimate, so aim a quarter lower."""
    from llm_core import budget

    said = budget.said_window(exc)
    if refits >= REFITS or said is None or not budget.is_overflow(exc):
        return None
    return said if window is None or window > said else int(window * 0.75)


def _trim(messages: list) -> bool:
    """Replace the oldest untrimmed tool result with a stub; False when none is left."""
    for message in messages:
        for block in message.get('content') if isinstance(message.get('content'), list) else ():
            if block.get('type') == 'tool_result' and block.get('content') != TRIMMED:
                block['content'] = TRIMMED
                return True
    return False


class OwnedRunner:
    """`run_turn` as `RunnerSession` calls it, over the shell (`sources`) and the read tools."""

    def __init__(
        self, endpoint=None, cancel=None, *, provider='endpoint', key='', relay='', window=None
    ):
        self.endpoint = dict(endpoint or {})
        #: The model's window as Varic was told it (a gateway's listing), or None.
        self.window = window if isinstance(window, int) and window > 0 else None
        self.cancel = cancel
        self.provider = provider
        self.key = key
        self.relay = relay

    def _stopped(self) -> bool:
        return self.cancel is not None and self.cancel.is_set()

    def _target(self):
        from llm_core import provider_target
        from llm_core.providers import base

        if self.provider != 'endpoint':
            if not self.relay:
                return None, self.key
            # llm_core adds the API version itself; a job token is good at the relay only.
            root = re.sub(r'/v1(beta)?$', '', self.relay)
            base.add_relay(self.provider, root)
            return root, self.key
        e = self.endpoint
        return provider_target.resolve(
            'endpoint',
            '',
            base_url=e.get('base_url') or '',
            token=e.get('token') or '',
            execution_mode=e.get('execution_mode') or '',
            tool_support=e.get('tool_support') or '',
            wire=e.get('wire') or '',
            accepts=e.get('accepts') or (),
            needs_tools=True,
        )

    def run_turn(self, *args, **kwargs):
        """One turn. A refusal on the way (unreachable, a key it rejects, no tools, no room)
        reaches the user as its own sentence, not as a setup error."""
        from llm_core import vendor_tools as vt
        from setup_engine.llm import PlannerUnavailable

        try:
            return self._turn(*args, **kwargs)
        except vt.VendorRefused as exc:
            raise PlannerUnavailable(str(exc)) from exc

    def _turn(
        self,
        prompt,
        system,
        model,
        project_root,
        tool_call_cap,
        cap_message,
        on_status=None,
        on_delta=None,
        *,
        sources,
    ):
        from llm_core import budget
        from llm_core import vendor_tools as vt
        from setup_engine.shell import until_cancelled

        base_url, key = self._target()
        on_server = self.provider == 'endpoint'
        window = (
            self.endpoint.get('window') if on_server else self.window or budget.window_for(model)
        )
        messages = [{'role': 'user', 'content': prompt}]
        reads, texts, asked, refits = 0, [], False, 0
        for _ in range(MAX_ROUNDS):
            if self._stopped():
                break
            tools = list(sources.tools()) + (list(CATALOG) if reads < tool_call_cap else [])
            while True:
                max_tokens, refused = budget.budget_for(
                    window, budget.estimate(system, messages, tools)
                )
                if not refused or not _trim(messages):
                    break
            if refused:
                raise vt.VendorRefused(self.provider, budget.NO_ROOM)
            if not on_server:
                max_tokens = min(max_tokens, HOSTED_MAX_TOKENS)
            try:
                res = until_cancelled(
                    self.cancel,
                    functools.partial(
                        _round,
                        self.cancel,
                        self.provider,
                        model,
                        key,
                        messages,
                        tools,
                        system=system,
                        max_tokens=max_tokens,
                        base_url=base_url,
                        timeout=600.0,
                    ),
                )
            except Exception as exc:
                # Too long for the model: its oldest outputs go, to the window it named.
                fitted = refit(exc, window, refits)
                if fitted is None:
                    raise
                window, refits = fitted, refits + 1
                continue
            if self._stopped():
                break
            ids = [c['id'] for c in res.tool_calls]
            if on_delta is not None and (res.text or ids):
                on_delta(res.text or '', ids)
            if res.text:
                texts.append(res.text)
            if vt.wrote_nothing(res):
                # A thinker that stopped before a word: asked once, then refused, never ''.
                if asked:
                    raise vt.nothing_returned(self.provider)
                asked = True
                vt.ask_for_the_answer(messages)
                continue
            if not res.tool_calls:
                return types.SimpleNamespace(text=res.text)
            results = []
            for call in res.tool_calls:
                if self._stopped():
                    return types.SimpleNamespace(text=texts[-1] if texts else '')
                name, args = call['name'], call['input'] if isinstance(call['input'], dict) else {}
                if on_status is not None:
                    on_status(name, args)
                if any(t['name'] == name for t in CATALOG):
                    reads += 1
                    out = cap_message if reads > tool_call_cap else _read(name, args, project_root)
                else:
                    out, _ = sources.call(name, args)
                results.append((call['id'], out))
            messages += [vt.assistant_blocks(res), vt.tool_results_message(results)]
        return types.SimpleNamespace(text=texts[-1] if texts else '')


def _round(cancel, provider, *args, **kwargs):
    """One streamed round that hangs up on Stop: the abandoned turn's thread stops reading (and
    the server stops writing) instead of finishing an answer nobody will read."""
    from llm_core import vendor_tools as vt

    with vt.stop_on(cancel):
        return vt.tool_round(provider, *args, **kwargs)
