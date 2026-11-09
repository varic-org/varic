"""The part of `e2e_desktop_backend.py` that is workflows and stored secrets, for a project
on this computer:

    a workflow with a classify step, a review step and a free-form step runs on the Claude
    subscription -- three tool-free turns of the stub CLI, two at a time, the third waiting
    for a slot -- while another request writes, and no transaction is held meanwhile;
    a step with tools is refused by name;
    app-env, a provider key, the GitHub token and a model server saved through the same
    routes Settings uses reach what uses them: the runner's claim and credential fetch, and
    (the model server) the backend's own calls. Names only: no value is printed.

Not run on its own: `e2e_desktop_backend.py` boots the server and calls these.
"""

import json
import os
import sys
import threading
import time

import e2e_desktop_sse as sse
import e2e_kit as base

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'services'))
from credentials_core.checks.fake_servers_harness import FakeServer, OverHttp  # noqa: E402

MODEL = 'claude-sonnet-4-6'
WF = '/api/agent/workflow'
DIFF = '--- a/v.py\n+++ b/v.py\n@@ -1,2 +1,3 @@\n a\n b\n+c\n'
SLOW = 'STUB-SLOW-STEP decide'
FAKE = {
    'github': 'ghp_e2eFAKEnotARealToken0000000000000000',
    'openai': 'sk-e2e-FAKE-openai-not-a-real-key',
    'server': 'srv-e2e-FAKE-own-server-key',
}


def _node(node_id, kind, **cfg):
    return {'id': node_id, 'type': kind, 'config': {'cfg': cfg}}


