import unittest

from runner.main import (
    _is_cross_cutting,
    _load_persona,
)


class TestLoadUpperTierPersonas(unittest.TestCase):
    def test_loads_sherlock_body_without_frontmatter(self):
        body = _load_persona('sherlock')
        self.assertIsNotNone(body)
        self.assertTrue(body)
        self.assertFalse(body.startswith('---'))
        self.assertNotIn('name: sherlock', body)
        self.assertIn('Sherlock', body)

    def test_loads_architect_body_without_frontmatter(self):
        body = _load_persona('architect')
        self.assertIsNotNone(body)
        self.assertTrue(body)
        self.assertFalse(body.startswith('---'))
        self.assertNotIn('name: architect', body)


class TestIsCrossCutting(unittest.TestCase):
    def test_empty_is_local(self):
        self.assertFalse(_is_cross_cutting([]))

    def test_single_file_single_component_is_local(self):
        self.assertFalse(_is_cross_cutting(['backend/a.py']))

    def test_multiple_components_is_cross_cutting(self):
        self.assertTrue(_is_cross_cutting(['backend/a.py', 'frontend/b.tsx']))

    def test_six_files_single_dir_is_cross_cutting(self):
        files = [f'backend/f{i}.py' for i in range(6)]
        self.assertTrue(_is_cross_cutting(files))

    def test_three_files_single_dir_is_local(self):
        files = [f'backend/f{i}.py' for i in range(3)]
        self.assertFalse(_is_cross_cutting(files))

    def test_five_files_single_dir_is_local(self):
        # Boundary: the >5 rule means exactly 5 in one component is still local.
        files = [f'backend/f{i}.py' for i in range(5)]
        self.assertFalse(_is_cross_cutting(files))

    def test_absolute_paths_still_detect_components(self):
        # Leading slash must not collapse distinct components to one.
        self.assertTrue(_is_cross_cutting(['/backend/a.py', '/frontend/b.tsx']))


if __name__ == '__main__':
    unittest.main()
