import unittest

from agents_core.routing import found_nothing


class FoundNothingTests(unittest.TestCase):
    def test_the_marker_alone_or_on_the_first_or_last_line_is_silence(self):
        for text in (
            'NOTHING',
            ' nothing. ',
            '**NOTHING**',
            'NOTHING\nno change',
            'Checked.\n\nNOTHING\n',
        ):
            self.assertTrue(found_nothing(text), text)

    def test_an_answer_that_only_opens_with_the_word_is_an_answer(self):
        for text in ('Nothing is broken, but the build is slow.', "Nothing's new\nmore", '', None):
            self.assertFalse(found_nothing(text), text)


if __name__ == '__main__':
    unittest.main()