def journey(api, pid, token, stub_dir, log_path):
    """`pid` runs here on the stored subscription `token`, with no API key."""
    print('\n== A workflow on the Claude subscription (classify + review + a step; stub CLI) ==')
    s, lens = api.call(
        'POST',
        '/skills/',
        {
            'project_id': pid,
            'name': 'e2e lens',
            'body': f'{SLOW}: review it',
            'returns': ['findings[]', 'file', 'line:number', 'severity:critical|warning|info'],
        },
        root=WF,
    )
    base.check('POST workflow/skills/ -> a skill that returns findings', s == 200, f'{s} {lens}')
    if s != 200:
        return
    nodes = [
        _node('start', 'trigger'),
        _node('route', 'llm', options=json.dumps(['clarify', 'question']), instructions=SLOW),
        _node('review', 'agent', model=MODEL, skills=json.dumps([lens['id']])),
        _node('note', 'agent', model=MODEL, instructions=SLOW, input='{{ start.repo }}'),
    ]
    edges = [{'source': 'start', 'target': n} for n in ('route', 'review', 'note')]
    s, made = api.call(
        'POST',
        '/definitions/',
        {'project_id': pid, 'name': 'e2e route+review', 'nodes': nodes, 'edges': edges},
        root=WF,
    )
    base.check('POST workflow/definitions/ -> saved', s == 200, f'{s} {made}')
    if s != 200:
        return
    with open(log_path) as fh:
        log_before = len(fh.read())
    before = len(sse.stub_notes(stub_dir))
    result, wrote = {}, {}

    def run():
        result['answer'] = api.call(
            'POST',
            f'/definitions/{made["id"]}/run/',
            {'trigger_payload': {'diff': DIFF, 'repo': 'o/r', 'number': 7}},
            root=WF,
        )

    began = time.monotonic()
    runner = threading.Thread(target=run)
    runner.start()
    # While the CLIs run (2.5s each, two at a time): another request writes, at once.
    sse.wait_for(lambda: len(sse.stub_notes(stub_dir)) > before, 15, 0.05)
    t0 = time.monotonic()
    wrote['status'] = api.call('PATCH', f'/projects/{pid}/', {'name': 'e2e-desktop'})[0]
    wrote['took'] = time.monotonic() - t0
    runner.join(60)
    took = time.monotonic() - began
    s, run_row = result.get('answer') or (0, None)
    rows = {n['node_id']: n for n in (run_row or {}).get('node_runs') or []} if s == 200 else {}
    base.check(
        'the run is done: every step succeeded',
        s == 200 and run_row.get('status') == 'done' and len(rows) == 4,
        f'{s} {str(run_row)[:400]}',
    )
    if not rows:
        return
    base.check(
        'classify ran on the CLI and routed on its label',
        (rows['route']['outputs'] or {}).get('outcome') == 'question',
        f'{rows["route"]["outputs"]} {rows["route"]["error"]}',
    )
    review = rows['review']['outputs'] or {}
    base.check(
        'the review ran on the CLI: its findings were read past a sentence and a fence',
        review.get('summary') == 'STUB REVIEW: one issue'
        and [(f.get('path'), f.get('line')) for f in review.get('findings') or []] == [('v.py', 3)],
        f'{str(review)[:300]} {rows["review"]["error"]}',
    )
    spent = [rows[n]['metrics'] or {} for n in ('route', 'review', 'note')]
    base.check(
        'each step has its tokens and no price, and so has the run',
        all((m.get('input_tokens'), m.get('output_tokens'), m.get('cost_usd')) == (11, 7, None) for m in spent)
        and run_row.get('cost_usd') is None,
        f'{spent} run={run_row.get("cost_usd")}',
    )  # fmt: skip
    turns = sse.stub_notes(stub_dir)[before:]
    envs = [n.get('env') or {} for n in turns]
    base.check(
        'three CLI turns, each with the stored token, no API key and no tools at all',
        len(turns) == 3
        and all(e.get('CLAUDE_CODE_OAUTH_TOKEN') == token and not e.get('ANTHROPIC_API_KEY') for e in envs)
        and all((n.get('offered') or {}) == {'orch_chat_tools': []} for n in turns)
        and all(sse.flag(n.get('argv') or [], '--tools') == '' for n in turns),
        f'{[(n.get("offered"), sorted(k for k, v in (n.get("env") or {}).items() if v)) for n in turns]}',
    )  # fmt: skip
    plain = ' '.join(' '.join(n.get('argv') or []) + n.get('prompt', '') for n in turns)
    base.check(
        'no cache marker or message block reached the CLI as text',
        'cache_control' not in plain and "'type': 'text'" not in plain,
    )
    base.check(
        'three slow steps on two slots: the third waited for one, and ran',
        4.5 <= took < 20,
        f'took {took:.1f}s',
    )
    with open(log_path) as fh:
        log = fh.read()[log_before:]
    held = log.count('varic.txwatch')
    base.check(
        'meanwhile another request wrote at once, and no transaction was held',
        wrote['status'] == 200 and wrote['took'] < 2 and held == 0 and '503 busy' not in log,
        f'PATCH {wrote["status"]} in {wrote["took"]:.2f}s txwatch={held}',
    )
    print(
        f'        (run took {took:.1f}s; the write took {wrote["took"]:.2f}s; '
        f'txwatch warnings during the run: {held})'
    )

    # --- a step with repository read tools runs, with the CLI given only those -----------
    s, tooled = api.call(
        'POST',
        '/definitions/',
        {
            'project_id': pid,
            'name': 'e2e tooled',
            'nodes': [
                _node('start', 'trigger'),
                _node('look', 'agent', model=MODEL, tools=json.dumps(['read_file'])),
            ],
            'edges': [{'source': 'start', 'target': 'look'}],
        },
        root=WF,
    )
    before = len(sse.stub_notes(stub_dir))
    s, ran = api.call('POST', f'/definitions/{(tooled or {}).get("id")}/run/', {}, root=WF)
    look = next((n for n in (ran or {}).get('node_runs') or [] if n['node_id'] == 'look'), {}) if s == 200 else {}  # fmt: skip
    started = sse.stub_notes(stub_dir)[before:]
    base.check(
        'a step with repository read tools runs on the subscription, on one CLI',
        s == 200 and ran.get('status') == 'done' and look.get('status') == 'done'
        and len(started) == 1,
        f'{s} {str(ran)[:300]}',
    )  # fmt: skip
    base.check(
        "that CLI was offered the step's read tool by proxy and no tool of its own",
        len(started) == 1
        and (started[0].get('offered') or {}).get('orch_sources') == ['read_file']
        and sse.flag(started[0].get('argv') or [], '--tools') == '',
        f'{[n.get("offered") for n in started]}',
    )


