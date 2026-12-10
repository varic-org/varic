"""A message typed while a command runs gets an answer now, not after the command.

The agent reads a message only between commands, so "which branch are you on?" typed during a
ten-minute image build waited ten minutes. Here Varic answers it at once with ONE plain model
call over what the run knows -- branch, the command running, what ran, what is up, what is
asked -- and no tools: it reads the run, it never acts on it. The message still goes to the
agent as before, with the reply beside it, so an instruction in it is followed by the agent
when the command ends; the reply only says so.

Same model the run is on, through the one completion door (`vendor_complete`), so it works on
every vendor that has a key here. A run with no key to spend (a Claude sign-in, a ChatGPT
sign-in) has no such door: the message waits for the agent, as before. Never raises.
"""

from __future__ import annotations

import logging
import threading

from setup_engine import live

log = logging.getLogger(__name__)

SYSTEM = (
    "You are Varic, setting up a software project on the person's machine. A command is "
    'running right now and the person typed a message. Answer it in one to three short '
    'sentences, plain words, from the run state below only -- never guess a fact it does not '
    'hold; say you will know once the command ends. You cannot act now: if the message asks '
    'for a change (another version, another branch, skip something), say it will be done '
    'after the current command finishes. Never claim anything already changed.'
)

#: Told to the agent beside the person's message, so it neither repeats nor contradicts it.
TOLD = (
    "While your last command ran, Varic already answered the person's message above from the "
    'run state: "{reply}". Do not answer it again; act on any instruction in it.'
)


def _secs(s) -> str:
    s = int(s or 0)
    return f'{s}s' if s < 60 else f'{s // 60}m {s % 60:02d}s'


def facts(conv) -> str:
    """What the run knows, as lines. Command text is the shell's masked step id."""
    shell, snap = conv.shell, live.snapshot(conv) or {}
    lines = []
    b = conv.branch or {}
    if b.get('name'):
        sha = str(b.get('commit') or '')[:7]
        dflt = f" (the repository's default is `{b['default']}`)" if b.get('default') else ''
        lines.append(f'Branch checked out: `{b["name"]}`{f" @{sha}" if sha else ""}{dflt}')
    lines.append(f'Model: {conv.model}')
    lines.append(f'Where it runs: {"a sandbox box" if conv.machine is not None else "this Mac"}')
    if snap.get('command'):
        lines.append(f'Running now: `{snap["command"]}` for {_secs(snap.get("command_s"))}')
    lines.append(
        f'Setup running for {_secs(snap.get("elapsed_s"))}; '
        f'{snap.get("done", 0)} commands passed, {snap.get("failed", 0)} failed'
    )
    if shell is not None:
        ran = [e for e in shell.recorded() if e.get('argv')][-8:]
        if ran:
            lines.append('Last commands:')
            for e in ran:
                how = (
                    'running in the background'
                    if e.get('background') and not e.get('ended')
                    else (e.get('refused') or f'exit {e.get("exit_code", "?")}')
                )
                lines.append(f'- `{shell._step_id(e["argv"])}` -> {how}')
    asks = [a.get('question') or '' for a in conv.inbox.pending()]
    if asks:
        lines.append('Waiting for the person to answer: ' + ' | '.join(asks))
    apps = getattr(conv, 'compose_apps', None) or []
    if apps:
        lines.append('Runs the app with docker compose: ' + ', '.join(a.service for a in apps))
    return '\n'.join(lines)


def _target(conv):
    """(provider, key, base_url) to spend, or None when there is no key-shaped door."""
    from llm_core.catalog import model_catalog_gen as catalog
    from setup_engine.owned_runner import OwnedRunner

    provider = catalog.provider_for(conv.model)
    if not provider:
        return None
    if provider == 'endpoint':
        base_url, key = OwnedRunner(conv.endpoint)._target()
        return (provider, key, base_url) if base_url else None
    key = conv.provider_keys.get(provider) or ''
    if not key:
        return None
    base_url, key = OwnedRunner(
        provider=provider, key=key, relay=conv.base_urls.get(provider) or ''
    )._target()
    return provider, key, base_url


def due(conv) -> bool:
    """A foreground command is running, so the agent will not read a message for a while."""
    shell = conv.shell
    return shell is not None and shell.current is not None and not conv.cancel.is_set()


def answer(conv, text: str, *, complete=None) -> str:
    """The reply, or '' when there is no door or the call fails."""
    target = _target(conv)
    if target is None:
        return ''
    provider, key, base_url = target
    if complete is None:
        from llm_core.providers.vendor_complete import complete
    prompt = f'Run state:\n{conv.redactor.text(facts(conv))}\n\nThe person wrote: {text}'
    try:
        res = complete(provider, conv.model, key, prompt, system=SYSTEM, max_tokens=300,
                       timeout=45.0, base_url=base_url)  # fmt: skip
    except Exception as exc:  # noqa: BLE001 -- a missed quick reply leaves the message queued
        log.info('setup quick reply skipped: %s', exc)
        return ''
    return str(getattr(res, 'text', '') or '').strip()


class QuickReply:
    """One reply at a time; a message typed while one is being written just waits."""

    def __init__(self, conv, emit):
        self._conv, self._emit = conv, emit
        self._busy = threading.Lock()

    def heard(self, text: str) -> bool:
        """Start a reply in the background when it is due. True when one started."""
        if not str(text or '').strip() or not due(self._conv):
            return False
        if not self._busy.acquire(blocking=False):
            return False
        threading.Thread(target=self._reply, args=(text,), daemon=True, name='setup-quick').start()
        return True

    def _reply(self, text: str) -> None:
        try:
            said = answer(self._conv, text)
            if said and not self._conv.cancel.is_set():
                self._emit({'event': 'said', 'text': said, 'quick': True})
                self._conv.inbox.tell(TOLD.format(reply=said))
        finally:
            self._busy.release()
