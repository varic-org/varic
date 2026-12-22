"""What the chat-built workstream suites share: a project on this computer with a live box, and
the box's side of a step, a Revert and a Ship."""

import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, tag
from django.utils import timezone

from agents_core import worktree_git

from .. import (
    agents_box,
    agents_github,
    local_box,
    workstream_chat,
)
from ..factories import give_anthropic, mkproject
from ..models import Agent, AgentTurn, HostWork, WorkerHost
from ..schemas import WorkResultIn

git = worktree_git.git
PR = 'https://github.com/o/r/pull/7'
API = 'https://api.github.com/repos/o/r/pulls/7'


class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body, self.headers, self.text = status, body, {}, ''

    def json(self):
        return self._body


@tag('desktop')
class ChatCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw', is_staff=True)
        self.client.force_login(self.user)
        self.repo = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        git(self.repo, 'init', '-q', '-b', 'main')
        self.repo.joinpath('a.txt').write_text('a\n')
        git(self.repo, 'add', '.')
        git(self.repo, *worktree_git.WHO, 'commit', '-qm', 'init')
        self.project = mkproject(owner=self.user, name='Mine')
        give_anthropic(self.project, validated=True)
        local_box.attach(self.project, str(self.repo))
        self.project.refresh_from_db()
        self.live(self.project.box)
        self.streams = f'/api/devtools/streams/?project_id={self.project.id}'
        self.token = ''
        p = mock.patch.object(agents_github, 'token', lambda ctx: self.token)
        p.start()
        self.addCleanup(p.stop)

    def live(self, box):
        WorkerHost.objects.filter(pk=box.pk).update(last_seen_at=timezone.now(), work_kinds=['agents'])  # fmt: skip

    def create(self, picked='claude-sonnet-5-5', **more):
        """A workstream as the dialog makes it; `picked` is the model the person chose for its chat."""
        made = self.client.post(self.streams, {'name': 'Dark mode', **more}, 'application/json')
        Agent.objects.filter(template='workstream').update(provider='anthropic', model=picked)
        return made

    def mine(self, stream):
        found = next(s for s in self.client.get(self.streams).json() if s['id'] == stream['id'])
        return found['build']

    def step(self, build, text, prompt):
        """A turn as the box settles it: an edit in the chat's worktree, saved as its step."""
        agent = Agent.objects.get(pk=build['agent_id'])
        name = f'{agent.id}-{build["session"]}'
        if not (self.repo / worktree_git.DIR / name).exists():
            worktree_git.enter(self.repo, name, str(self.repo))
        (self.repo / worktree_git.DIR / name / 'a.txt').write_text(text)
        turn = AgentTurn.objects.create(agent=agent, session=build['session'], prompt=prompt, status='done')  # fmt: skip
        workstream_chat.saved(turn, worktree_git.step(self.repo, name, prompt))
        turn.refresh_from_db()
        return turn

    def job(self):
        return HostWork.objects.get(kind='agents', state='queued', params__has_key='workstream')

    def settle(self, detail=None, **payload):
        """The box's answer to the queued Revert or Ship; a revert really runs in the worktree."""
        work = self.job()
        job = work.params['workstream']
        if detail is None and job['op'] == 'revert':
            name = f'{work.params["agent_id"]}-{job["session"]}'
            made = worktree_git.undo(self.repo, name, job['before'], job['after'], job['message'])
            detail = {'error': made['refused']} if 'refused' in made else {'checkpoint': made}
        payload = WorkResultIn(**{'ok': True, 'detail': detail or {}, **payload})
        agents_box.on_result(work, payload)
        return job

    def urls(self, build):
        chat = f'/api/agents/{build["agent_id"]}/sessions/{build["session"]}'
        return f'{chat}/changes/', f'{chat}/ship/'

    def rule(self, **more):
        ws = self.project.workspace
        fields = {'require_issue_key': True, 'issue_key_pattern': r'KAN-\d+',
                  'issue_key_required_in': ['branch', 'pr_title', 'commits'],
                  'branch_template': 'feat/{ticket}-{slug}', **more}  # fmt: skip
        type(ws).objects.filter(pk=ws.pk).update(**fields)
        self.project.refresh_from_db()
