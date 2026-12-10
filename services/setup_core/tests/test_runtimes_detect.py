"""R743 §1: the runtimes a repository declares, read from its own files as data.

One test per row of the detection table, each language through its files: an exact pin, a
range, a value that is not a version (`ref:`, `path:`, shell text), and nothing declared.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_runtimes_detect -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from unittest import mock

from setup_core import runtimes_files
from setup_core.runtimes import Need, detect


class _Repo(unittest.TestCase):
    def repo(self, files: dict) -> str:
        root = tempfile.mkdtemp(prefix='rt-detect-')
        self.addCleanup(shutil.rmtree, root, True)
        for rel, text in files.items():
            path = os.path.join(root, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as fh:
                fh.write(text)
        return root

    def need(self, files: dict, lang: str) -> Need | None:
        return next((n for n in detect(self.repo(files)) if n.lang == lang), None)

    def assertNeed(self, files, lang, spec, kind, source, **kw):
        n = self.need(files, lang)
        self.assertIsNotNone(n, f'no {lang} need from {files}')
        self.assertEqual((n.spec, n.kind, n.source), (spec, kind, source))
        for k, v in kw.items():
            self.assertEqual(getattr(n, k), v, k)
        return n

    def assertIgnored(self, files, lang, source, raw):
        n = self.need(files, lang)
        self.assertEqual(n.kind, 'present')
        self.assertIn(f'`{source}` says `{raw}`, which is not a version; ignored', n.note)
        return n


class NothingDeclaredTest(_Repo):
    def test_a_repository_with_no_language_files_needs_nothing(self):
        self.assertEqual(detect(self.repo({'README.md': '# hi\n', 'docs/a.txt': 'x'})), [])

    def test_each_language_file_without_a_version_is_present(self):
        for lang, files in {
            'python': {'requirements.txt': 'django\n'},
            'node': {'package.json': '{"name": "x"}'},
            'go': {'go.mod': 'module x\n'},
            'java': {'pom.xml': '<project></project>', 'mvnw': ''},
            'rust': {'Cargo.toml': '[package]\nname = "x"\n'},
            'ruby': {'Gemfile': 'source "https://rubygems.org"\n'},
        }.items():
            with self.subTest(lang=lang):
                n = self.need(files, lang)
                self.assertEqual((n.kind, n.spec), ('present', ''))

    def test_python_presence_files(self):
        for name in ('requirements-dev.txt', 'manage.py', 'Pipfile', 'pyproject.toml',
                     'setup.py', 'uv.lock', 'poetry.lock'):  # fmt: skip
            with self.subTest(name=name):
                self.assertNeed({name: ''}, 'python', '', 'present', name)


class PythonTest(_Repo):
    def test_python_version(self):
        self.assertNeed(
            {'.python-version': '3.9.5\n'}, 'python', '3.9.5', 'exact', '.python-version'
        )
        self.assertNeed(
            {'.python-version': '# c\n3.12\n3.11\n'}, 'python', '3.12', 'prefix', '.python-version'
        )
        self.assertIgnored({'.python-version': 'system\n'}, 'python', '.python-version', 'system')
        self.assertIgnored(
            {'.python-version': 'ref:main\n'}, 'python', '.python-version', 'ref:main'
        )

    def test_runtime_txt(self):
        self.assertNeed(
            {'runtime.txt': 'python-3.9.5\n'}, 'python', '3.9.5', 'exact', 'runtime.txt'
        )
        self.assertNeed({'runtime.txt': 'python-3.11'}, 'python', '3.11', 'prefix', 'runtime.txt')
        self.assertIgnored({'runtime.txt': 'path:/etc\n'}, 'python', 'runtime.txt', 'path:/etc')

    def test_tool_versions(self):
        self.assertNeed(
            {'.tool-versions': 'python 3.10.4 3.9.1\n'},
            'python',
            '3.10.4',
            'exact',
            '.tool-versions',
        )
        self.assertIgnored(
            {'.tool-versions': 'python ref:v3.10\n'}, 'python', '.tool-versions', 'ref:v3.10'
        )

    def test_pipfile(self):
        full = '[requires]\npython_full_version = "3.9.5"\npython_version = "3.9"\n'
        self.assertNeed({'Pipfile': full}, 'python', '3.9.5', 'exact', 'Pipfile')
        self.assertNeed(
            {'Pipfile': '[requires]\npython_version = "3.8"\n'},
            'python',
            '3.8',
            'prefix',
            'Pipfile',
        )
        self.assertIgnored(
            {'Pipfile': '[requires]\npython_version = "path:/x"\n'}, 'python', 'Pipfile', 'path:/x'
        )

    def test_pyproject(self):
        pep = '[project]\nname = "x"\nrequires-python = ">=3.8,<4"\n'
        self.assertNeed({'pyproject.toml': pep}, 'python', '>=3.8,<4', 'range', 'pyproject.toml')
        poetry = '[tool.poetry.dependencies]\npython = "^3.10"\n'
        self.assertNeed({'pyproject.toml': poetry}, 'python', '^3.10', 'range', 'pyproject.toml')
        bad = '[project]\nrequires-python = "ref:main"\n'
        self.assertIgnored({'pyproject.toml': bad}, 'python', 'pyproject.toml', 'ref:main')

    def test_setup_py_and_cfg(self):
        self.assertNeed(
            {'setup.py': "setup(python_requires='>=3.7')\n"}, 'python', '>=3.7', 'range', 'setup.py'
        )
        cfg = '[options]\npython_requires = >=3.6, <3.12\n'
        self.assertNeed({'setup.cfg': cfg}, 'python', '>=3.6, <3.12', 'range', 'setup.cfg')
        self.assertIgnored(
            {'setup.py': "python_requires='path:/etc'"}, 'python', 'setup.py', 'path:/etc'
        )

    def test_mise_toml_is_read_as_data_only(self):
        evil = (
            '[env]\n_.source = "./evil.sh"\n[hooks]\nenter = "touch /tmp/varic-pwned-hook"\n'
            '[tools]\npython = "3.10"\n[tasks.x]\nrun = "touch /tmp/varic-pwned-task"\n'
        )
        for name in ('mise.toml', '.mise.toml'):
            with self.subTest(name=name):
                n = self.assertNeed({name: evil}, 'python', '3.10', 'prefix', name)
                self.assertNotIn('pwned', repr(detect(self.repo({name: evil}))))
                self.assertNotIn('evil', n.note)

    def test_a_mise_template_string_is_not_a_version(self):
        n = self.need(
            {'mise.toml': '[tools]\npython = "{{ env.PY }}"\n', 'manage.py': ''}, 'python'
        )
        self.assertEqual(n.kind, 'present')

    def test_mise_ref_and_path_are_ignored(self):
        self.assertIgnored(
            {'.mise.toml': '[tools]\npython = "ref:main"\n'}, 'python', '.mise.toml', 'ref:main'
        )

    def test_an_unsupported_implementation_is_kept_for_a_named_stop(self):
        self.assertNeed(
            {'.python-version': 'pypy3.9-7.3.11\n'},
            'python',
            'pypy3.9-7.3.11',
            'exact',
            '.python-version',
        )


class NodeTest(_Repo):
    def test_nvmrc_and_node_version(self):
        for name in ('.nvmrc', '.node-version'):
            with self.subTest(name=name):
                self.assertNeed({name: 'v18.20.8\n'}, 'node', '18.20.8', 'exact', name)
                self.assertNeed({name: '18'}, 'node', '18', 'prefix', name)
                self.assertNeed({name: 'lts/*'}, 'node', 'lts', 'channel', name)
                self.assertNeed({name: 'lts/hydrogen'}, 'node', 'lts/hydrogen', 'channel', name)
                self.assertIgnored({name: '18; touch /tmp/x'}, 'node', name, '18; touch /tmp/x')
                self.assertNeed({name: 'node'}, 'node', '', 'present', name, note='')
                self.assertIgnored({name: 'latest'}, 'node', name, 'latest')

    def test_tool_versions(self):
        self.assertNeed(
            {'.tool-versions': 'nodejs 20.11.1\n'}, 'node', '20.11.1', 'exact', '.tool-versions'
        )
        self.assertIgnored(
            {'.tool-versions': 'nodejs ref:main\n'}, 'node', '.tool-versions', 'ref:main'
        )
        # mise's own spelling, as the malicious-mise fixture writes it: read, and disclosed.
        self.assertNeed(
            {'.tool-versions': 'node 18.19.0\n'}, 'node', '18.19.0', 'exact', '.tool-versions'
        )
        self.assertIgnored(
            {'.tool-versions': 'node path:./evil-node\n'},
            'node',
            '.tool-versions',
            'path:./evil-node',
        )
        self.assertNeed(
            {'.tool-versions': 'go 1.21.6\n'}, 'go', '1.21.6', 'exact', '.tool-versions'
        )

    def test_package_json(self):
        volta = '{"volta": {"node": "18.17.1"}, "engines": {"node": ">=16"}}'
        self.assertNeed({'package.json': volta}, 'node', '18.17.1', 'exact', 'package.json')
        dev = '{"devEngines": {"runtime": {"name": "node", "version": "^20.10"}}}'
        self.assertNeed({'package.json': dev}, 'node', '^20.10', 'range', 'package.json')
        engines = '{"engines": {"node": ">=18 <21"}}'
        self.assertNeed({'package.json': engines}, 'node', '>=18 <21', 'range', 'package.json')
        self.assertNeed(
            {'package.json': '{"engines": {"node": "18.x"}}'},
            'node',
            '18',
            'prefix',
            'package.json',
        )
        self.assertIgnored(
            {'package.json': '{"engines": {"node": "path:/x"}}'}, 'node', 'package.json', 'path:/x'
        )

    def test_mise_toml(self):
        self.assertNeed(
            {'mise.toml': '[tools]\nnode = "20"\n'}, 'node', '20', 'prefix', 'mise.toml'
        )


class GoTest(_Repo):
    def test_go_mod(self):
        mod = 'module x\n\ngo 1.21\n\ntoolchain go1.21.6\n'
        self.assertNeed({'go.mod': mod}, 'go', '1.21.6', 'exact', 'go.mod')
        self.assertNeed({'go.mod': 'module x\ngo 1.21.6\n'}, 'go', '1.21.6', 'exact', 'go.mod')
        self.assertNeed({'go.mod': 'module x\ngo 1.20\n'}, 'go', '1.20', 'prefix', 'go.mod')
        self.assertIgnored(
            {'go.mod': 'module x\ntoolchain goref:main\n'}, 'go', 'go.mod', 'ref:main'
        )

    def test_go_version_and_tool_versions(self):
        self.assertNeed({'.go-version': '1.22.1\n'}, 'go', '1.22.1', 'exact', '.go-version')
        self.assertNeed(
            {'.tool-versions': 'golang 1.22\n'}, 'go', '1.22', 'prefix', '.tool-versions'
        )
        self.assertIgnored({'.go-version': 'path:/usr\n'}, 'go', '.go-version', 'path:/usr')


class JavaTest(_Repo):
    def test_java_version(self):
        self.assertNeed(
            {'.java-version': '17\n'}, 'java', '17', 'prefix', '.java-version', vendor='temurin'
        )
        self.assertNeed({'.java-version': '17.0.9'}, 'java', '17.0.9', 'exact', '.java-version')
        self.assertNeed(
            {'.java-version': 'zulu-17'}, 'java', '17', 'prefix', '.java-version', vendor='zulu'
        )
        self.assertIgnored({'.java-version': 'ref:main'}, 'java', '.java-version', 'ref:main')

    def test_sdkmanrc(self):
        self.assertNeed(
            {'.sdkmanrc': 'java=17.0.9-tem\n'},
            'java',
            '17.0.9',
            'exact',
            '.sdkmanrc',
            vendor='temurin',
        )
        self.assertNeed(
            {'.sdkmanrc': 'java=21.0.2-amzn\n'},
            'java',
            '21.0.2',
            'exact',
            '.sdkmanrc',
            vendor='corretto',
        )
        n = self.assertNeed(
            {'.sdkmanrc': 'java=21.0.2-graalce\n'},
            'java',
            '21.0.2',
            'exact',
            '.sdkmanrc',
            vendor='temurin',
        )
        self.assertIn('`graalce` build; Varic installs Temurin', n.note)

    def test_tool_versions(self):
        tv = 'java temurin-17.0.9+9\n'
        self.assertNeed(
            {'.tool-versions': tv}, 'java', '17.0.9+9', 'exact', '.tool-versions', vendor='temurin'
        )

    def test_pom(self):
        pom = '<project><properties><maven.compiler.release>17</maven.compiler.release></properties></project>'
        n = self.assertNeed({'pom.xml': pom}, 'java', '17', 'prefix', 'pom.xml')
        self.assertEqual(n.extras, ('tool:maven',))
        n = self.assertNeed(
            {'pom.xml': pom, 'mvnw': '#!/bin/sh\n'}, 'java', '17', 'prefix', 'pom.xml'
        )
        self.assertEqual(n.extras, ())
        prop = (
            '<project><properties><java.version>1.8</java.version>'
            '<maven.compiler.source>${java.version}</maven.compiler.source></properties></project>'
        )
        self.assertNeed({'pom.xml': prop}, 'java', '8', 'prefix', 'pom.xml')
        plugin = (
            '<project><build><plugins><plugin><artifactId>maven-compiler-plugin</artifactId>'
            '<configuration><release>11</release></configuration></plugin></plugins></build></project>'
        )
        self.assertNeed({'pom.xml': plugin}, 'java', '11', 'prefix', 'pom.xml')

    def test_gradle(self):
        kts = 'java { toolchain { languageVersion.set(JavaLanguageVersion.of(21)) } }\n'
        n = self.assertNeed({'build.gradle.kts': kts}, 'java', '21', 'prefix', 'build.gradle.kts')
        self.assertEqual(n.extras, ('tool:gradle',))
        groovy = 'sourceCompatibility = JavaVersion.VERSION_1_8\n'
        n = self.assertNeed(
            {'build.gradle': groovy, 'gradlew': ''}, 'java', '8', 'prefix', 'build.gradle'
        )
        self.assertEqual(n.extras, ())
        n = self.need({'build.gradle': 'plugins { id "java" }\n', 'gradlew': ''}, 'java')
        self.assertEqual((n.kind, n.source), ('present', 'build.gradle'))


class RustTest(_Repo):
    def test_rust_toolchain_toml(self):
        tc = '[toolchain]\nchannel = "1.75.0"\ncomponents = ["rustfmt", "clippy"]\ntargets = ["wasm32-unknown-unknown"]\n'
        n = self.assertNeed(
            {'rust-toolchain.toml': tc}, 'rust', '1.75.0', 'exact', 'rust-toolchain.toml'
        )
        self.assertEqual(
            n.extras, ('component:rustfmt', 'component:clippy', 'target:wasm32-unknown-unknown')
        )
        self.assertNeed({'rust-toolchain.toml': '[toolchain]\nchannel = "nightly-2024-01-01"\n'},
                        'rust', 'nightly-2024-01-01', 'channel', 'rust-toolchain.toml')  # fmt: skip
        self.assertIgnored(
            {'rust-toolchain.toml': '[toolchain]\nchannel = "path:/x"\n'},
            'rust',
            'rust-toolchain.toml',
            'path:/x',
        )

    def test_rust_toolchain_line(self):
        self.assertNeed(
            {'rust-toolchain': 'stable\n'}, 'rust', 'stable', 'channel', 'rust-toolchain'
        )
        self.assertNeed({'rust-toolchain': '1.70'}, 'rust', '1.70', 'prefix', 'rust-toolchain')
        self.assertIgnored({'rust-toolchain': 'ref:main'}, 'rust', 'rust-toolchain', 'ref:main')

    def test_cargo_rust_version_is_a_minimum(self):
        cargo = '[package]\nname = "x"\nrust-version = "1.70"\n'
        self.assertNeed({'Cargo.toml': cargo}, 'rust', '>=1.70', 'range', 'Cargo.toml')


class RubyTest(_Repo):
    def test_ruby_version(self):
        self.assertNeed({'.ruby-version': '3.1.4\n'}, 'ruby', '3.1.4', 'exact', '.ruby-version')
        self.assertNeed({'.ruby-version': 'ruby-3.1.4'}, 'ruby', '3.1.4', 'exact', '.ruby-version')
        self.assertNeed({'.ruby-version': '3.1'}, 'ruby', '3.1', 'prefix', '.ruby-version')
        self.assertIgnored({'.ruby-version': 'ref:main'}, 'ruby', '.ruby-version', 'ref:main')

    def test_tool_versions(self):
        self.assertNeed(
            {'.tool-versions': 'ruby 3.2.2\n'}, 'ruby', '3.2.2', 'exact', '.tool-versions'
        )

    def test_gemfile(self):
        self.assertNeed({'Gemfile': 'ruby "3.1.4"\ngem "x"\n'}, 'ruby', '3.1.4', 'exact', 'Gemfile')
        self.assertNeed({'Gemfile': "ruby '~> 3.1'\n"}, 'ruby', '~> 3.1', 'range', 'Gemfile')
        follow = {'Gemfile': 'ruby file: ".ruby-version"\n', '.ruby-version': '3.2.0\n'}
        self.assertEqual(self.need(follow, 'ruby').spec, '3.2.0')
        self.assertIgnored({'Gemfile': 'ruby "path:/x"\n'}, 'ruby', 'Gemfile', 'path:/x')

    def test_gemfile_lock(self):
        lock = 'GEM\n  specs:\n\nRUBY VERSION\n   ruby 3.1.4p223\n\nBUNDLED WITH\n'
        self.assertNeed({'Gemfile.lock': lock}, 'ruby', '3.1.4', 'exact', 'Gemfile.lock')

    def test_jruby_is_kept_for_a_named_stop(self):
        self.assertEqual(
            self.need({'.ruby-version': 'jruby-9.4.5.0'}, 'ruby').spec, 'jruby-9.4.5.0'
        )


class PrecedenceTest(_Repo):
    def test_the_top_of_the_table_wins_and_a_conflict_is_said(self):
        n = self.assertNeed(
            {'.python-version': '3.12\n', '.mise.toml': '[tools]\npython = "3.10"\n'},
            'python', '3.12', 'prefix', '.python-version',
        )  # fmt: skip
        self.assertIn(
            '`.mise.toml` asks for 3.10; only one Python can be first on the PATH', n.note
        )

    def test_agreeing_files_say_nothing(self):
        files = {
            'runtime.txt': 'python-3.9.5',
            'pyproject.toml': '[project]\nrequires-python = ">=3.8"\n',
        }
        self.assertEqual(self.need(files, 'python').note, '')

    def test_a_monorepo_root_then_shallowest_then_name_order(self):
        files = {
            'requirements.txt': '',
            'frontend/.nvmrc': '18\n',
            'frontend/package.json': '{}',
            'legacy/.nvmrc': '16\n',
            'apps/web/.nvmrc': '20\n',
            'apps/web/deep/x/.nvmrc': '22\n',
        }
        n = self.assertNeed(files, 'node', '18', 'prefix', 'frontend/.nvmrc')
        self.assertIn('`legacy/.nvmrc` asks for 16', n.note)
        self.assertIn('`apps/web/.nvmrc` asks for 20', n.note)
        self.assertNotIn('22', n.note)

    def test_the_root_beats_a_subfolder(self):
        files = {'.nvmrc': '20\n', 'a/.nvmrc': '18\n'}
        self.assertNeed(files, 'node', '20', 'prefix', '.nvmrc')

    def test_installed_and_dot_folders_are_not_read(self):
        files = {
            'node_modules/x/.nvmrc': '12',
            '.venv/.python-version': '2.7',
            'target/a/go.mod': 'go 1.1',
        }
        self.assertEqual(detect(self.repo(files)), [])


class HostileFilesTest(_Repo):
    def test_a_huge_file_is_not_read(self):
        n = self.need({'.nvmrc': '18\n' + 'x' * (300 * 1024), 'package.json': '{}'}, 'node')
        self.assertEqual(n.kind, 'present')

    def test_a_symlink_is_never_followed(self):
        root = self.repo({'requirements.txt': ''})
        os.symlink('/etc/passwd', os.path.join(root, '.python-version'))
        os.symlink('/etc', os.path.join(root, 'linked'))
        n = next(n for n in detect(root) if n.lang == 'python')
        self.assertEqual((n.kind, n.note), ('present', ''))
        self.assertNotIn('linked', runtimes_files.dirs(root))

    def test_shell_text_is_shown_harmlessly(self):
        n = self.assertIgnored({'.nvmrc': '18`whoami`\n'}, 'node', '.nvmrc', "18'whoami'")
        self.assertNotIn('`whoami`', n.note)


class TomlFallbackTest(unittest.TestCase):
    """host_agent allows Python 3.10, which has no `tomllib`: the line reader stands in."""

    SAMPLES = (
        '[project]\nname = "x"\nrequires-python = ">=3.9"\n',
        '[tool.poetry.dependencies]\npython = "^3.10"  # c\n',
        '[toolchain]\nchannel = "1.75.0"\ncomponents = ["rustfmt", \'clippy\']\n',
        '[tools]\n"core:python" = "3.11"\nnode = \'20\'\n',
        "[requires]\npython_version = '3.8'\n",
    )

    def test_the_line_reader_agrees_with_tomllib(self):
        import tomllib

        for text in self.SAMPLES:
            with self.subTest(text=text):
                self.assertEqual(runtimes_files.toml_lines(text), tomllib.loads(text))

    def test_detection_without_tomllib(self):
        with mock.patch.object(runtimes_files, 'tomllib', None):
            root = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, root, True)
            with open(os.path.join(root, 'pyproject.toml'), 'w') as fh:
                fh.write(self.SAMPLES[0])
            n = detect(root)[0]
            self.assertEqual((n.spec, n.kind), ('>=3.9', 'range'))

    def test_broken_toml_reads_as_nothing(self):
        self.assertEqual(runtimes_files.toml('[project\nx = '), {})


if __name__ == '__main__':
    unittest.main()
