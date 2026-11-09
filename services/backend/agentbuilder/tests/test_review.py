"""Review builder — verdict mapping + diff-line filtering for a single GitHub
review. Pure functions, no network, no key.

R1 CAVEAT: everything here tests the DETERMINISTIC half of the review path — how a
diff is rendered for the model, and how findings are assembled into a GitHub payload.
No model ran. Whether a real model now cites anchorable lines and writes correct
suggestions is not, and cannot be, evidenced by this file."""

import json
import re

from django.test import SimpleTestCase

from agentbuilder.review import (
    _OUTSIDE_HEADING,
    VALID_VERDICTS,
    Finding,
    build_prompt,
    build_review,
    normalize_verdict,
    parse_review,
    render_numbered_diff,
    reviewable_lines,
    suggest_verdict,
)

_DIFF = (
    'diff --git a/views/lists.py b/views/lists.py\n'
    '--- a/views/lists.py\n'
    '+++ b/views/lists.py\n'
    '@@ -86,3 +86,5 @@ def share_list(request, list_id):\n'
    ' def share_list(request, list_id):\n'  # ctx  86
    '     data = json.loads(request.body)\n'  # ctx  87
    '+    lst = List.objects.get(id=list_id)\n'  # add  88
    '+    member = User.objects.get(email=data["e"])\n'  # add 89
    '     return JsonResponse({})\n'  # ctx  90
)

# Two files, with git's metadata block between them — the shape that used to make the
# walker count 'diff --git'/'index …' as file A's code and mint phantom line numbers.
_MULTI = (
    'diff --git a/a.py b/a.py\n'
    'index aaa..bbb 100644\n'
    '--- a/a.py\n'
    '+++ b/a.py\n'
    '@@ -1,2 +1,3 @@\n'
    ' one\n'  # ctx 1
    ' two\n'  # ctx 2
    '+three\n'  # add 3
    'diff --git a/b.py b/b.py\n'
    'index 111..222 100644\n'
    '--- a/b.py\n'
    '+++ b/b.py\n'
    '@@ -10,1 +10,2 @@\n'
    ' ten\n'  # ctx 10
    '+eleven\n'  # add 11
)

_DELETES = '--- a/d.py\n+++ b/d.py\n@@ -1,2 +1,1 @@\n kept\n-removed\n'


def _anchored(**kw):
    """An inline-anchorable finding on _DIFF, with overrides."""
    base = {'body': 'IDOR.', 'path': 'views/lists.py', 'line': 88, 'severity': 'critical'}
    return Finding(**{**base, **kw})


class ReviewableLinesTests(SimpleTestCase):
    def test_collects_added_and_context_right_side_lines(self):
        lines = reviewable_lines(_DIFF)
        self.assertIn(('views/lists.py', 88), lines)  # added
        self.assertIn(('views/lists.py', 89), lines)  # added
        self.assertIn(('views/lists.py', 86), lines)  # context
        self.assertIn(('views/lists.py', 90), lines)  # context after adds

    def test_empty_diff_is_empty_set(self):
        self.assertEqual(reviewable_lines(''), set())
        self.assertEqual(reviewable_lines(None), set())


