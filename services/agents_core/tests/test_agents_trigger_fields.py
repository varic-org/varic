"""A webhook's prompt template: the fields it takes, the body typed fields make, and the GitHub
events a trigger listens to.

Run: cd services && PYTHONPATH=$PWD python3 -m unittest agents_core.tests.test_agents_trigger_fields
"""

import unittest

from agents_core import triggers


class FieldTests(unittest.TestCase):
    def test_fields_are_listed_once_in_order_without_the_whole_body(self):
        self.assertEqual(triggers.fields('{{ b.c }} {{a}} {{body}} {{b.c}}'), ['b.c', 'a'])
        self.assertEqual(triggers.fields(''), [])

    def test_typed_fields_make_the_body_the_template_reads(self):
        body = triggers.filled({'pull_request.html_url': 'u', 'number': '7'})
        self.assertEqual(body, {'pull_request': {'html_url': 'u'}, 'number': '7'})
        self.assertEqual(triggers.render('#{{number}} {{pull_request.html_url}}', body), '#7 u')
        with self.assertRaises(ValueError):
            triggers.filled({'a': 'x', 'a.b': 'y'})

    def test_a_github_trigger_with_no_prompt_uses_its_events(self):
        github = {'event': 'review_requested', 'repo': 'acme/web'}
        self.assertEqual(
            triggers.template({'github': github}), triggers.GITHUB['review_requested'][3]
        )
        self.assertEqual(triggers.template({'github': github, 'prompt': 'Mine'}), 'Mine')
        self.assertEqual(triggers.template({}), '')


class ReviewEventTests(unittest.TestCase):
    def accepts(self, event, sent, payload):
        return triggers.github_accepts({'event': event, 'repo': 'acme/web'}, sent,
                                       {'repository': {'full_name': 'acme/web'}, **payload})  # fmt: skip

    def test_a_review_asked_for_is_a_pull_request_event_with_that_action(self):
        self.assertTrue(
            self.accepts('review_requested', 'pull_request', {'action': 'review_requested'})
        )
        self.assertFalse(self.accepts('review_requested', 'pull_request', {'action': 'opened'}))
        self.assertFalse(
            self.accepts('pull_request', 'pull_request', {'action': 'review_requested'})
        )

    def test_a_label_added_is_the_triggers_own_label_whatever_its_case(self):
        github = {'event': 'labeled', 'repo': 'acme/web', 'label': 'AI-Review'}
        body = {'repository': {'full_name': 'acme/web'}, 'action': 'labeled'}
        hit = lambda name: triggers.github_accepts(  # noqa: E731
            github, 'pull_request', {**body, 'label': {'name': name}}
        )
        self.assertTrue(hit('ai-review'))
        self.assertFalse(hit('bug'))
        self.assertFalse(triggers.github_accepts(github, 'pull_request', body))
        triggers.check_github('webhook', github)
        for bad in ({'event': 'labeled', 'repo': 'acme/web'},
                    {'event': 'labeled', 'repo': 'acme/web', 'label': ''},
                    {'event': 'push', 'repo': 'acme/web', 'label': 'x'}):  # fmt: skip
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                triggers.check_github('webhook', bad)


if __name__ == '__main__':
    unittest.main()
