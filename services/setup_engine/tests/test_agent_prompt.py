"""What the agent is TOLD. The v1 knowledge tables moved in here, and had to.

`setup_core/inventory.py` held a dict of manifest filenames to stacks, and `setup_core/specs.py`
held tuples of the files worth reading, ranked. Both were deleted on 2026-09-20 with the rest of
the v1 planner. The rules they encoded did not go with them: they are instructions to an agent
that can read the repository itself, which is D1' -- the model knows the world, Varic knows the
boundary. A table in code can only ever be a list somebody remembered to write.

These tests are prose assertions, which is a weak form of test, and they are here anyway for one
reason: the rules they pin are the only remaining statement of two blessed-track requirements
(R382, R383), and a requirement with no test at all is worse than one with a shallow test. What
the agent DOES with the instruction is covered by the real-model lane in
`infra/scripts/e2e_setup_capture.py --agent`, which is not quoted from here.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_agent_prompt -v
"""

from __future__ import annotations

import re
import unittest

from setup_engine.agent_prompt import SYSTEM, task_prompt
from setup_engine.home_harness import isolate_home


class EvidenceIsRankedByWhatExecutesItTest(unittest.TestCase):
    """R383. The ranking is not taste: it is "does anything execute this file".

    A CI workflow runs on every push, so rot turns the build red. A Dockerfile builds. A README
    is checked by nobody. That ordering used to live in `specs.py` as tuples; it lives here now.
    """

    def setUp(self):
        isolate_home(self)

    def test_the_agent_is_told_to_look_before_it_proposes(self):
        self.assertIn('Look first', SYSTEM)

    def test_the_ranked_sources_are_all_named(self):
        for source in ('README', 'Dockerfile', 'CI'):
            self.assertIn(source, SYSTEM, f'{source} is no longer named as evidence')

    def test_the_reason_for_the_ranking_travels_with_it(self):
        # A rule with its reason attached survives paraphrase; a bare rule does not. This is
        # the same lesson the end-predicate instruction is built on.
        self.assertIn('cannot rot silently', SYSTEM)
        self.assertIn('checked by nobody', SYSTEM)

    def test_the_production_command_trap_is_still_called_out(self):
        # A Dockerfile's CMD is the production entrypoint, not the dev server. Taking it as
        # the way to run the project is a specific, repeated failure.
        self.assertIn('CMD', SYSTEM)
        self.assertIn('PRODUCTION', SYSTEM)


class NoProjectIsRefusedForItsStackTest(unittest.TestCase):
    """R382. "Unsupported stack" is not a sentence this feature may produce.

    `inventory.py` carried 23 manifest filenames. There are more languages in the world than
    anyone will put in a dict, and the table's own docstring said so -- it was an accelerator
    and never a gate. Now there is no table to be absent from: the agent reads the repository,
    and a Dockerfile names its own toolchain whatever the language is.
    """

    def setUp(self):
        isolate_home(self)

    def test_nothing_in_the_instructions_enumerates_languages(self):
        # The exact failure this guards: a list of stacks in the prompt is the table again,
        # just moved somewhere harder to notice.
        # Whole words only: "Escalating privilege" contains "scala", which is exactly the
        # kind of false positive that gets a real guard deleted for being noisy.
        stacks = ('rust', 'elixir', 'clojure', 'scala', 'dart', 'golang')
        named = [s for s in stacks if re.search(rf'\b{s}\b', SYSTEM, re.IGNORECASE)]
        self.assertEqual(named, [], f'the prompt has grown a language list: {named}')

    def test_the_agent_is_never_given_a_way_to_call_a_project_unsupported(self):
        self.assertNotIn('unsupported', SYSTEM.lower())


class AttendedRunTest(unittest.TestCase):
    """A person is there: the agent asks with a recommendation, acts on what they say, and fixes
    its own failures -- instead of the one-shot contract of never asking."""

    def setUp(self):
        isolate_home(self)
        self.attended = SYSTEM

    def test_it_asks_with_options_and_a_recommended_answer(self):
        self.assertIn('ask_user', self.attended)
        self.assertIn('recommended', self.attended)
        self.assertIn('options', self.attended)

    def test_the_persons_words_outrank_inference(self):
        self.assertIn('outrank', self.attended)
        for tool in ('read_url', 'save_secret'):
            self.assertIn(tool, self.attended)
        self.assertIn('kind "secret"', self.attended)
        self.assertIn('fake the database', self.attended)

    def test_it_is_eager_to_fix_what_fails(self):
        self.assertIn('READ THE ERROR', self.attended)
        self.assertIn('Do not stop at the first failure', self.attended)

    def test_the_one_shot_rules_are_gone(self):
        self.assertNotIn('Never end your turn with a question', self.attended)
        self.assertNotIn('Nobody may be watching', self.attended)

    def test_it_still_ends_every_attempt_with_a_runbook_and_block_and_never_invents(self):
        self.assertIn('setup-result', self.attended)
        self.assertIn('RUNBOOK', self.attended)
        self.assertIn('Inventing a secret', self.attended)

    def test_what_it_says_to_the_person_never_names_the_runbook_or_block(self):
        self.assertIn('never mention the runbook or the setup-result block', self.attended)


class WhereItRunsTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_a_laptop_leaves_the_machine_level_ask_to_varic(self):
        # R439: asking about Docker first, in prose, was how one action got asked seven times.
        prompt = task_prompt('/r', contained=False)
        self.assertIn('varic asks them itself', prompt)
        self.assertIn('never ask about it yourself first', prompt)
        self.assertNotIn('with the exact command', prompt)

    def test_a_pending_permission_covers_every_spelling_and_the_goal_is_all_of_it(self):
        self.assertIn('covers every spelling of that action', SYSTEM)
        self.assertRegex(SYSTEM, r'never\s+try another spelling')
        self.assertIn('Never fall back to part of the app', SYSTEM)
        self.assertIn('`open -a Docker`', SYSTEM)
        self.assertIn('DIAGNOSIS:', SYSTEM)

    def test_a_container_just_does_it(self):
        prompt = ' '.join(task_prompt('/r', contained=True).split())
        self.assertIn('without asking', prompt)
        self.assertIn('read-only, under /opt/varic/runtimes', prompt)
        self.assertNotIn('install whatever the project needs', prompt)

    def test_a_container_offers_the_test_command_when_there_is_no_server(self):
        """Real box, 2026-10-03: told only `http_ok` counts, the agent asked a library's owner
        for an http check that could not exist."""
        prompt = ' '.join(task_prompt('/r', contained=True).split())
        self.assertIn('`cmd_exit_zero`', prompt)
        self.assertIn('no server', prompt)
        self.assertNotIn('must be an `http_ok`', prompt)

    def test_no_server_means_no_app_url(self):
        """Real box, 2026-10-03: a library's result card read "none" where the URL goes."""
        self.assertIn('Leave `app_url` out entirely', ' '.join(SYSTEM.split()))

    def test_the_prompt_says_a_command_check_is_tests_only(self):
        """`parse_result` refuses any `cmd_exit_zero` that is not a test run; a prompt that
        offers more sends the agent into a refusal it was told to walk into."""
        for prompt in (SYSTEM, task_prompt('/r', contained=True)):
            prompt = ' '.join(prompt.split())
            self.assertIn("only when it runs the project's own tests", prompt)
            self.assertIn('plain argv', prompt)

    def test_a_container_says_pnpm_and_yarn_are_there_and_corepack_enable_is_not(self):
        """The agent ran `pnpm --version` (exit 127) and then `corepack enable` (EROFS)."""
        prompt = task_prompt('/r', contained=True)
        self.assertIn('`pnpm` and `yarn` are on the PATH', prompt)
        self.assertIn('do not run `corepack enable`', prompt)
        self.assertNotIn('corepack', task_prompt('/r', contained=False))


_FLAT = ' '.join(SYSTEM.split())


class DependenciesComeFromTheLockfileTest(unittest.TestCase):
    """Found live 2026-09-28: `npm install` in a pnpm repo, then `npm install
    @clerk/nextjs@latest`, then "the source is incompatible" -- drift the run made itself."""

    def setUp(self):
        isolate_home(self)

    def test_the_package_manager_comes_from_the_lockfile(self):
        for lockfile, command in (
            ('pnpm-lock.yaml', 'pnpm install --frozen-lockfile'),
            ('package-lock.json', 'npm ci'),
            ('yarn.lock', 'yarn install --immutable'),
            ('bun.lockb', 'bun install --frozen-lockfile'),
            ('uv.lock', 'uv sync --frozen'),
            ('poetry.lock', 'poetry install'),
            ('Gemfile.lock', 'bundle install'),
            ('go.sum', 'go mod download'),
            ('Cargo.lock', 'cargo build --locked'),
            ('composer.lock', 'composer install'),
        ):
            with self.subTest(lockfile=lockfile):
                self.assertIn(f'`{lockfile}` -> `{command}`', _FLAT)

    def test_it_never_upgrades_to_get_past_an_error(self):
        self.assertIn('Never upgrade, add or remove a dependency', _FLAT)
        self.assertIn('re-install from the lockfile', _FLAT)


class QuestionsAreCardsTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_every_choice_goes_through_the_ask_tool(self):
        self.assertIn('never write the question as text', _FLAT)

    def test_a_needed_code_change_is_offered_as_a_ticket_not_made(self):
        for option in ('"Create a ticket to fix it"', '"Leave it"'):
            self.assertIn(option, _FLAT)
        self.assertIn('record their choice in the runbook', _FLAT)

    def test_fix_round_agent_behaviour(self):
        # Django e2e: after "Leave it" the agent pinned numpy/Cython round the same pandas build;
        # the runbook guessed a cause; and an option offered an edit Varic refuses.
        self.assertNotIn('setup copy only', _FLAT)
        self.assertIn('Offer only what Varic will let you do', _FLAT)
        self.assertIn('ends that problem', _FLAT)
        self.assertIn('Do not work around the same failure another way', _FLAT)
        self.assertIn('never a guess dressed as a reason', _FLAT)


class Run4Verdicts(unittest.TestCase):
    """Run 4: the runbook offered "Choose one mode: Production (Recommended) / Development"; a
    placeholder database was followed by a question to create a user in the owner's Postgres; a
    Skipped permission came back as the same question in other words."""

    def setUp(self):
        isolate_home(self)

    def test_the_runbook_gives_one_way_to_run(self):
        self.assertRegex(SYSTEM, r'The runbook gives ONE way to run the project')
        self.assertRegex(SYSTEM, r'never a second set of\s+steps')

    def test_a_placeholder_touches_no_database(self):
        self.assertIn('no database is touched at all', task_prompt('/r', contained=False))

    def test_a_no_is_final_unless_they_raise_it(self):
        self.assertIn('unless they raise it themselves', SYSTEM)


class RuntimesAreVaricsTest(unittest.TestCase):
    """R743 §4: the repository decides the runtimes, Varic installs them, the agent never does.
    The cloud run that started this compiled Python with mise and wrote a stub `nis.py`."""

    def setUp(self):
        isolate_home(self)

    def test_the_agent_is_told_it_never_installs_a_runtime(self):
        flat = ' '.join(SYSTEM.split())
        self.assertIn('The language runtimes are not yours to choose or install', flat)
        self.assertIn('Never install, switch, download or build a runtime', flat)
        self.assertIn('never write a stand-in file', flat)
        self.assertIn('Installing a language runtime is never yours to do, on any machine', flat)
        self.assertIn('a `settings/varic.py`', flat)
        self.assertIn('"needs Python 2.7, which is not on the PATH"', flat)
        self.assertNotIn('say whether this machine matches', flat)
        self.assertNotIn('(Docker, nvm, brew)', flat)

    def test_a_laptop_is_told_a_runtime_version_is_not_its_to_install(self):
        flat = ' '.join(task_prompt('/r', contained=False).split())
        self.assertIn('Anything machine-wide (a global install, starting containers)', flat)
        self.assertIn('A runtime version is not one of them', flat)
        self.assertNotIn('a runtime version, starting containers', flat)

    def test_the_runtimes_block_is_said_when_there_is_one(self):
        block = (
            "## Runtimes (installed by Varic from this repository's own files -- first on the PATH)"
        )
        for contained in (True, False):
            with self.subTest(contained=contained):
                self.assertIn(block, task_prompt('/r', contained=contained, runtimes=block))
                self.assertNotIn('## Runtimes', task_prompt('/r', contained=contained))

    def test_the_runtime_consent_is_not_a_command_to_run(self):
        prompt = task_prompt(
            '/r',
            contained=False,
            approved=['varic-runtimes install python@3.9.21 node@18.20.8', 'docker compose up'],
        )
        self.assertIn('`docker compose up`', prompt)
        self.assertNotIn('varic-runtimes', prompt)
        alone = task_prompt('/r', contained=False, approved=['varic-runtimes install go@1.21.6'])
        self.assertNotIn('asked about these commands', alone)


if __name__ == '__main__':
    unittest.main()