class NumberedDiffTests(SimpleTestCase):
    """The renderer and the validator must agree, BY CONSTRUCTION. If the model is
    shown a number `build_review` will not anchor, the finding dies in the summary —
    which is the exact defect the numbering exists to fix."""

    def _printed(self, diff):
        return {
            (m.group(2), int(m.group(1)))
            for m in re.finditer(r'^ *(\d+) [+ ] ?(.*)$', render_numbered_diff(diff), re.MULTILINE)
        }

    def _printed_numbers(self, diff):
        return {n for _, n in self._printed(diff)}

    def test_every_printed_number_is_reviewable(self):
        printed = self._printed_numbers(_DIFF)
        self.assertTrue(printed)
        self.assertEqual(printed, {line for _, line in reviewable_lines(_DIFF)})

    def test_file_header_and_hunk_header_survive(self):
        rendered = render_numbered_diff(_DIFF)
        self.assertIn('### FILE: views/lists.py', rendered)
        self.assertIn('@@ -86,3 +86,5 @@', rendered)

    def test_added_and_context_carry_their_markers(self):
        rendered = render_numbered_diff(_DIFF)
        self.assertIn('    88 +     lst = List.objects.get(id=list_id)', rendered)
        self.assertIn('    86   def share_list(request, list_id):', rendered)

    def test_deleted_lines_get_no_number(self):
        rendered = render_numbered_diff(_DELETES)
        self.assertRegex(rendered, r'(?m)^ +- removed$')  # blank number column
        self.assertNotIn('2 - removed', rendered)
        self.assertEqual(self._printed_numbers(_DELETES), {1})  # only the context line

    def test_metadata_between_files_is_not_numbered_as_code(self):
        self.assertEqual(
            reviewable_lines(_MULTI),
            {('a.py', 1), ('a.py', 2), ('a.py', 3), ('b.py', 10), ('b.py', 11)},
        )
        rendered = render_numbered_diff(_MULTI)
        self.assertNotIn('diff --git', rendered)
        self.assertNotIn('index aaa..bbb', rendered)
        self.assertEqual(self._printed_numbers(_MULTI), {1, 2, 3, 10, 11})

    def test_multi_file_numbering_matches_the_validator(self):
        self.assertEqual(
            self._printed(_MULTI),
            {
                (t, n)
                for t, n in self._printed(_MULTI)
                if ('a.py' if n < 5 else 'b.py', n) in reviewable_lines(_MULTI)
            },
        )

    def test_prompt_carries_the_numbered_diff_not_the_raw_one(self):
        p = build_prompt(_DIFF, 'look hard')
        self.assertIn('look hard', p)
        self.assertIn('### FILE: views/lists.py', p)
        self.assertIn('88 +', p)

    def test_prompt_truncates_on_a_line_boundary(self):
        from agentbuilder import review as review_mod

        big = '--- a/big.py\n+++ b/big.py\n@@ -1,1 +1,%d @@\n' % 9000 + ''.join(
            f'+line {i} padded out a bit\n' for i in range(9000)
        )
        p = build_prompt(big, 'x')
        self.assertIn('[... diff truncated ...]', p)
        head = p.split('[... diff truncated ...]')[0]
        # no half-rendered row: every numbered row that survived is intact
        for row in head.splitlines():
            if re.match(r'^ *\d+ [+ ] ', row):
                self.assertTrue(row.rstrip().endswith('bit'), row)
        self.assertLess(len(head), review_mod._DIFF_LIMIT + 200)


