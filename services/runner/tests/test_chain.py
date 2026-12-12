"""`chain.run_chain` — the per-ticket pipeline, driven directly.

THIS FILE COULD NOT HAVE EXISTED BEFORE. `run_chain` was 658 lines nested inside
`_implement_batch`, and a closure cannot be called without first running the code that
builds its frame — which here meant a live control plane, a claim, a git worktree and a
model. Coverage over those lines was 0 of 220 statements. Every guard that wanted to say
something about this pipeline had to read its SOURCE TEXT instead, and a source match
cannot tell a renamed variable from a changed behaviour, nor make any noise at all once
the code moves.

The lift turned the frame into two arguments (`chaincontext.BatchConfig` and
`SharedState`), so the pipeline can now simply be CALLED with fakes. What is pinned here
is behaviour: which model reaches which stage, that the build gate actually runs for an
ordinary ticket and runs again after a fix attempt, and — the reason the two objects were
split apart in the first place — that concurrent chains share one `SharedState` and its
locks rather than a copy each.

Reached as `main.<name>` rather than by importing the siblings directly: `chain.py` binds
`main = sys.modules['runner.main']` at import time, so it cannot be imported before main.
"""

import dataclasses
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner import main  # noqa: E402

TICKET = {
    'id': 'T-1',
    'title': 'Add a thing',
    'what_to_do': 'Add the thing',
    'type': 'feature',
    'agent': 'codezilla',
    'project_id': 7,
}

MODEL_CONFIG = {
    'worker': 'claude-sonnet-4',
    'review_model': 'claude-haiku-4',
    'review': 'bughunter',
    'premap': None,
    'arch_review': None,
    'agent_models': {},
}


def _batch(tmpdir, **over):
    """A BatchConfig for a one-ticket batch working directly in `tmpdir`."""
    kw = dict(
        branch='feat/thing-j42',
        job_num='j42',
        first_job_id=42,
        worktree_path=tmpdir,
        single=True,
        base_url='http://x',
        token='tok',
        headers={},
        tickets={'T-1': dict(TICKET)},
        job_for_ticket={'T-1': 42},
        knowledge_block='',
        plan_block='',
        rulebook_export='',
        responsive_profile=None,
        claim_domain_tag='',
        stream_name='',
        model_config=MODEL_CONFIG,
        worker_model='claude-sonnet-4',
        review_model='claude-haiku-4',
        worker_effort=None,
        review_effort=None,
        extra_env={},
        claude_creds=None,
        reasoningbank_mode='off',
        rb_recall=False,
        rb_inject=False,
        rb_capture=False,
        rb_distill=False,
        distill_model='',
        packs_on=False,
    )
    kw.update(over)
    return main.BatchConfig(**kw)


def _ok_result(files=('src/a.ts',)):
    return main.WorkerResult(
        ticket=dict(TICKET),
        status='IMPLEMENTED',
        files=list(files),
        notes='did the thing',
        metrics={'cost_usd': 0.01, 'turns': 3},
    )


class _Drive:
    """Patch every outside edge of the pipeline; record what each stage was handed."""

    def __init__(self, verify=(), gate=(), **over):
        self.seen = {'fix': [], 'gate': [], 'bughunter': [], 'worker': [], 'patch': []}
        self._verify = list(verify)
        self._gate = list(gate)
        self._over = over

    def __enter__(self):
        s = self.seen

        def worker(ticket, ctx, cwd, base_url, token, env, model, **kw):
            s['worker'].append(model)
            return _ok_result()

        def bughunter(ticket, cwd, head, model, *a, **kw):
            s['bughunter'].append(model)
            return []

        def fix(ticket, fails, cwd, base_url, token, model, env, **kw):
            s['fix'].append(model)

        def gate(cwd, head):
            s['gate'].append(head)
            return (list(self._gate), 'ran (clean)')

        def patch_status(tid, status, *a, **kw):
            s['patch'].append((tid, status))

        patches = {
            'FAST_PATH': '0',
            'BUILD_GATE_ALL': '1',
            '_BUGHUNTER_PERSONA': 'persona',
            '_ARCHITECT_PERSONA': '',
            '_run_worker': worker,
            '_bughunter_review': bughunter,
            '_fix_attempt': fix,
            '_build_gate_baselined': gate,
            '_patch_ticket_status': patch_status,
            '_verify_ticket': lambda *a, **kw: list(self._verify),
            '_idiom_conformance_fails': lambda *a, **kw: [],
            '_write_metric': lambda rec: None,
        }
        patches.update(self._over)
        self._ctx = [mock.patch.object(main, k, v) for k, v in patches.items()]
        for c in self._ctx:
            c.start()
        return self

    def __exit__(self, *exc):
        for c in self._ctx:
            c.stop()
        return False


