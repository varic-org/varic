"""The ```varic-questions / ```varic-answers blocks, as the server reads them.

Run: cd services && python3 -m unittest plans_core.tests.test_questions_fence -v
"""

import json
import unittest

from plans_core import ANSWERS_TAG, QUESTIONS_TAG, parse_answers_fence, parse_questions_fence


def _fence(tag, payload):
    return f'Some prose.\n\n```{tag}\n{json.dumps(payload)}\n```'


def _q(**extra):
    return {'id': 'q1', 'text': 'Which?', 'options': [{'label': 'A'}, {'label': 'B'}], **extra}


class QuestionsFenceTest(unittest.TestCase):
    def test_a_question_is_single_choice_unless_it_says_multi(self):
        data, reason = parse_questions_fence(_fence(QUESTIONS_TAG, {'questions': [_q()]}))
        self.assertEqual(reason, '')
        self.assertIs(data['questions'][0]['multi'], False)
        data, _ = parse_questions_fence(_fence(QUESTIONS_TAG, {'questions': [_q(multi=True)]}))
        self.assertIs(data['questions'][0]['multi'], True)

    def test_a_multi_that_is_not_a_bool_is_single_choice_and_keeps_the_block(self):
        for multi in ('yes', 1, None, [], {'a': 1}):
            fence = _fence(QUESTIONS_TAG, {'questions': [_q(multi=multi)]})
            data, reason = parse_questions_fence(fence)
            self.assertEqual((data['questions'][0]['multi'], reason), (False, ''), multi)


class AnswersFenceTest(unittest.TestCase):
    def _one(self, answer):
        data, reason = parse_answers_fence(_fence(ANSWERS_TAG, {'answers': [answer]}))
        self.assertEqual(reason, '')
        return data['answers'][0]

    def test_a_single_choice_reads_as_before(self):
        a = self._one({'id': 'q1', 'option': 'a'})
        self.assertEqual(a, {'id': 'q1', 'option': 'a', 'options': ['a'], 'other': '',
                             'skip': False})  # fmt: skip

    def test_a_list_of_ids_is_every_choice_first_as_option(self):
        a = self._one({'id': 'q1', 'option': ['b', ' a ', 'b', '']})
        self.assertEqual((a['option'], a['options'], a['skip']), ('b', ['b', 'a'], False))

    def test_an_empty_list_is_a_skip_and_other_still_wins(self):
        self.assertTrue(self._one({'id': 'q1', 'option': []})['skip'])
        a = self._one({'id': 'q1', 'option': ['a'], 'other': 'mine'})
        self.assertEqual((a['option'], a['options'], a['other']), ('', [], 'mine'))

    def test_more_choices_than_a_question_can_offer_refuses_the_block(self):
        text = _fence(ANSWERS_TAG, {'answers': [{'id': 'q1', 'option': list('abcdef')}]})
        self.assertEqual(parse_answers_fence(text), (None, 'bad_answer'))


if __name__ == '__main__':  # pragma: no cover
    unittest.main()
