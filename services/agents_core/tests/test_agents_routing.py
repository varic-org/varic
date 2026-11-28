import unittest
from datetime import UTC, datetime, timedelta

from agents_core import triggers
from agents_core.routing import (
    check_proactive,
    found_nothing,
    proactive_due,
    proactive_quiet,
    with_context,
)


class WithContextTests(unittest.TestCase):
    def test_context_lines_come_before_the_message_and_none_changes_nothing(self):
        self.assertEqual(
            with_context('deploy?', ['Channel: #ops', 'Thread started with: it broke']),
            'Channel: #ops\nThread started with: it broke\n\ndeploy?',
        )
        self.assertEqual(with_context('deploy?', []), 'deploy?')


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


class ProactiveQuietTests(unittest.TestCase):
    def test_a_short_reply_that_says_nothing_was_found_is_quiet(self):
        for text in (
            'NOTHING',
            'The workspace appears to be completely empty - no files found in the current directory '
            "(`/work/app`). Without any codebase to analyze, there's nothing broken, stale, or due to "
            'investigate at this time.',
            'Nothing worth raising today.',
            'No issues found.',
        ):
            self.assertTrue(proactive_quiet(text), text)

    def test_a_finding_stays_even_when_it_opens_with_nothing(self):
        for text in (
            'Nothing is broken, but the build is slow.',
            'Nothing to report on CI; however the cert expires Friday.',
            "Here's a joke: why don't scientists trust atoms? They make up everything.",
            'The deploy key expires in 3 days. ' * 15 + 'Nothing else to report.',
            '',
        ):
            self.assertFalse(proactive_quiet(text), text)


class CheckProactiveTests(unittest.TestCase):
    def test_off_and_schedules_that_fire_at_most_hourly_pass(self):
        for cron, tz in (
            ('', ''),
            ('0 * * * *', ''),
            ('30 9 * * 1-5', 'Asia/Kolkata'),
            ('0 0-23 * * *', 'UTC'),
            ('*/60 * * * *', ''),
        ):
            check_proactive(cron, tz)

    def test_a_bad_value_is_refused_with_a_sentence_to_show(self):
        for cron, tz, said in (
            (True, '', 'takes a cron schedule'),
            (4, '', 'takes a cron schedule'),
            ('0 * * * *', 5, 'takes a cron schedule'),
            ('0 ' * 51, '', 'takes a cron schedule'),
            ('*/30 * * * *', '', 'at most once an hour'),
            ('0,30 * * * *', '', 'at most once an hour'),
            ('* * * * *', '', 'at most once an hour'),
            ('0 9 * *', '', 'five fields'),
            ('0 25 * * *', '', 'not valid'),
            ('0 * * * *', 'Mars/Base', 'Unknown time zone'),
            ('', 'Mars/Base', 'Unknown time zone'),
        ):
            with self.assertRaisesRegex(ValueError, said):
                check_proactive(cron, tz)


class ProactiveDueTests(unittest.TestCase):
    def test_a_slot_in_the_zone_after_the_last_check_is_due(self):
        last = datetime(2026, 11, 2, 3, 0, tzinfo=UTC)  # 08:30 in Kolkata
        at = lambda h, m: datetime(2026, 11, 2, h, m, tzinfo=UTC)  # noqa: E731
        self.assertFalse(proactive_due('30 9 * * *', 'Asia/Kolkata', last, at(3, 59)))
        self.assertTrue(proactive_due('30 9 * * *', 'Asia/Kolkata', last, at(4, 0)))

    def test_slots_missed_for_a_week_count_once(self):
        last = datetime(2026, 11, 2, 0, 0, tzinfo=UTC)
        now = datetime(2026, 11, 9, 0, 0, tzinfo=UTC)
        self.assertTrue(proactive_due('0 9 * * *', '', last, now))
        self.assertFalse(proactive_due('0 9 * * *', '', now, now))


class RepeatedHourTests(unittest.TestCase):
    """New York's clocks go back at 06:00 UTC on 2026-11-01: 01:00-02:00 local happens twice."""

    NY = 'America/New_York'
    second_one_ten = datetime(2026, 11, 1, 6, 10, tzinfo=UTC)

    def test_the_next_time_is_never_in_the_past(self):
        for config in ({'cron': '30 * * * *'}, {'days': list(triggers.DAYS), 'time': '01:30'}):
            nxt = triggers.next_fire({**config, 'tz': self.NY}, self.second_one_ten)
            self.assertGreater(nxt, self.second_one_ten, config)

    def test_a_repeat_keeps_its_interval(self):
        before = datetime(2026, 11, 1, 5, 50, tzinfo=UTC)
        self.assertEqual(
            triggers.next_fire({'every': 15, 'tz': self.NY}, before) - before, timedelta(minutes=15)
        )

    def test_a_proactive_check_just_made_is_not_due_again(self):
        last = datetime(2026, 11, 1, 6, 5, tzinfo=UTC)
        self.assertFalse(proactive_due('30 * * * *', self.NY, last, self.second_one_ten))


if __name__ == '__main__':
    unittest.main()