class RunChainIsCallableTest(unittest.TestCase):
    """The headline: the pipeline runs end to end, in a unit test, in milliseconds."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_a_clean_ticket_reaches_done(self):
        shared = main.SharedState()
        with _Drive() as d:
            main.run_chain(['T-1'], _batch(self.tmp.name), shared)
        self.assertEqual(shared.done_ids, ['T-1'])
        self.assertEqual(shared.blocked_ids, [])
        self.assertEqual(shared.ticket_files['T-1'], ['src/a.ts'])
        self.assertIn(('T-1', 'done'), d.seen['patch'])

    def test_a_blocked_worker_blocks_the_ticket_with_its_reason(self):
        blocked = main.WorkerResult(
            ticket=dict(TICKET),
            status='BLOCKED',
            files=[],
            notes='no changes produced',
            metrics={},
            error_kind='agent',
            error_message='nothing to do',
        )
        shared = main.SharedState()
        with _Drive(
            _run_worker=lambda *a, **kw: blocked,
            _retry_blocked_ticket=lambda result, *a, **kw: result,
        ):
            main.run_chain(['T-1'], _batch(self.tmp.name), shared)
        self.assertEqual(shared.blocked_ids, ['T-1'])
        self.assertEqual(shared.done_ids, [])
        self.assertEqual(shared.batch_errors['T-1'], ('agent', 'nothing to do'))


class TheBuildGateActuallyRunsTest(unittest.TestCase):
    """Converted from source-reading guards in `test_build_gate_baseline.py`.

    Those walked `_implement_batch`'s AST counting calls to `_build_gate_baselined`,
    because "`_implement_batch` is ~700 lines of closure and cannot be invoked in a unit
    test". It can now, so the wiring is checked by RUNNING it: an AST walk cannot tell a
    reachable call from one behind a condition that is false in production, and the
    original guards say so themselves.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_an_ordinary_ticket_is_actually_built(self):
        with _Drive() as d:
            main.run_chain(['T-1'], _batch(self.tmp.name), main.SharedState())
        self.assertEqual(len(d.seen['gate']), 1, 'an ordinary ticket was never built')

    def test_the_gate_runs_again_after_a_fix_attempt(self):
        """A gate that runs once and not after the fix lets a fix ship unverified."""
        with _Drive(verify=['lint: boom']) as d:
            main.run_chain(['T-1'], _batch(self.tmp.name), main.SharedState())
        self.assertGreaterEqual(
            len(d.seen['gate']), 2, 'the gate does not re-run after a fix attempt'
        )
        self.assertEqual(len(d.seen['fix']), 2, 'the fix ladder is bounded at 2 attempts')

    def test_the_killswitch_still_switches_it_off(self):
        """`BUILD_GATE_ALL=0` is the emergency stop. It has to actually stop."""
        with _Drive(BUILD_GATE_ALL='0') as d:
            main.run_chain(['T-1'], _batch(self.tmp.name), main.SharedState())
        self.assertEqual(d.seen['gate'], [], 'BUILD_GATE_ALL=0 did not switch the gate off')


