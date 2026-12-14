"""The memory view counts the runs that used each skill and sizes each skill.

Run: SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh devtools.tests.test_agents_memory_use
"""

from django.test import tag

from devtools.models import AgentStep, AgentTurn
from devtools.tests.test_agents_memory_app import SKILLS, MemoryCase


@tag('desktop')
class SkillUseTests(MemoryCase):
    def run_calling(self, *calls):
        n = AgentTurn.objects.filter(agent_id=self.agent['id']).count()
        turn = AgentTurn.objects.create(agent_id=self.agent['id'], session=n + 1, prompt='p',
                                        status=AgentTurn.Status.DONE)  # fmt: skip
        for seq, (name, args) in enumerate(calls):
            AgentStep.objects.create(turn=turn, seq=seq, kind='tool_call', name=name,
                                     payload={'id': str(seq), 'args': args})  # fmt: skip

    def skills(self):
        return {s['folder']: s for s in self.client.get(self.url).json()['skills']}

    def test_a_skill_never_used_says_zero_and_its_size_counts_every_file_in_its_folder(self):
        self.seed(memory=SKILLS)
        deploy = self.skills()['deploy']
        self.assertEqual(deploy['used'], 0)
        self.assertEqual(deploy['size'], len(SKILLS['skills/deploy/SKILL.md'].encode()) + 3)

    def test_each_run_that_called_or_read_a_skill_counts_once(self):
        self.seed(memory=SKILLS)
        self.run_calling(
            ('Skill', {'skill': 'Deploy'}),
            ('read', {'path': '/agent/memory/skills/deploy/SKILL.md'}),
        )
        self.run_calling(('bash', {'command': 'cat ~/codex-home/skills/agent/deploy/SKILL.md'}))
        self.run_calling(('read', {'path': '/home/u/skills/lint/SKILL.md'}))
        self.run_calling(('read', {'path': 'src/app.py'}), ('Skill', {'skill': 'other'}))
        found = self.skills()
        self.assertEqual(
            (found['deploy']['used'], found['lint']['used'], found['old']['used']), (2, 1, 0)
        )

    def test_another_agents_runs_do_not_count(self):
        self.seed(memory=SKILLS)
        r = self.post('/api/agents/', {'name': 'Other', 'project_id': self.project.id,
                                       'provider': 'openrouter', 'model': 'acme/m:free'})  # fmt: skip
        turn = AgentTurn.objects.create(agent_id=r.json()['id'], session=1, prompt='p')
        AgentStep.objects.create(turn=turn, seq=0, kind='tool_call', name='Skill',
                                 payload={'args': {'skill': 'deploy'}})  # fmt: skip
        self.assertEqual(self.skills()['deploy']['used'], 0)