class SuggestionBlockTests(SimpleTestCase):
    """A suggestion is a one-click Commit button. It must appear only where there is
    something for it to replace, and it must never be truncated by its own payload."""

    _FIX = '    lst = List.objects.get(id=list_id, owner=request.user)'

    def test_anchored_finding_renders_a_suggestion(self):
        f = _anchored(title='Scope the lookup to the requesting user', suggestion=self._FIX)
        review = build_review([f], _DIFF)
        self.assertEqual(len(review['comments']), 1)
        body = review['comments'][0]['body']
        self.assertIn('```suggestion', body)
        self.assertIn(self._FIX, body)
        self.assertIn('**Scope the lookup to the requesting user**', body)

    def test_summary_folded_finding_never_renders_a_suggestion(self):
        # A real line in a real file, but NOT in this diff — the case that produced
        # the summary blob. It folds into the body and loses the block entirely.
        f = Finding(
            body='IDOR.',
            path='custom_auth/views.py',
            line=4707,
            title='Scope the lookup',
            suggestion=self._FIX,
            severity='critical',
        )
        review = build_review([f], _DIFF)
        self.assertEqual(review['comments'], [])
        self.assertNotIn('```suggestion', review['body'])
        self.assertNotIn(self._FIX, review['body'])

    def test_no_suggestion_field_means_no_fence(self):
        review = build_review([_anchored(title='T')], _DIFF)
        self.assertNotIn('```suggestion', review['comments'][0]['body'])

    def test_blank_suggestion_is_not_an_empty_fence(self):
        review = build_review([_anchored(title='T', suggestion='   \n')], _DIFF)
        self.assertNotIn('suggestion', review['comments'][0]['body'])

    def test_backtick_heavy_suggestion_grows_the_fence(self):
        review = build_review([_anchored(suggestion='x = "```"')], _DIFF)
        self.assertIn('````suggestion', review['comments'][0]['body'])

    def test_multiline_span_when_both_ends_anchor(self):
        c = build_review([_anchored(line=89, start_line=88, suggestion='a\nb')], _DIFF)['comments'][
            0
        ]
        self.assertEqual((c['start_line'], c['start_side'], c['line']), (88, 'RIGHT', 89))

    def test_multiline_falls_back_to_one_line_when_the_start_is_off_diff(self):
        c = build_review([_anchored(line=88, start_line=40)], _DIFF)['comments'][0]
        self.assertNotIn('start_line', c)  # 40 would 422 the whole review
        self.assertEqual(c['line'], 88)

    def test_multiline_falls_back_when_the_start_is_not_above_the_end(self):
        c = build_review([_anchored(line=88, start_line=89)], _DIFF)['comments'][0]
        self.assertNotIn('start_line', c)


class CommentStructureTests(SimpleTestCase):
    def test_title_then_detail_then_suggestion(self):
        body = build_review(
            [_anchored(title='Scope it', body='Any user can read any list.', suggestion='FIXED')],
            _DIFF,
        )['comments'][0]['body']
        self.assertLess(body.index('**Scope it**'), body.index('Any user can read'))
        self.assertLess(body.index('Any user can read'), body.index('```suggestion'))

    def test_severity_icon_is_kept(self):
        body = build_review([_anchored(title='T')], _DIFF)['comments'][0]['body']
        self.assertTrue(body.startswith('🔴'))

    def test_finding_without_a_title_renders_the_old_shape(self):
        """Backward compatibility: a Finding built by pre-title code (or replayed from
        a gate proposal persisted before the field existed)."""
        body = build_review([Finding(body='plain note', path='views/lists.py', line=88)], _DIFF)[
            'comments'
        ][0]['body']
        self.assertNotIn('**', body)
        self.assertEqual(body, '🔵 plain note')

    def test_dict_finding_without_the_new_keys_still_renders(self):
        review = build_review(
            [{'body': 'IDOR', 'path': 'views/lists.py', 'line': 88, 'severity': 'critical'}], _DIFF
        )
        self.assertEqual(review['comments'][0]['body'], '🔴 IDOR')
        self.assertNotIn('start_line', review['comments'][0])

    def test_dict_finding_with_the_new_keys_renders_them(self):
        review = build_review(
            [
                {
                    'body': 'IDOR',
                    'path': 'views/lists.py',
                    'line': 88,
                    'severity': 'critical',
                    'title': 'Scope it',
                    'suggestion': 'FIXED',
                    'start_line': None,
                }
            ],
            _DIFF,
        )
        self.assertIn('**Scope it**', review['comments'][0]['body'])
        self.assertIn('```suggestion\nFIXED\n```', review['comments'][0]['body'])