class Run2Treadmill(unittest.TestCase):
    """Run 2 (2026-09-28): 13 cards for probes of its own dev server, and "use the title check
    and finish" acknowledged and not done. What the agent is told about both, and how it talks."""

    def setUp(self):
        isolate_home(self)

    def test_own_server_checks_are_plain_curl_never_wrapped(self):
        self.assertIn('curl -s http://localhost:PORT/', SYSTEM)
        for wrapper in ('bash -c', 'python -c', 'node -e'):
            self.assertIn(wrapper, SYSTEM)
        self.assertRegex(SYSTEM, r'(?i)never\s+wrap\s+a\s+check')

    def test_scratch_files_go_in_the_scratch_folder_not_tmp(self):
        self.assertIn('.varic-scratch/', task_prompt('/w', contained=False))

    def test_finish_is_binding_and_a_no_stands(self):
        self.assertRegex(SYSTEM, r'binding')
        self.assertRegex(SYSTEM, r'FINISH')
        self.assertRegex(SYSTEM, r'said no to\s+stays\s+refused')

    def test_it_talks_to_you_and_writes_the_runbook_for_a_reader(self):
        self.assertRegex(SYSTEM, r'"you"')
        self.assertRegex(SYSTEM, r'never "the person"')


class Run3Verdicts(unittest.TestCase):
    """Run 3: `remix dev` twice rewrote build/ in dev mode, then the production server served
    it, broke, and the verdict blamed the source. A Skip was read as a yes. The database
    question came out in the model's own words, with no placeholder."""

    def setUp(self):
        isolate_home(self)

    def test_one_way_to_run_never_a_dev_build_under_a_production_start(self):
        self.assertIn('ONE way to run it', SYSTEM)
        self.assertIn('dev server', SYSTEM)
        self.assertIn('Never mix', SYSTEM)

    def test_before_blaming_the_code_it_rules_out_what_setup_did(self):
        self.assertIn('rule out what setup itself did', SYSTEM)
        self.assertIn('stale build', SYSTEM)
        self.assertIn('setup broke it', SYSTEM)

    def test_a_failed_check_is_answered_by_ruling_out_setup_first(self):
        from setup_engine import verdict

        said = verdict.complaint(
            {'problems': [], 'end_details': [{'passed': False, 'detail': 'HTTP 500'}]}
        )
        self.assertIn('rule out what setup itself did', said)

    def test_a_skip_is_not_a_yes(self):
        self.assertIn('"Skipped"', SYSTEM)
        self.assertIn('never a yes', SYSTEM)

    def test_the_runbook_never_says_a_person(self):
        self.assertNotIn('from a person', SYSTEM)

    def test_the_laptop_database_question_has_exactly_three_options(self):
        prompt = task_prompt('/r', contained=False)
        for option in (
            '"Use the <Postgres> already running on this Mac"',
            '"Use a connection string I give you"',
            '"Skip it with a placeholder (features using it won\'t work)"',
        ):
            self.assertIn(option, prompt)
        self.assertIn('exactly these options', prompt)
        self.assertIn('recommended', prompt)

    def test_the_laptop_database_is_not_touched_before_the_answer(self):
        self.assertIn('do not connect to it', task_prompt('/r', contained=False))


class DatabaseAndLoginTest(unittest.TestCase):
    """R439 §7: the database facts varic read reach the agent, and a login-first app is proven
    past its login."""

    def setUp(self):
        isolate_home(self)

    def test_the_database_facts_are_in_the_first_prompt(self):
        prompt = task_prompt('/r', contained=False, db='Database facts varic read: postgres')
        self.assertIn('Database facts varic read: postgres', prompt)

    def test_the_projects_saved_environment_is_named_never_shown(self):
        env = {'ZZ_SEARCH_URL': 'zz-canary-value', 'ZZ_QUEUE_URL': 'zz-canary-other'}
        prompt = task_prompt('/r', contained=False, env=env)
        self.assertIn('`ZZ_QUEUE_URL`, `ZZ_SEARCH_URL`', prompt)
        self.assertNotIn('zz-canary', prompt)
        # A container gets them by name, through a compose override.
        self.assertIn('bare NAME with no value', prompt)
        self.assertNotIn('already saved these', task_prompt('/r', contained=False))

    def test_a_server_the_compose_file_does_not_start_is_started_too(self):
        for contained in (False, True):
            prompt = task_prompt('/r', contained=contained)
            self.assertIn('A compose file is not always the whole app', prompt)
            self.assertIn('answers 404 while the backend is up', prompt)

    def test_a_login_first_app_is_checked_past_the_login(self):
        self.assertIn('make_test_login', SYSTEM)
        self.assertIn('"kind": "login_ok"', SYSTEM)

    def test_it_leaves_its_servers_up_for_the_check(self):
        self.assertIn('LEAVE YOUR SERVERS RUNNING', SYSTEM)
