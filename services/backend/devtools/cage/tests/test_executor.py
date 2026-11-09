"""Per-project cage gate tests (cage_enabled_for). No container, no DB.

Env-allowlist only — both env unset MUST mean inline for every project (byte-identical
to today). mock.patch.dict(clearing the two keys) restores env after each case.
"""

from unittest import mock

from django.test import SimpleTestCase

from ..executor import cage_enabled_for

_KEYS = ('VARIC_PREVIEW_EXECUTOR', 'VARIC_CAGE_PROJECT_IDS')


def _env(**overrides):
    """Patch the two gate env vars, clearing any inherited value first."""
    base = dict.fromkeys(_KEYS, '')
    base.update(overrides)
    return mock.patch.dict('os.environ', base, clear=False)


class CageEnabledForTest(SimpleTestCase):
    def test_both_absent_is_inline(self):
        with mock.patch.dict('os.environ', {}, clear=False) as env:
            for k in _KEYS:
                env.pop(k, None)
            self.assertFalse(cage_enabled_for(7))
            self.assertFalse(cage_enabled_for('7'))

    def test_both_empty_is_inline(self):
        with _env():
            self.assertFalse(cage_enabled_for(7))
            self.assertFalse(cage_enabled_for('7'))

    def test_allowlist_contains_id_is_cage(self):
        with _env(VARIC_CAGE_PROJECT_IDS='7,12'):
            self.assertTrue(cage_enabled_for(7))
            self.assertTrue(cage_enabled_for('12'))

    def test_allowlist_missing_id_is_inline(self):
        with _env(VARIC_CAGE_PROJECT_IDS='7,12'):
            self.assertFalse(cage_enabled_for(9))
            self.assertFalse(cage_enabled_for('99'))

    def test_whitespace_and_blank_entries_tolerated(self):
        with _env(VARIC_CAGE_PROJECT_IDS=' 7 , ,, 12 ,'):
            self.assertTrue(cage_enabled_for(7))
            self.assertTrue(cage_enabled_for(12))
            self.assertFalse(cage_enabled_for(3))

    def test_empty_allowlist_string_is_inline(self):
        with _env(VARIC_CAGE_PROJECT_IDS='   '):
            self.assertFalse(cage_enabled_for(7))

    def test_global_override_forces_cage_regardless_of_allowlist(self):
        with _env(VARIC_PREVIEW_EXECUTOR='cage'):
            self.assertTrue(cage_enabled_for(999))
        with _env(VARIC_PREVIEW_EXECUTOR='CAGE ', VARIC_CAGE_PROJECT_IDS=''):
            self.assertTrue(cage_enabled_for(999))

    def test_global_inline_does_not_force_cage(self):
        with _env(VARIC_PREVIEW_EXECUTOR='inline', VARIC_CAGE_PROJECT_IDS='7'):
            self.assertFalse(cage_enabled_for(9))
            self.assertTrue(cage_enabled_for(7))
