"""Shared fixtures for the `test_agent_sdk_warm_*` family (Preview v2 P0.1).

A LEAF: it imports nothing from its own family, so no sibling can form a cycle,
and it is deliberately not named `test_*` so discovery never collects it.

`_WarmBase` is a TestCase, but it carries NO tests of its own — only setUp,
tearDown and helpers — so binding its name in every sibling adds nothing to the
census. The siblings drive the REAL _AgentSDKRunner.run_completion with
VARIC_WARM_SDK=1 and this fake async client injected via set_warm_client_factory:
the registry, keying, TTL, recycle, poisoning and fallback logic under test is
the real module code, and only the CLI subprocess is faked. The cold path is
stubbed at the runner's _cold_completion seam so no live subscription is needed.
"""

import asyncio
import os
import time
import unittest

from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from llm_core import agent_sdk
from llm_core.harnesses.claude.agent_sdk import (
    TurnResult,
    _AgentSDKRunner,
    set_warm_client_factory,
)


def _result_message(session_id):
    return ResultMessage(
        subtype='success',
        duration_ms=1,
        duration_api_ms=1,
        is_error=False,
        num_turns=1,
        session_id=session_id,
        usage={'input_tokens': 3, 'output_tokens': 5},
    )


class _FakeWarmClient:
    """ClaudeSDKClient-shaped fake: records connect/query/session ids, replays a
    scripted response, and tracks the query→receive in-flight window so tests can
    assert the single-flight invariant.

    MODELS THE REAL CLI CONTRACT (verified against claude_agent_sdk 0.2.108): the
    subprocess assigns its OWN conversation id at connect and echoes THAT on every
    ResultMessage — it does NOT echo the per-query `session_id` we pass. An earlier
    version of this fake echoed our sent id, which encoded our ASSUMPTION rather
    than the SDK's behavior: the offline suite stayed green while every real warm
    call raised WarmStreamDesync and silently fell back cold (the G4 soak measured
    hits=0 / cold_fallbacks=101). `result_session_id` still forces a stale id to
    reproduce a genuine desync."""

    def __init__(
        self,
        reply='warm-reply',
        receive_error=None,
        connect_error=None,
        receive_delay=0.0,
        result_session_id=None,
        **kwargs,
    ):
        self.kwargs = kwargs  # the factory's system/model/oauth_token
        self.reply = reply
        self.receive_error = receive_error
        self.connect_error = connect_error
        self.receive_delay = receive_delay
        self.result_session_id = result_session_id  # forced stale id = desync repro
        # A fresh client CANNOT desync on turn 1 (nothing to compare against), so a
        # faithful desync repro flips the reported id on a later turn. n=1 ⇒ turn 2
        # onwards reports a different conversation id.
        self.desync_after_turn = kwargs.pop('desync_after_turn', None)
        self._turns = 0
        # The CLI's own conversation id: stable for this client's life, unrelated to
        # the per-query ids we send (that is the real contract this fake must model).
        self.cli_session_id = f'cli-conv-{id(self):x}'
        self.connected = False
        self.disconnected = False
        self.session_ids = []
        self.dict_messages = []
        self.in_flight = 0
        self.max_in_flight = 0

    async def connect(self):
        if self.connect_error is not None:
            raise self.connect_error
        self.connected = True

    async def query(self, prompt, session_id='default'):
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        self.session_ids.append(session_id)
        if not isinstance(prompt, str):
            async for msg in prompt:
                self.dict_messages.append(msg)

    async def receive_response(self):
        try:
            if self.receive_delay:
                await asyncio.sleep(self.receive_delay)
            if self.receive_error is not None:
                raise self.receive_error
            yield AssistantMessage(content=[TextBlock(text=self.reply)], model='m')
            self._turns += 1
            sid = self.result_session_id or self.cli_session_id
            if self.desync_after_turn is not None and self._turns > self.desync_after_turn:
                sid = f'{sid}-DESYNCED'
            yield _result_message(sid)
        finally:
            self.in_flight -= 1

    async def disconnect(self):
        self.disconnected = True


class _WarmBase(unittest.TestCase):
    ENV_KEYS = (
        'VARIC_WARM_SDK',
        'VARIC_WARM_SDK_TTL_S',
        'VARIC_WARM_SDK_MAX_CALLS',
        'VARIC_HEDGE',
        'VARIC_HEDGE_TRIGGER_S',
    )

    def setUp(self):
        self._saved_env = {k: os.environ.get(k) for k in self.ENV_KEYS}
        os.environ['VARIC_WARM_SDK'] = '1'
        os.environ.pop('VARIC_WARM_SDK_TTL_S', None)
        os.environ.pop('VARIC_WARM_SDK_MAX_CALLS', None)
        # Hedging is DEFAULT-ON for subscription auth (T-201) — these tests inherit
        # that default deliberately (the 15s trigger simply never fires on an
        # instant fake), but an ambient export must never perturb the suite.
        os.environ.pop('VARIC_HEDGE', None)
        os.environ.pop('VARIC_HEDGE_TRIGGER_S', None)
        self.created = []
        self.addCleanup(set_warm_client_factory, None)
        self._reset_registry()
        self.addCleanup(self._reset_registry)

    def tearDown(self):
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _reset_registry(self):
        with agent_sdk._WARM_LOCK:
            sessions = list(agent_sdk._WARM_SESSIONS.values())
            agent_sdk._WARM_SESSIONS.clear()
            for key in agent_sdk._WARM_STATS:
                agent_sdk._WARM_STATS[key] = 0
        for session in sessions:
            session.close()

    def _install_factory(self, **client_defaults):
        def factory(**kw):
            client = _FakeWarmClient(**client_defaults, **kw)
            self.created.append(client)
            return client

        set_warm_client_factory(factory)

    def _install_factory_seq(self, specs, **shared):
        """Scripted clients in CREATION order — with hedging that is [primary,
        hedge, …]. A spec list shorter than the number of builds repeats its last
        entry (the 50-call leak sweep builds a fresh hedge every round)."""
        specs = list(specs)

        def factory(**kw):
            spec = specs.pop(0) if len(specs) > 1 else (specs[0] if specs else {})
            client = _FakeWarmClient(**{**shared, **spec}, **kw)
            self.created.append(client)
            return client

        set_warm_client_factory(factory)

    def _await(self, predicate, timeout=5.0, message='condition never held'):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.01)
        self.fail(message)

    def _runner(self, cold_text='COLD'):
        runner = _AgentSDKRunner()
        cold_calls = []

        def _cold(prompt, system, model, oauth_token, attachments, on_progress):
            cold_calls.append(prompt)
            return TurnResult(cold_text, None, None)

        runner._cold_completion = _cold  # instance seam shadows the real cold path
        return runner, cold_calls
