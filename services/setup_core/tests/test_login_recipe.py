"""How a repository makes a user, read from its own files, in the order the agent tries them.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_login_recipe -v
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from setup_core import login_recipe

README = """# App
Talk about a random seed used in our benchmark.

4. Run the migrate command: `$ docker-compose run django python3 manage.py migrate`
5. Add an admin user: `$ (sudo) docker-compose run django python3 manage.py createsuperuser`
"""
USER_MODEL = """from django.contrib.auth.models import AbstractBaseUser
class AppUser(AbstractBaseUser):
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["first_name", "last_name"]
"""


def _repo(files: dict) -> str:
    root = tempfile.mkdtemp()
    for rel, text in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as fh:
            fh.write(text)
    return root


class DjangoTest(unittest.TestCase):
    def setUp(self):
        self.root = _repo({
            'README.md': README, 'manage.py': '', 'accounts/models.py': USER_MODEL,
            'accounts/management/commands/create_test_user.py': '',
            'accounts/management/commands/add_users_to_a_team.py': '',
            'crm/management/commands/interview_seeder.py': '',
        })  # fmt: skip

    def test_the_readme_command_is_read_and_its_prose_is_not(self):
        self.assertEqual(
            login_recipe.readme_lines(self.root),
            ['docker-compose run django python3 manage.py createsuperuser'],
        )

    def test_only_commands_named_for_making_an_account_are_the_projects_own(self):
        (only,) = login_recipe.project_commands(self.root)
        self.assertTrue(only.startswith('python manage.py create_test_user'), only)

    def test_the_standard_command_carries_the_custom_user_models_fields(self):
        std = login_recipe.standard(self.root)
        self.assertIn('createsuperuser --noinput --first_name=Varic --last_name=Varic', std)
        self.assertIn('login field is `email`', std)

    def test_the_block_orders_them_and_runs_them_where_the_code_runs(self):
        text = login_recipe.facts_block(self.root, where='django')
        self.assertLess(text.index('The README says'), text.index("project's own command"))
        self.assertLess(text.index("project's own command"), text.index("framework's own"))
        self.assertIn('`docker compose exec django ...`', text)
        self.assertIn('`signup_url`', text)
        self.assertIn('`api_login_url`', text)


class OtherStacksTest(unittest.TestCase):
    def test_package_scripts_named_for_it_count(self):
        pkg = {'scripts': {'dev': 'next dev', 'seed': 'tsx seed.ts', 'create-admin': 'x',
                           'user-report': 'y'}}  # fmt: skip
        root = _repo({'package.json': json.dumps(pkg), 'prisma/seed.ts': ''})
        self.assertEqual(
            login_recipe.project_commands(root), ['npm run seed', 'npm run create-admin']
        )
        self.assertIn('npx prisma db seed', login_recipe.standard(root))

    def test_rails_and_laravel_have_their_seed(self):
        self.assertIn('db:seed', login_recipe.standard(_repo({'bin/rails': ''})))
        self.assertIn('artisan db:seed', login_recipe.standard(_repo({'artisan': ''})))

    def test_nothing_known_still_offers_the_apps_own_sign_up(self):
        text = login_recipe.facts_block(_repo({'main.go': ''}))
        self.assertIn("1. None of these: the app's own sign-up", text)


if __name__ == '__main__':
    unittest.main()
