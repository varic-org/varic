"""Journeys R4, R5, R6 on the desktop app's backend: start a workstream from a chat, run a
ticket on the workstream's own branch, ship it to the default branch.

Each journey boots the backend's desktop profile as the app starts it (SQLite, no Postgres,
Redis or celery), creates a LOCAL project from a folder that is a real git repository, and
-- for the two that run work -- starts the REAL runner with the environment the shell gives
it and the stub `claude`. Nothing is asserted from a status code alone: the outcomes are the
branches and commits in the folder.

    python -m unittest infra.scripts.journeys.test_e2e_desktop_stream -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _desktop_stack as stack  # noqa: E402
from _journey_case import BUDGET_S, TICKET, DesktopJourney  # noqa: E402


class _StreamJourney(DesktopJourney):
    def stream_with_a_done_ticket(self, name):
        """A workstream, a chat in it, one ticket created FROM that chat and run to done.
        Returns (stream, ticket). The runner is left running: Ship needs it."""
        stream = self.new_stream(name)
        conv_id = self.stream_chat(stream['id'])
        # THE F16 LINE: the batch names only the conversation. The route must find the
        # conversation's workstream and stamp the ticket -- no stream_id is sent.
        made = self.ok('POST', '/tickets/batch/', {'conversation_id': conv_id, 'tickets': [TICKET]})
        self.assertTrue(made, 'the batch created no ticket')
        ticket = made[0]
        terminal = self.run_to_terminal(ticket['id'])
        row = self.ticket_status(ticket['id'])
        if terminal != 'done':
            self.stop_runner()
        self.assertEqual(
            terminal,
            'done',
            f'the workstream ticket did not reach done within {BUDGET_S}s: '
            f'{row.get("status")!r} note={row.get("last_run_note")!r}{self.evidence()}',
        )
        return stream, row


class TestE2EDesktopStreamPromote(_StreamJourney):
    def test_promote_stream_chat_creates_stream_and_seed(self):
        """Journey 4 -- 'Start a workstream from this'. Promoting a workstream's chat creates
        a workstream AND a seeded conversation stamped to it (something to render -- never an
        endless spinner), and leaves the source conversation where it was. No runner, no
        model."""
        source = self.new_stream('source-thread')
        conv_id = self.stream_chat(source['id'], title='the thread to fork')

        out = self.ok('POST', f'/conversations/{conv_id}/promote/', {'name': 'settings-redesign'})
        stream, seed_id = out['stream'], out.get('seed_conversation_id')
        self.assertTrue(seed_id, 'no seed_conversation_id: the new workstream opens on nothing')
        self.assertNotEqual(stream['id'], source['id'])
        self.assertEqual(stream['status'], 'active')
        # R4: "records the base branch MINTED for it from the workstream's name". The
        # RENDERED name is pinned, not read back off the row -- that is what keeps the
        # clause falsifiable. 'settings-redesign' under the built-in default template.
        self.assertEqual(stream['base_branch'], f'runner/feat/settings-redesign-s{stream["id"]}')

        # The seed is IN the new workstream and carries the thread; the source is still in
        # the workstream it started in.
        new_chats = {c['id'] for c in self.ok('GET', f'/conversations/?stream_id={stream["id"]}')}
        old_chats = {c['id'] for c in self.ok('GET', f'/conversations/?stream_id={source["id"]}')}
        self.assertEqual(new_chats, {seed_id}, "the seed is not the new workstream's one chat")
        self.assertEqual(old_chats, {conv_id}, 'promote moved or copied into the source workstream')
        seeded = self.ok('GET', f'/conversations/{seed_id}/messages/')['messages']
        self.assertEqual(
            [(m['role'], m['content']) for m in seeded],
            [('user', 'let us add subtract'), ('assistant', 'Here is how.')],
            'the seed does not carry the conversation it was started from',
        )
        # And it is listed, so the page has a card for it.
        listed = {s['id']: s for s in self.ok('GET', '/streams/')}
        self.assertIn(stream['id'], listed)
        self.assertEqual(self.git('rev-parse', 'main'), self.main0, 'promote touched the folder')
        self.assertEqual(self.branches('runner/*'), [], 'promote created a branch before any run')


class TestE2EDesktopStreamRun(_StreamJourney):
    def test_stream_ticket_runs_on_stream_branch_not_classic(self):
        """Journey 5. A ticket made from a workstream's chat runs on the WORKSTREAM's branch:
        no per-job branch exists afterwards, the worker's commit is on the workstream branch,
        and the default branch has not moved."""
        before = (self.git('rev-parse', 'HEAD'), self.git('status', '--porcelain'))
        stream, ticket = self.stream_with_a_done_ticket('math-ops')
        self.stop_runner()
        # R5: the branch varic MINTED for the workstream, pinned to what the built-in default
        # template renders for 'math-ops'.
        branch = f'runner/feat/math-ops-s{stream["id"]}'
        self.assertEqual(stream['base_branch'], branch)
        if 'stream_id' in ticket:
            self.assertEqual(ticket['stream_id'], stream['id'], f'ticket not stamped: {ticket}')

        runner_branches = self.branches('runner/*')
        self.assertIn(
            branch,
            runner_branches,
            f'the workstream branch was never created -- the ticket did not run on the '
            f'workstream. branches: {runner_branches}{self.evidence()}',
        )
        classic = self.branches('runner/job-*', 'feat/*', 'fix/*')
        self.assertEqual(
            classic,
            [],
            f'a per-job branch exists -- the workstream ticket fell through to the classic '
            f'path. branches: {runner_branches}{self.evidence()}',
        )
        self.assertIn(
            'stub worker commit',
            self.git('log', '--oneline', branch),
            f'the worker commit is not on {branch}',
        )
        self.assertEqual(
            self.git('rev-parse', 'main'), self.main0, 'the default branch moved on a run'
        )
        self.assertEqual(
            (self.git('rev-parse', 'HEAD'), self.git('status', '--porcelain')),
            before,
            'the folder itself changed: the run must work beside it, not in it',
        )
        self.assertEqual(self.git('remote'), '', 'a remote appeared: something was set up to push')
        self.assertIn('Operating in local repo', self.runner_out, self.evidence())


class TestE2EDesktopStreamShip(_StreamJourney):
    def test_stream_ships_to_default_branch(self):
        """Journey 6. The workstream's work is on its branch; Ship moves the DEFAULT branch
        to the workstream's tip. 'Ship does nothing' is the failure this exists to catch."""
        stream, _ticket = self.stream_with_a_done_ticket('math-ops')
        branch = stream['base_branch']
        tip = self.git('rev-parse', branch)
        self.assertNotEqual(tip, self.main0, 'the workstream branch never advanced')

        asked = self.ok('POST', f'/streams/{stream["id"]}/ship/')
        self.assertEqual(asked['merge_state'], 'shipping', asked)

        # The runner (still running) performs it. The OUTCOME is polled: the default
        # branch is at the workstream's tip.
        shipped = stack.poll(
            lambda: self.git('rev-parse', 'main', check=False) == tip, BUDGET_S, self.runner
        )
        # ...and the server has been told, so the page can say so.
        said = stack.poll(
            lambda: next(
                (
                    s
                    for s in (self.api('GET', '/streams/')[1] or [])
                    if isinstance(s, dict)
                    and s['id'] == stream['id']
                    and s['merge_state'] == 'shipped'
                ),
                None,
            ),
            20 if shipped else 1,
            self.runner,
        )
        self.stop_runner()
        self.assertTrue(
            shipped,
            f'the default branch did not move to the workstream tip (ship did nothing). '
            f'main={self.git("rev-parse", "main")} tip={tip}{self.evidence()}',
        )
        self.assertNotEqual(self.git('rev-parse', 'main'), self.main0)
        self.assertIn(
            'HELLO_E2E.txt',
            self.git('ls-tree', '-r', '--name-only', 'main'),
            'the shipped change is not on the default branch',
        )
        # The folder has `main` checked out, so the person is LOOKING at the shipped work:
        # the file is there, and the checkout does not read as a pile of pending changes.
        self.assertEqual(self.git('rev-parse', '--abbrev-ref', 'HEAD'), 'main')
        self.assertTrue(
            os.path.exists(os.path.join(self.S['repo'], 'HELLO_E2E.txt')),
            'main moved but the folder does not have the shipped file',
        )
        self.assertEqual(
            self.git('status', '--porcelain'),
            '',
            'after Ship the folder reads as changed: the branch moved under the checkout',
        )
        self.assertTrue(said, f'the workstream never read shipped over the API{self.evidence()}')
        self.assertEqual(said['status'], 'closed', said)


if __name__ == '__main__':
    unittest.main()