def stored_reaches_the_job(api, runner_api, pid, port):
    """`pid` runs here on an API key. Everything is saved the way Settings saves it."""
    print('\n== What Settings stores reaches the job (HTTP only; names, never values) ==')
    s, env = api.call(
        'PUT', f'/projects/{pid}/app-env/', {'env': {'E2E_APP_FLAG': 'on', 'E2E_DB_URL': 'x://y'}}
    )
    base.check(
        'PUT app-env/ -> stored, names only',
        s == 200 and sorted(env['keys']) == ['E2E_APP_FLAG', 'E2E_DB_URL'] and 'x://y' not in json.dumps(env),
        f'{s} {env}',
    )  # fmt: skip
    # GitHub is the workspace's (R617): saved where Integrations saves it, never on the project.
    s, gh = api.call(
        'POST',
        '/connections/',
        {
            'project_id': pid,
            'integration': 'github',
            'name': 'GitHub',
            'secrets': {'token': FAKE['github']},
        },
        root=WF,
    )
    base.check(
        "POST connections/ {github} -> the workspace's GitHub, never echoed",
        s in (200, 201) and FAKE['github'] not in json.dumps(gh),
        f'{s} {str(gh)[:200]}',
    )  # fmt: skip
    s, cred = api.call(
        'PUT', f'/projects/{pid}/credentials/', {'provider_keys': {'openai': FAKE['openai']}}
    )
    base.check(
        'PUT credentials/ {provider_keys} -> stored, never echoed',
        s == 200 and isinstance(cred, dict) and not any(v in json.dumps(cred) for v in FAKE.values()),
        f'{s} {str(cred)[:200]}',
    )  # fmt: skip
    s, refused = api.call('PUT', f'/projects/{pid}/credentials/', {'github_token': FAKE['github']})
    base.check(
        'and a project refuses a GitHub token of its own (422)',
        s == 422,
        f'{s} {str(refused)[:200]}',
    )
    body = {'base_url': f'http://127.0.0.1:{port}', 'token': FAKE['server']}
    # Test server, then save on the run (R553), against a healthy fake model server.
    with OverHttp(FakeServer(models=('stub-model',)), port):
        run_id, page = base.tested_server(api, pid, body)
        base.check(
            'Test server on a healthy server on this computer: done, nothing blocks saving',
            page.get('state') == 'done' and page.get('blocking') == [],
            f'{page.get("state")} {page.get("verdict")} {page.get("blocking")}',
        )
        s, ep = api.call('PUT', f'/projects/{pid}/endpoint/', {**body, 'check_run_id': run_id})
    base.check(
        'PUT endpoint/ -> a model server on this computer (loopback) is accepted',
        s == 200 and ep.get('connected') and ep.get('models') == ['stub-model']
        and FAKE['server'] not in json.dumps(ep),
        f'{s} {str(ep)[:300]}',
    )  # fmt: skip
    s, models = api.call('GET', f'/harnesses/?project_id={pid}')
    ids = [m.get('id') for m in (models or {}).get('models') or []] if s == 200 else []
    base.check(
        "and its model is in this project's picker (the backend dials it; no job is handed it)",
        'endpoint/stub-model' in ids,
        f'{s} {[i for i in ids if "endpoint" in str(i)]}',
    )
    s, tok = api.call('GET', f'/runner-token/?project_id={pid}')
    bearer = tok['token'] if s == 200 else ''
    s, handed = runner_api.call('GET', '/runner/credentials/', bearer=bearer)
    base.check(
        "the runner's credential fetch carries the GitHub token and the provider key",
        s == 200 and handed['github_token'] == FAKE['github']
        and handed['provider_keys'].get('openai') == FAKE['openai']
        and (handed['auth_mode'], handed['oauth_token']) == ('api_key', None),
        f'{s} {sorted(handed) if s == 200 else handed}',
    )  # fmt: skip
    leaked = FAKE['server'] in json.dumps(handed) or str(port) in json.dumps(handed)
    base.check("and neither the model server's address nor its key", s == 200 and not leaked)
    if s == 200:
        names = {k: sorted(v) if isinstance(v, dict) else bool(v) for k, v in handed.items()}
        print(f'        (credentials, names only: {names})')
    ticket = {
        'type': 'feature',
        'prerequisites': [],
        'what_to_do': 'nothing: this job is claimed by hand',
        'acceptance_criteria': ['-'],
        'notes': '',
    }
    s, made = api.call('POST', f'/tickets/?project_id={pid}', ticket)
    s2, _ = api.call('POST', f'/tickets/{(made or {}).get("id")}/run/?project_id={pid}')
    s3, claim = runner_api.call('GET', '/runner/next-job/', bearer=bearer)
    base.check(
        "the runner's claim of a job carries the app-env",
        (s, s2, s3) == (200, 200, 200)
        and sorted(claim.get('app_env') or {}) == ['E2E_APP_FLAG', 'E2E_DB_URL']
        and claim.get('execution_mode') == 'local',
        f'{s} {s2} {s3} {str(claim)[:300]}',
    )  # fmt: skip
    if s3 == 200:
        print(f'        (claim app_env names: {sorted(claim.get("app_env") or {})})')
