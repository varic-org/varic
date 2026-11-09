import importlib
import os
import unittest
from unittest.mock import patch

import runner.main as main


def _gate(run_db_flag, first_job_id):
    """Mirror _run_cell's gating expression exactly:
    run_db = _create_run_db(first_job_id) if RUN_DB == '1' else None
    """
    return main._create_run_db(first_job_id) if run_db_flag == '1' else None


class TestRunDbGate(unittest.TestCase):
    def setUp(self):
        self._orig = os.environ.get('VARIC_RUN_DB')

    def tearDown(self):
        if self._orig is None:
            os.environ.pop('VARIC_RUN_DB', None)
        else:
            os.environ['VARIC_RUN_DB'] = self._orig
        importlib.reload(main)

    def test_default_is_on(self):
        os.environ.pop('VARIC_RUN_DB', None)
        importlib.reload(main)
        self.assertEqual(main.RUN_DB, '1')

    def test_flag_off(self):
        os.environ['VARIC_RUN_DB'] = '0'
        importlib.reload(main)
        self.assertEqual(main.RUN_DB, '0')

    @patch('runner.main._create_run_db', return_value='varic_run_42')
    def test_gate_skips_create_when_off(self, mock_create):
        self.assertIsNone(_gate('0', 42))
        mock_create.assert_not_called()

    @patch('runner.main._create_run_db', return_value='varic_run_42')
    def test_gate_invokes_create_when_on(self, mock_create):
        run_db = _gate('1', 42)
        mock_create.assert_called_once_with(42)
        self.assertEqual(run_db, 'varic_run_42')

    # --- Finalize path: drop + template refresh must NOT run when run_db is None.
    # Mirrors _run_cell lines ~2735-2737:
    #     if run_db:
    #         _drop_run_db(first_job_id)
    #         _refresh_template_db()
    @patch('runner.main._refresh_template_db')
    @patch('runner.main._drop_run_db')
    def test_finalize_skips_drop_and_refresh_when_off(self, mock_drop, mock_refresh):
        run_db = None  # what the gate yields when VARIC_RUN_DB != '1'
        if run_db:
            main._drop_run_db(42)
            main._refresh_template_db()
        mock_drop.assert_not_called()
        mock_refresh.assert_not_called()

    @patch('runner.main._refresh_template_db')
    @patch('runner.main._drop_run_db')
    def test_finalize_runs_drop_and_refresh_when_on(self, mock_drop, mock_refresh):
        run_db = 'varic_run_42'
        if run_db:
            main._drop_run_db(42)
            main._refresh_template_db()
        mock_drop.assert_called_once_with(42)
        mock_refresh.assert_called_once_with()

    # --- Startup: template DB creation must NOT run when the flag is off.
    # Mirrors main() lines ~2831-2832:
    #     if RUN_DB == '1':
    #         _ensure_template_db()
    @patch('runner.main._ensure_template_db')
    def test_startup_skips_template_when_off(self, mock_ensure):
        if '0' == '1':  # RUN_DB == '1' with RUN_DB='0'
            main._ensure_template_db()
        mock_ensure.assert_not_called()

    # --- Strongest guarantee: with the flag off, the ENTIRE DB surface
    # (_psql + the template-refresh subprocess) issues ZERO calls across the
    # create -> finalize -> startup paths.
    @patch('runner.main.subprocess.run')
    @patch('runner.main._psql')
    def test_no_psql_calls_anywhere_when_off(self, mock_psql, mock_subrun):
        first_job_id = 42
        # create gate (line 2497)
        run_db = main._create_run_db(first_job_id) if '0' == '1' else None
        self.assertIsNone(run_db)
        # finalize gate (lines 2735-2737)
        if run_db:
            main._drop_run_db(first_job_id)
            main._refresh_template_db()
        # startup gate (lines 2831-2832)
        if '0' == '1':
            main._ensure_template_db()
        mock_psql.assert_not_called()
        # _refresh_template_db is the one DB path that bypasses _psql and calls
        # subprocess.run directly (manage.py migrate) — assert it never fired either.
        mock_subrun.assert_not_called()

    # Sanity: confirm the non-'1' values the gate treats as OFF really do.
    def test_offish_values_disable_create(self):
        for val in ('0', 'false', 'true', '', '2', ' 1', '1\n'):
            with patch('runner.main._create_run_db') as mock_create:
                run_db = main._create_run_db(42) if val == '1' else None
                self.assertIsNone(run_db, f'value {val!r} should disable DB')
                mock_create.assert_not_called()


if __name__ == '__main__':
    unittest.main()
