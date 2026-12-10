"""The part of `e2e_desktop_backend.py` that is chat on a model that is not Claude, for a
project on this computer: a ChatGPT model on the project's own OpenAI key, and a model on a
server the project connected. Both go over HTTP from the backend itself -- no CLI -- and read
the folder through the same read-only tools the Claude turn uses.

The vendor is `llm_core/providers/tests/vendor_stub_harness.VendorStub` at loopback: the
real wire code, no real vendor, no real key.

Not run on its own: `e2e_desktop_backend.py` boots the server and calls `journey`.
"""

import os
import sys

import e2e_desktop_sse as sse
import e2e_kit as base

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'services'))
from credentials_core.checks.fake_servers_harness import FakeServer, OverHttp  # noqa: E402
from llm_core.providers.tests.vendor_stub_harness import ANSWER, VendorStub  # noqa: E402

GPT = 'gpt-5.6-luna'
KEY = 'sk-e2e-FAKE-openai'
SERVED = 'stub-model'
REFUSED = "can't run in chat yet"


def _turn(api, pid, model):
    stream = sse.Stream(
        api,
        f'/chat/stream/?project_id={pid}',
        {'message': 'What is in the README?', 'model': model, 'sources': []},
    )
    frames = stream.rest()
    return stream, frames, ''.join(f.get('delta', '') for f in frames)


def _project(api, repo, name, **more):
    s, made = api.call(
        'POST',
        '/projects/',
        {'name': name, 'execution_mode': 'local', 'repo_path': repo, 'model_access': 'api_key',
         'rulebook_enabled': False, **more},
    )  # fmt: skip
    base.check(f'a project on this computer for {name}', s == 200, f'{s} {made}')
    return made['id']


def journey(api, repo, openai_port, stub_dir):
    """`openai_port` is where this server was told OpenAI is (`VARIC_OPENAI_BASE_URL`).
    `stub_dir` is where the stub CLI notes each start: none may be started here."""

    def cli_notes():
        return len(sse.stub_notes(stub_dir))

    print('\n== Chat on ChatGPT and on a connected server (HTTP from the backend; stub vendor) ==')
    before = cli_notes()
    readme = open(os.path.join(repo, 'README.md')).readline().strip()

    # --- the picker's roster, as this server states it ---------------------------------
    gpt = _project(api, repo, 'e2e-gpt', harness_id='codex')
    s, listed = api.call('GET', f'/harnesses/?project_id={gpt}')
    base.check(
        'GET harnesses/ says chat runs every runtime here: claude, codex, endpoint, openrouter, pi',
        s == 200 and sorted(listed.get('chat_runtimes') or []) == ['claude', 'codex', 'endpoint', 'openrouter', 'pi'],
        f'{s} {listed.get("chat_runtimes") if s == 200 else listed}',
    )  # fmt: skip

    # --- ChatGPT on the project's own key ----------------------------------------------
    stream, _, _ = _turn(api, gpt, GPT)
    base.check(
        'with no OpenAI key the turn is refused for the missing key, not for being ChatGPT',
        stream.status == 400 and 'No OpenAI API key' in str(stream.detail)
        and REFUSED not in str(stream.detail),
        f'{stream.status} {stream.detail}',
    )  # fmt: skip
    api.call('PUT', f'/projects/{gpt}/credentials/', {'provider_keys': {'openai': KEY}})
    with VendorStub(port=openai_port) as stub:
        stream, frames, answer = _turn(api, gpt, GPT)
    done = frames[-1] if frames else {}
    base.check(
        'a ChatGPT turn answers: its chat named, status, delta, done',
        stream.status == 200
        and sse.names_its_chat(frames)
        and [next(iter(f)) for f in frames] == ['conversation_id', 'status', 'delta', 'done'],
        f'{stream.status} {stream.detail} {sse.shape(frames)}',
    )
    base.check('and its answer came from the folder', answer == ANSWER + readme, answer)
    base.check(
        "it went to OpenAI's chat-completions route with the project's key, both rounds",
        [(c['wire'], c['key'], c['model']) for c in stub.seen] == [('chat-completions', KEY, GPT)] * 2,
        f'{stub.seen}',
    )  # fmt: skip
    base.check(
        'the row carries the model, both rounds of tokens and a price',
        done.get('model_used') == GPT and done.get('tokens_input') == 22 and (done.get('cost_usd') or 0) > 0,
        f'{done}',
    )  # fmt: skip

    # --- a server the project connected, on each wire ------------------------------------
    for wire in ('messages', 'chat-completions'):
        own = _project(api, repo, f'e2e-server-{wire}')
        # Test server first, as a person does: a save stands on a finished run (R553). The
        # run answers from a healthy fake model server on the port the vendor stub takes next.
        port = base.free_port()
        body = {'base_url': f'http://127.0.0.1:{port}', 'token': 'tok-e2e'}
        fake = FakeServer(models=(SERVED,), messages=wire == 'messages', chat=wire != 'messages')
        with OverHttp(fake, port):
            run_id, page = base.tested_server(api, own, body)
        base.check(
            f'Test server on a healthy {wire} server: done, nothing blocks saving',
            page.get('state') == 'done' and page.get('blocking') == [],
            f'{page.get("state")} {page.get("verdict")} {page.get("blocking")} {page.get("error")}',
        )
        with VendorStub(wires=(wire,), models=(SERVED,), port=port) as stub:
            s, saved = api.call(
                'PUT', f'/projects/{own}/endpoint/', {**body, 'check_run_id': run_id}
            )
            base.check(
                f'a server speaking {wire} connects and lists its model',
                s == 200 and saved.get('models') == [SERVED],
                f'{s} {saved}',
            )
            probes = len(stub.seen)
            s, listed = api.call('GET', f'/harnesses/?project_id={own}')
            row = next(
                (m for m in listed.get('models') or [] if m.get('runtime') == 'endpoint'), {}
            )
            stream, frames, answer = _turn(api, own, row.get('id') or f'endpoint/{SERVED}')
            turns = stub.seen[probes:]
        base.check(
            f'its model answers in chat on {wire}, from the folder',
            stream.status == 200 and bool(frames) and 'done' in frames[-1]
            and answer.startswith(ANSWER + readme),
            f'{stream.status} {stream.detail} {sse.shape(frames)} {answer[:120]!r}',
        )  # fmt: skip
        base.check(
            'with the token the project stored, under the name the server knows the model by',
            bool(turns) and {(c['wire'], c['key'], c['model']) for c in turns} == {(wire, 'tok-e2e', SERVED)},
            f'{turns}',
        )  # fmt: skip
    base.check('none of it started a CLI', cli_notes() == before, f'{before} -> {cli_notes()}')
