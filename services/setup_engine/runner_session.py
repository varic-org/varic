"""A setup conversation on a runner that answers ONE turn per call (codex, Gemini, a server).

Claude's session is a live process that remembers the conversation. A vendor CLI is started
fresh for every turn and remembers nothing, so this keeps the conversation itself and hands
it back each time: what was said, what was answered, and what was run with what result. The
commands come from the shell's own log rather than from the model's account of them.

The shell rides every turn as the runtime that owns its tools (`stdio_proxy.owns_its_tools`),
so the CLI's own shell is off and every command meets Varic's classifier, cards and sandbox,
exactly as on Claude.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

#: How much of the conversation so far one turn is handed back, in characters, at most: a
#: known window smaller than that sizes it (`budget.history_chars`).
HISTORY_CHARS = 40_000
#: One earlier answer, and one command line, are kept to this much.
_ANSWER_CHARS = 6_000
_COMMANDS = 60


def _clip(text: str, n: int) -> str:
    text = text or ''
    return text if len(text) <= n else text[: n // 2] + '\n[…]\n' + text[-n // 2 :]


def commands_so_far(log: list) -> str:
    """What this conversation ran, newest last: the command, and how it ended."""
    lines = []
    for entry in (log or [])[-_COMMANDS:]:
        argv = ' '.join(str(a) for a in entry.get('argv') or [])[:200]
        if not argv:
            continue
        if entry.get('refused'):
            lines.append(f'- `{argv}` -> refused: {str(entry["refused"])[:160]}')
        elif entry.get('background'):
            lines.append(f'- `{argv}` -> started as service {entry["background"]!r}')
        else:
            lines.append(f'- `{argv}` -> exit {entry.get("exit_code")}')
    return '\n'.join(lines)


class RunnerSession:
    """`say`, `set_model`, `interrupt`, `close`: the part of a session setup uses."""

    def __init__(
        self,
        *,
        runner_for,
        system: str,
        model: str,
        tool_call_cap: int,
        cap_message: str,
        project_root: str,
        shell,
        on_status=None,
        on_round=None,
        window=None,
    ):
        from llm_core import budget

        fits = budget.history_chars(window)
        self._history = HISTORY_CHARS if fits is None else min(HISTORY_CHARS, fits)
        self._runner_for = runner_for
        self._system = system
        self._model = model
        self._cap = tool_call_cap
        self._cap_message = cap_message
        self._root = project_root
        self._shell = shell
        self._on_status = on_status
        self._on_round = on_round
        #: `(what was said, what was answered)`, oldest first. The first is the task itself.
        self._turns: list = []
        self._closed = False

    def _prompt(self, prompt: str) -> str:
        if not self._turns:
            return prompt
        task, first_answer = self._turns[0]
        parts = [
            'This continues a conversation. You remember nothing of it yourself, so here it is.',
            f'## The task you were given\n{_clip(task, _ANSWER_CHARS * 2)}',
            f'## Your first answer\n{_clip(first_answer, _ANSWER_CHARS)}',
        ]
        later, room = [], self._history
        for said, answered in reversed(self._turns[1:]):
            block = (
                f'### They said\n{_clip(said, _ANSWER_CHARS)}\n'
                f'### You answered\n{_clip(answered, _ANSWER_CHARS)}'
            )
            room -= len(block)
            if room < 0:
                break
            later.append(block)
        if later:
            parts.append('## Since then\n' + '\n\n'.join(reversed(later)))
        ran = commands_so_far(getattr(self._shell, 'log', []))
        if ran:
            parts.append(
                "## What you have run so far (from Varic's own record)\n"
                + ran
                + '\nServices you started are still up unless a line says otherwise.'
            )
        parts.append(f'## Now\n{prompt}')
        return '\n\n'.join(parts)

    def say(self, prompt: str, cap: int | None = None):
        if self._closed:
            raise RuntimeError('the session is closed')
        runner = self._runner_for(self._model)
        rounds = self._on_round
        result = runner.run_turn(
            self._prompt(prompt),
            self._system,
            self._model,
            self._root,
            cap or self._cap,
            self._cap_message,
            self._on_status,
            (lambda *said: rounds(*said)) if rounds is not None else None,
            sources=self._shell,
        )
        text = getattr(result, 'text', '') or ''
        self._turns.append((prompt, text))
        # The same line Claude's session leaves, so a sent log says which model answered.
        log.info('turn done (model=%s): %s answer chars', self._model, len(text))
        return result

    def set_model(self, model: str) -> None:
        """The model for every later turn. The conversation is this object's, so it is kept."""
        self._model = model

    def interrupt(self) -> None:
        """A turn in flight ends on its own: the shell answers every call with its refusal
        once Stop is pressed, and the CLI then has nothing left to do but answer."""

    def close(self) -> None:
        self._closed = True

    def kill(self) -> None:
        """Nothing outlives a turn here -- each one is its own process -- so this is `close`."""
        self._closed = True