class SummaryGroupingTests(SimpleTestCase):
    def test_header_leads_and_offdiff_findings_get_their_own_heading(self):
        findings = [
            _anchored(title='Scope it'),
            Finding(body='no test for the new branch', severity='warning'),
            Finding(body='stale comment', path='custom_auth/views.py', line=4707),
        ]
        body = build_review(findings, _DIFF, header='Two real problems; one blocks.')['body']
        self.assertTrue(body.startswith('Two real problems; one blocks.'))
        self.assertIn(_OUTSIDE_HEADING, body)
        self.assertLess(body.index(_OUTSIDE_HEADING), body.index('no test'))
        self.assertIn('`custom_auth/views.py:4707`', body)
        self.assertNotIn('Scope it', body)  # anchored → inline, not duplicated

    def test_no_heading_when_everything_anchored(self):
        review = build_review([_anchored(title='T')], _DIFF, header='One problem.')
        self.assertEqual(review['body'], 'One problem.')
        self.assertNotIn(_OUTSIDE_HEADING, review['body'])

    def test_offdiff_bullet_leads_with_the_title(self):
        body = build_review(
            [Finding(body='why it matters', path='x.py', line=9, title='Rename the flag')], _DIFF
        )['body']
        self.assertIn('`x.py:9` — **Rename the flag** — why it matters', body)


class SuggestVerdictTests(SimpleTestCase):
    def test_critical_blocks(self):
        self.assertEqual(suggest_verdict([Finding(body='x', severity='critical')]), 'changes')

    def test_non_critical_comments(self):
        self.assertEqual(suggest_verdict([Finding(body='x', severity='warning')]), 'comment')

    def test_nothing_approves(self):
        self.assertEqual(suggest_verdict([]), 'approve')


class BuildReviewTests(SimpleTestCase):
    def test_inline_when_line_in_diff_else_summary(self):
        findings = [
            Finding(body='IDOR', path='views/lists.py', line=88, severity='critical'),
            Finding(body='no test', severity='warning'),  # no line → summary
            Finding(
                body='stale', path='other.py', line=5, severity='info'
            ),  # not in diff → summary
        ]
        review = build_review(findings, _DIFF)
        self.assertEqual(review['event'], 'REQUEST_CHANGES')  # has a critical
        self.assertEqual(len(review['comments']), 1)
        c = review['comments'][0]
        self.assertEqual((c['path'], c['line'], c['side']), ('views/lists.py', 88, 'RIGHT'))
        self.assertIn('no test', review['body'])  # folded into summary
        self.assertIn('other.py', review['body'])  # line not in diff → summary

    def test_manual_verdict_overrides_suggestion(self):
        findings = [Finding(body='IDOR', path='views/lists.py', line=88, severity='critical')]
        self.assertEqual(build_review(findings, _DIFF, verdict='approve')['event'], 'APPROVE')

    def test_empty_findings_approve_with_no_comments(self):
        review = build_review([], _DIFF)
        self.assertEqual(review['event'], 'APPROVE')
        self.assertEqual(review['comments'], [])

    def test_comment_review_always_has_a_body(self):
        # a lone inline finding + COMMENT verdict still needs a non-empty body
        findings = [Finding(body='nit', path='views/lists.py', line=88, severity='info')]
        review = build_review(findings, _DIFF, verdict='comment')
        self.assertEqual(review['event'], 'COMMENT')
        self.assertTrue(review['body'])

    def test_accepts_finding_dicts(self):
        review = build_review(
            [{'body': 'IDOR', 'path': 'views/lists.py', 'line': 88, 'severity': 'critical'}], _DIFF
        )
        self.assertEqual(len(review['comments']), 1)


