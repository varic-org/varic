"""DETERMINISTIC TIER — proves PLUMBING ONLY (no model is involved at all).

What these tests support: the parser degrades on payloads it does not recognise instead of
crashing, canonicalises the two live capture-mode vocabularies, and treats supersession as
state rather than a log.

What they do NOT support: any claim about whether the resolver finds the right code.

Run: PYTHONPATH=services python -m unittest resolver_core.tests.test_packet
"""

import unittest

from resolver_core import fixture_packets as fx
from resolver_core.packet import DEVTOOLS, ELEMENT, UNKNOWN_MODE, parse_packet


class TestDegradesInsteadOfCrashing(unittest.TestCase):
    def test_a_non_dict_body_is_a_warning_not_an_exception(self):
        for junk in (None, [], 'packet', 7):
            got = parse_packet(junk)
            assert got.warnings, junk
            assert got.entries == []

    def test_an_unknown_mode_is_carried_never_dropped(self):
        got = parse_packet(fx.packet(entries=[fx.entry(mode='hologram')]))
        assert got.entries[0].mode == UNKNOWN_MODE
        assert got.entries[0].raw_mode == 'hologram'
        assert any('hologram' in w for w in got.warnings)

    def test_unknown_fields_survive_on_raw(self):
        body = fx.packet()
        body['telepathy'] = {'strength': 9}
        body['entries'][0]['intent']['brand_new_field'] = ['x']
        got = parse_packet(body)
        assert got.raw['telepathy'] == {'strength': 9}
        assert got.entries[0].intent['brand_new_field'] == ['x']

    def test_wrong_types_everywhere_do_not_raise(self):
        body = fx.packet()
        body['targets'] = {'t_7': ['not', 'an', 'object']}
        body['entries'] = [{'entry_id': 'e_1', 'mode': 'element', 'targets': 'not-a-list'}]
        body['schema'] = 'nope'
        got = parse_packet(body)
        assert got.envelope_version == 0
        assert got.targets['t_7'].tag == ''
        assert got.entries[0].target_ids == []

    def test_a_dangling_target_id_warns_and_is_skipped(self):
        body = fx.packet(entries=[fx.entry(targets=['t_7', 't_missing'])])
        got = parse_packet(body)
        assert [t.target_id for t in got.entry_targets(got.entries[0])] == ['t_7']
        assert any('t_missing' in w for w in got.warnings)


class TestModeVocabularies(unittest.TestCase):
    """Two vocabularies are live in the tree today (packet.ts vs extension_ingest.py)."""

    def test_both_client_and_backend_spellings_canonicalise(self):
        pairs = (
            ('element', ELEMENT),
            ('pick', ELEMENT),
            ('devtools_capture', DEVTOOLS),
            ('devtools_diff', DEVTOOLS),
        )
        for spelling, canonical in pairs:
            got = parse_packet(fx.packet(entries=[fx.entry(mode=spelling)]))
            assert got.entries[0].mode == canonical, spelling


class TestSupersession(unittest.TestCase):
    def test_a_superseded_entry_is_provenance_not_state(self):
        got = parse_packet(fx.packet(entries=[fx.entry('e_1'), fx.entry('e_2', supersedes='e_1')]))
        assert [e.entry_id for e in got.entries] == ['e_1', 'e_2']
        assert [e.entry_id for e in got.active_entries()] == ['e_2']


class TestFieldsTheBandsDependOn(unittest.TestCase):
    def test_testid_is_found_under_any_of_the_common_spellings(self):
        for attr in ('data-testid', 'data-test-id', 'data-cy'):
            body = fx.packet(targets=[fx.target(identity={'attributes': {attr: 'plan-card'}})])
            assert parse_packet(body).targets['t_7'].testid == 'plan-card'

    def test_an_unreadable_rule_is_not_a_readable_one(self):
        body = fx.packet(
            targets=[
                fx.target(
                    matched_rules=[
                        {'sheet': 'https://cdn/x.css', 'readable': False, 'reason': 'cross_origin'}
                    ]
                )
            ]
        )
        assert parse_packet(body).targets['t_7'].has_readable_rule is False

    def test_framework_hint_is_parsed_when_present_and_none_when_absent(self):
        assert parse_packet(fx.packet()).targets['t_7'].framework is None
        body = fx.packet(
            targets=[
                fx.target(
                    identity={
                        'framework': {
                            'react_component_hint': 'PlanCard',
                            'file': 'src/components/billing/PlanCard.tsx',
                            'line': 41,
                            'confidence': 'high',
                        }
                    }
                )
            ]
        )
        hint = parse_packet(body).targets['t_7'].framework
        assert hint.component == 'PlanCard'
        assert hint.line == 41


class TestAPendingImageIsAnAbsentImage(unittest.TestCase):
    """The bytes ride out of band (the packet cap is 1 MiB), so a packet is routinely
    submitted BEFORE its crops are uploaded. An entry naming an asset id nobody delivered
    must never read as one whose pixels are in storage — there is nothing to fetch and no
    guarantee there ever will be."""

    def _entry(self, image):
        body = fx.packet(entries=[fx.entry(intent={'kind': 'region', 'image': image})])
        return parse_packet(body).entries[0]

    def test_a_delivered_image_is_evidence(self):
        entry = self._entry({'available': True, 'asset_id': 'as_1', 'delivery': 'delivered'})
        assert entry.image.get('asset_id') == 'as_1'
        assert entry.image_pending is False

    def test_a_pending_image_reads_as_absent(self):
        entry = self._entry({'available': True, 'asset_id': 'as_1', 'delivery': 'pending_upload'})
        assert entry.image == {}
        assert entry.image_pending is True

    def test_the_declared_id_survives_a_stale_pending_flag(self):
        # `image` and `declared_image_id` answer different questions and both are needed.
        # The stored packet says pending even for a crop that arrived — the client flips
        # that flag on its own copy after the upload, and the packet left minutes earlier —
        # so the id has to be readable regardless, for a reader that can ask the store.
        entry = self._entry({'available': True, 'asset_id': 'as_1', 'delivery': 'pending_upload'})
        assert entry.image == {}
        assert entry.declared_image_id == 'as_1'

    def test_a_failed_capture_declares_no_id_at_all(self):
        assert self._entry({'available': False, 'reason': 'off screen'}).declared_image_id == ''

    def test_a_marks_own_crop_leads_its_targets_crops(self):
        # Order is the budget: a caller caps how many pictures it pays for and the cap bites
        # from the end, so the mark's own framing shot must come first.
        from resolver_core.packet import declared_shot_ids

        entry = self._entry({'available': True, 'asset_id': 'as_own', 'delivery': 'delivered'})
        targets = [
            parse_packet(fx.packet(targets=[fx.target('t_1', crop_asset_id='as_t1')])).targets[
                't_1'
            ]
        ]
        assert declared_shot_ids(entry, targets) == ['as_own', 'as_t1']

    def test_a_failed_capture_and_a_missing_key_are_both_absent_and_not_pending(self):
        assert self._entry({'available': False, 'reason': 'off screen'}).image == {}
        assert self._entry({'available': False, 'reason': 'off screen'}).image_pending is False
        entry = parse_packet(fx.packet(entries=[fx.entry()])).entries[0]
        assert entry.image == {}
        assert entry.image_pending is False


if __name__ == '__main__':
    unittest.main()