class ABuildKilledForMemoryKeepsTheWorkTest(unittest.TestCase):
    """2026-12-11: the agent committed, then node was OOM-killed in the build check. A fail
    there runs two fix attempts and then removes the worktree and `branch -D`s the work."""

    def test_the_ticket_lands_with_the_skip_note_and_its_branch_is_kept(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with open(os.path.join(tmp.name, 'package.json'), 'w') as fh:
            fh.write('{"scripts": {"build": "vite build"}}')
        os.makedirs(os.path.join(tmp.name, 'node_modules'))
        git, notes, builds = [], {}, []
        real_run = main.subprocess.run

        def run(argv, *a, **kw):
            if argv[:3] == ['npm', 'run', 'build']:
                builds.append(kw.get('cwd'))
                # Measured on a box: npm exits 137 and prints this when node is OOM-killed.
                return mock.Mock(returncode=137, stdout='', stderr='Killed\n')
            return real_run(argv, *a, **kw)

        def patch_status(tid, status, *a, note='', **kw):
            notes[(tid, status)] = note

        with (
            mock.patch.object(main.subprocess, 'run', run),
            mock.patch.object(main.shutil, 'which', return_value='/usr/bin/npm'),
            _Drive(
                _build_gate_baselined=main._build_gate_baselined,
                _git=lambda argv, **kw: git.append(argv) or mock.Mock(returncode=0, stdout=''),
                _patch_ticket_status=patch_status,
            ) as d,
        ):
            shared = main.SharedState()
            main.run_chain(['T-1'], _batch(tmp.name), shared)
        self.assertEqual(shared.done_ids, ['T-1'])
        self.assertEqual(d.seen['fix'], [], 'a memory kill was fed to the fix ladder')
        self.assertEqual(builds, [tmp.name], 'a skip must not build the base as well')
        self.assertIn('build gate: skipped(build ran out of memory)', notes[('T-1', 'done')])
        self.assertFalse([a for a in git if '-D' in a], 'the ticket branch was deleted')

    def test_a_python_repos_test_run_killed_the_same_way_keeps_the_work_too(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # Really killed: the test run SIGKILLs itself, as the kernel's OOM killer would.
        with open(os.path.join(tmp.name, 'test_app.py'), 'w') as fh:
            fh.write('import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n')
        git, notes = [], {}

        def patch_status(tid, status, *a, note='', **kw):
            notes[(tid, status)] = note

        with (
            mock.patch.dict(os.environ, {'HOME': tmp.name}),
            _Drive(
                _build_gate_baselined=main._build_gate_baselined,
                _git=lambda argv, **kw: git.append(argv) or mock.Mock(returncode=0, stdout=''),
                _patch_ticket_status=patch_status,
            ) as d,
        ):
            shared = main.SharedState()
            main.run_chain(['T-1'], _batch(tmp.name), shared)
        self.assertEqual(shared.done_ids, ['T-1'])
        self.assertEqual(d.seen['fix'], [], 'a memory kill was fed to the fix ladder')
        self.assertIn('build gate: skipped(tests ran out of memory)', notes[('T-1', 'done')])
        self.assertFalse([a for a in git if '-D' in a], 'the ticket branch was deleted')


class AnAgentKilledForMemoryEndsItsTicketTest(unittest.TestCase):
    def test_blocked_once_with_the_reason_and_its_commits_kept(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        git, notes, ran = [], {}, []
        why = 'The worker ran out of memory while running this ticket (limit 10G), so the ...'

        def worker(*a, **kw):
            ran.append(1)
            raise main._stop_mod.RunInterrupted(main._stop_mod.supervise.OOM, why)

        def patch_status(tid, status, *a, note='', **kw):
            notes[(tid, status)] = note

        with _Drive(
            _run_worker=worker,
            _git=lambda argv, **kw: git.append(argv) or mock.Mock(returncode=0, stdout=''),
            _patch_ticket_status=patch_status,
        ):
            shared = main.SharedState()
            main.run_chain(['T-1'], _batch(tmp.name), shared)
        self.assertEqual(ran, [1], 'an out-of-memory agent run was tried again')
        self.assertEqual(shared.blocked_ids, ['T-1'])
        self.assertEqual(shared.batch_errors['T-1'], ('oom', why))
        self.assertTrue(notes[('T-1', 'blocked')].startswith('⚠ ' + why))
        self.assertFalse([a for a in git if '-D' in a], 'the ticket branch was deleted')
        ended = main.BatchResult(done=[], blocked=['T-1'], errors={'T-1': ('oom', why)})
        self.assertTrue(main._stop_mod.only_interrupted(ended), 'commits kept, job not done')


class WhichModelReachesWhichStageTest(unittest.TestCase):
    """Converted from `test_harness_config.NoModelEscalationTest`'s source pins.

    Those matched the strings `fix_model = worker_model` and `get('bughunter') or
    review_model` in main.py's text. Both expressions moved in the lift, and a
    single-file text pin goes SILENT when that happens — it cannot tell "the rule was
    deleted" from "the file was split". The rule is about which model reaches which
    stage, so that is what is asserted.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_fixing_is_implementation_work_and_uses_the_worker_model(self):
        with _Drive(verify=['lint: boom']) as d:
            main.run_chain(['T-1'], _batch(self.tmp.name), main.SharedState())
        self.assertTrue(d.seen['fix'], 'the fix ladder never ran')
        self.assertEqual(
            set(d.seen['fix']),
            {'claude-sonnet-4'},
            'a fix attempt escalated to the review model — fixing edits files, so it is '
            'implementation work and runs on the worker model',
        )

    def test_review_personas_default_to_the_review_model(self):
        with _Drive() as d:
            main.run_chain(['T-1'], _batch(self.tmp.name), main.SharedState())
        self.assertEqual(d.seen['bughunter'], ['claude-haiku-4'])

    def test_an_explicit_agent_model_overrides_the_default(self):
        cfg = dict(MODEL_CONFIG, agent_models={'bughunter': 'claude-opus-4'})
        with _Drive() as d:
            main.run_chain(
                ['T-1'],
                _batch(self.tmp.name, model_config=cfg),
                main.SharedState(),
            )
        self.assertEqual(d.seen['bughunter'], ['claude-opus-4'])


class SharedStateIsSharedTest(unittest.TestCase):
    """The concurrency property the two-object split exists to make visible.

    A `SharedState` that got COPIED per thread would leave every assertion in this file
    passing while each chain appended its results to a list nobody reads. That is the
    exact defect a refactor of threaded code is most likely to introduce and least likely
    to be caught doing, so it is pinned directly.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_two_chains_accumulate_into_one_state(self):
        shared = main.SharedState()
        batch = _batch(
            self.tmp.name,
            tickets={'T-1': dict(TICKET, id='T-1'), 'T-2': dict(TICKET, id='T-2')},
        )
        with _Drive():
            threads = [
                threading.Thread(target=main.run_chain, args=([tid], batch, shared))
                for tid in ('T-1', 'T-2')
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(sorted(shared.done_ids), ['T-1', 'T-2'])

    def test_the_locks_are_real_and_live_beside_what_they_guard(self):
        shared = main.SharedState()
        for name in ('result_lock', 'merge_lock', 'packs_memo_lock'):
            lock = getattr(shared, name)
            self.assertTrue(hasattr(lock, 'acquire'), f'{name} is not a lock')
        self.assertIsNot(shared.result_lock, shared.merge_lock, 'one lock wearing two names')
        self.assertIsNot(shared.result_lock, shared.packs_memo_lock)

    def test_each_state_is_its_own(self):
        """Fresh mutables per instance — a shared class-level default would leak one
        batch's results into the next."""
        a, b = main.SharedState(), main.SharedState()
        a.done_ids.append('T-1')
        self.assertEqual(b.done_ids, [])


class BatchConfigIsReadOnlyTest(unittest.TestCase):
    """Frozen is the enforcement of what the closure only promised: symtable says not one
    of the 35 captured names was ever rebound inside `run_chain`."""

    def test_a_chain_thread_cannot_write_to_the_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            batch = _batch(tmp)
            with self.assertRaises(dataclasses.FrozenInstanceError):
                batch.worker_model = 'claude-opus-4'

    def test_model_config_is_the_SAME_object_not_a_copy(self):
        """The batch carries the config BY IDENTITY, not a defensive copy.

        The preview fast lane keyed off exactly this (`cfg is not batch.model_config`
        meant "this ticket's review altitude was lowered"), and a copy here would have
        made every ordinary ticket look fast-laned. The lane is gone; the identity is
        still what lets a caller reason about whether the config was replaced.
        """
        with tempfile.TemporaryDirectory() as tmp:
            batch = _batch(tmp)
            self.assertIs(batch.model_config, MODEL_CONFIG)

    def test_it_must_be_built_by_keyword(self):
        """30 positional fields is a mis-ordering waiting to happen; kw_only forbids it."""
        with self.assertRaises(TypeError):
            main.BatchConfig('feat/x', 'j1', 1)


if __name__ == '__main__':
    unittest.main()


class TheCrewReviewsOnItsReviewModelTest(unittest.TestCase):
    """ "Claude writes, Gemini reviews": the per-ticket review is the bughunter pass, and it
    runs on the harness's review model unless the harness pins the bughunter elsewhere. The
    built-in two-vendor crews used to pin it to Claude, so a ticket reached Done with no
    call to the vendor named as reviewer (2026-10-07)."""

    CREW = {
        'name': 'Claude + Gemini',
        'worker_model': 'claude-sonnet-4-6',
        'review_model': 'gemini-3.1-pro-preview',
        'premap_enabled': False,
        'arch_review_enabled': False,
        # What the claim sends for the built-in since devtools migration 0143.
        'agent_models': {'sherlock': 'claude-sonnet-4-6', 'architect': 'claude-opus-4-8'},
    }

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _reviewed_on(self, harness):
        cfg = main._harness_to_config(harness)
        batch = _batch(
            self.tmp.name,
            model_config=cfg,
            worker_model=cfg['worker'],
            review_model=cfg['review_model'],
        )
        with _Drive() as d:
            main.run_chain(['T-1'], batch, main.SharedState())
        return d.seen['worker'], d.seen['bughunter']

    def test_the_writer_writes_and_the_review_model_reviews(self):
        self.assertEqual(
            self._reviewed_on(self.CREW), (['claude-sonnet-4-6'], ['gemini-3.1-pro-preview'])
        )

    def test_the_old_row_is_why_no_gemini_call_was_made(self):
        pinned = {**self.CREW, 'agent_models': {'bughunter': 'claude-sonnet-4-6'}}
        self.assertEqual(self._reviewed_on(pinned)[1], ['claude-sonnet-4-6'])
