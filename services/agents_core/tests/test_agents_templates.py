import unittest

from agents_core import triggers
from agents_core.templates import (
    ANYWHERE,
    EXTENSION_BUILDER,
    TEMPLATES,
    Input,
    Ref,
    SlackChannel,
    Template,
    TriggerSpec,
    materialize,
    parse_inputs,
)

CHANNEL = SlackChannel('C1', 'general')


class MaterializeTests(unittest.TestCase):
    def test_a_picked_channel_and_time_land_in_the_trigger_config(self):
        made = materialize(TEMPLATES['slack-helper'], {'channel': CHANNEL})
        self.assertEqual(
            made.triggers[0]['config'], {'channel_id': 'C1', 'channel_name': 'general'}
        )
        made = materialize(TEMPLATES['release-notes'], {'time': '08:30'}, 'Asia/Kolkata')
        config = made.triggers[0]['config']
        self.assertEqual((config['time'], config['tz']), ('08:30', 'Asia/Kolkata'))

    def test_a_time_input_falls_back_to_its_default_and_tz_to_utc(self):
        config = materialize(TEMPLATES['release-notes'], {}).triggers[0]['config']
        self.assertEqual((config['time'], config['tz']), ('09:00', 'UTC'))

    def test_a_bad_input_is_named(self):
        cases = [
            ('slack-helper', {}, 'channel'),
            ('slack-helper', {'channel': {'id': '', 'name': 'x'}}, 'channel'),
            ('slack-helper', {'channel': 'C1'}, 'channel'),
            ('slack-helper', {'channel': {'id': 'C1', 'name': 'g'}, 'other': 1}, 'other'),
            ('release-notes', {'time': '25:00'}, 'time'),
            ('release-notes', {'time': 9}, 'time'),
        ]
        for key, inputs, named in cases:
            with self.subTest(key=key, inputs=inputs), self.assertRaisesRegex(ValueError, named):
                t = TEMPLATES[key]
                materialize(t, parse_inputs(t, inputs))

    def test_a_channel_is_parsed_from_the_request_shape(self):
        t = TEMPLATES['slack-helper']
        parsed = parse_inputs(t, {'channel': {'id': ' C1 ', 'name': ' general '}})
        self.assertEqual(parsed, {'channel': CHANNEL})

    def test_the_teams_helper_hears_anywhere_in_teams_unless_a_channel_is_picked(self):
        t = TEMPLATES['teams-helper']
        anywhere = materialize(t, parse_inputs(t, {})).triggers[0]['config']
        self.assertEqual(anywhere, {'channel_id': ANYWHERE, 'channel_name': '', 'app': 'teams'})
        picked = parse_inputs(t, {'channel': {'id': '19:a@thread.tacv2', 'name': 'Eng › Ops'}})
        config = materialize(t, picked).triggers[0]['config']
        self.assertEqual(
            config, {'channel_id': '19:a@thread.tacv2', 'channel_name': 'Eng › Ops', 'app': 'teams'}
        )
        sent = parse_inputs(t, {'channel': {'id': ANYWHERE, 'name': ''}})
        self.assertEqual(materialize(t, sent).triggers[0]['config'], anywhere)

    def test_each_chat_helper_needs_its_own_app(self):
        self.assertEqual(TEMPLATES['slack-helper'].needs, {'provider', 'slack'})
        self.assertEqual(TEMPLATES['teams-helper'].needs, {'provider', 'teams'})

    def test_a_reviewer_run_needs_only_the_pull_request_link(self):
        config = materialize(TEMPLATES['pr-reviewer'], {}).triggers[0]['config']
        self.assertEqual(triggers.fields(config['prompt']), ['pull_request.html_url'])

    def test_the_reviewer_reviews_a_commit_once(self):
        said = materialize(TEMPLATES['pr-reviewer'], {}).agent['instructions']
        self.assertIn('First read github GET /pulls/<number>/reviews', said)
        self.assertIn('post nothing and say it is already reviewed', said)
        self.assertIn('review only what changed since it', said)
        self.assertIn('ending with the line "Reviewed at <head.sha>."', said)

    def test_a_ref_is_filled_whole_and_a_look_alike_string_is_not(self):
        t = Template('t', 1, 'T', '', 'schedule', {}, (TriggerSpec('schedule', {
            'time': Ref('time'), 'tz': Ref('tz'), 'prompt': '{time} {{x}}'}),),
                     inputs=(Input('time', 'Time', 'time', '09:00'),))  # fmt: skip
        config = materialize(t, {}, 'Asia/Kolkata').triggers[0]['config']
        self.assertEqual(config, {'time': '09:00', 'tz': 'Asia/Kolkata', 'prompt': '{time} {{x}}'})

    def test_the_template_is_not_changed_by_materializing_it(self):
        t = Template('t', 1, 'T', '', 'schedule', {'tools': ['read']}, (TriggerSpec('schedule', {'time': Ref('time')}),),
                     {'MEMORY.md': 'a'}, (Input('time', 'Time', 'time', '09:00'),))  # fmt: skip
        made = materialize(t, {'time': '10:00'})
        made.memory['x'] = 'y'
        made.agent['tools'].append('bash')
        self.assertEqual(t.triggers[0].config, {'time': Ref('time')})
        self.assertEqual(t.memory, {'MEMORY.md': 'a'})


class ExtensionBuilderTests(unittest.TestCase):
    def test_it_is_made_for_a_project_and_never_offered_in_the_gallery(self):
        self.assertNotIn(EXTENSION_BUILDER.key, TEMPLATES)

    def test_it_edits_code_in_its_own_worktree_and_opens_pull_requests(self):
        agent = EXTENSION_BUILDER.agent
        self.assertTrue({'edit', 'bash', 'issues'} <= set(agent['tools']))
        self.assertTrue(agent['worktree'])
        self.assertNotIn('model', agent)


if __name__ == '__main__':
    unittest.main()