class ParseReviewTests(SimpleTestCase):
    """MIRROR of orchestrator/tests/test_workflow_review_hardening.ParseReviewTests —
    the two `review.py` modules must not drift.

    Only a LEADING fence was stripped, so any prose-wrapped response raised, and the
    model's real output was thrown away behind 'Expecting value: line 1 column 1'.
    Cloud's transport is an API call and so is less prone to a preamble than local's
    CLI agent — but 'less prone' is not 'immune', and a drifted mirror is its own bug.

    R1: these are transcript SHAPES a chatty model emits, asserted against the parser.
    No real model ran."""

    _BODY = {
        'summary': 'One bug.',
        'findings': [
            {'body': 'IDOR', 'path': 'views/lists.py', 'line': 88, 'severity': 'critical'}
        ],
    }

    def _obj(self):
        return json.dumps(self._BODY)

    def test_bare_json(self):
        self.assertEqual(len(parse_review(self._obj()).findings), 1)

    def test_fenced_json(self):
        self.assertEqual(len(parse_review(f'```json\n{self._obj()}\n```').findings), 1)

    def test_prose_preamble(self):
        r = parse_review(f'Here is my review of the diff:\n\n{self._obj()}')
        self.assertEqual(r.summary, 'One bug.')
        self.assertEqual(len(r.findings), 1)

    def test_prose_then_fence(self):
        raw = f'Sure — I reviewed the diff.\n\n```json\n{self._obj()}\n```'
        self.assertEqual(len(parse_review(raw).findings), 1)

    def test_trailing_note(self):
        raw = f'{self._obj()}\n\nLet me know if you want me to look deeper.'
        self.assertEqual(len(parse_review(raw).findings), 1)

    def test_trailing_note_with_a_brace_does_not_over_capture(self):
        raw = f'{self._obj()}\n\nNote: the `{{foo}}` placeholder is unrelated.'
        self.assertEqual(len(parse_review(raw).findings), 1)

    def test_unparseable_output_raises_but_quotes_the_model(self):
        with self.assertRaises(ValueError) as cm:
            parse_review('Sorry, I am unable to review this diff.')
        self.assertIn('unable to review', str(cm.exception))

    def test_title_suggestion_and_start_line_are_read(self):
        raw = json.dumps(
            {
                'summary': 's',
                'findings': [
                    {
                        'body': 'b',
                        'path': 'p.py',
                        'line': 9,
                        'title': ' Scope it ',
                        'suggestion': '    x = 1',
                        'start_line': '8',
                    }
                ],
            }
        )
        f = parse_review(raw).findings[0]
        self.assertEqual((f.title, f.suggestion, f.start_line), ('Scope it', '    x = 1', 8))

    def test_missing_new_fields_default_and_do_not_raise(self):
        f = parse_review(self._obj()).findings[0]
        self.assertEqual((f.title, f.suggestion, f.start_line), ('', None, None))

    def test_a_non_string_suggestion_is_dropped_not_coerced(self):
        raw = json.dumps(
            {
                'summary': 's',
                'findings': [
                    {
                        'body': 'b',
                        'path': 'p.py',
                        'line': 9,
                        'suggestion': {'code': 'x'},
                        'start_line': 'nope',
                    }
                ],
            }
        )
        f = parse_review(raw).findings[0]
        self.assertIsNone(f.suggestion)  # a fence around a dict is a broken button
        self.assertIsNone(f.start_line)


class NormalizeVerdictTests(SimpleTestCase):
    """F10 — an unrecognised verdict is a refusal, never a silent downgrade."""

    def test_case_and_whitespace_normalised(self):
        self.assertEqual(normalize_verdict('  Approve '), 'approve')
        self.assertEqual(normalize_verdict('REQUEST_CHANGES'), 'request_changes')

    def test_build_review_honours_a_mixed_case_verdict(self):
        findings = [Finding(body='IDOR', path='views/lists.py', line=88, severity='critical')]
        self.assertEqual(
            build_review(findings, _DIFF, verdict='REQUEST_CHANGES')['event'], 'REQUEST_CHANGES'
        )
        self.assertEqual(build_review(findings, _DIFF, verdict='Approve')['event'], 'APPROVE')

    def test_unknown_verdict_refused_with_the_valid_values(self):
        with self.assertRaises(ValueError) as cm:
            normalize_verdict('lgtm')
        for valid in VALID_VERDICTS:
            self.assertIn(valid, str(cm.exception))
