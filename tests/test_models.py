import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class ModelsCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / 'PolyStrata'
        self.terminal = self.home / 'terminal'
        self.terminal.mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(self.root), POLYSTRATA_HOME=str(self.home))

    def cli(self, *args):
        return subprocess.run([sys.executable, '-m', 'polystrata_tui', *args],
                              env=self.env, text=True, capture_output=True)

    def test_list_installed_models_without_starting_native(self):
        (self.terminal / 'strata-demo.json').write_text('{"exe":"engine","args":[]}')
        result = self.cli('models', 'list', '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'models': {'demo': str(self.terminal / 'strata-demo.json')}})

    def fake_native(self, failure=False):
        binary = self.root / 'bin'
        binary.mkdir(exist_ok=True)
        executable = binary / 'polystrata'
        executable.write_text('#!' + sys.executable + '\n' + (
            'import sys\nprint("setup refused", file=sys.stderr)\nsys.exit(9)\n' if failure else
            'import json, os, pathlib, sys\n'
            'args = sys.argv[1:]\n'
            'assert args[:3] == ["--setup", "--yes", "--no-start"]\n'
            'root = pathlib.Path(os.environ["POLYSTRATA_HOME"]) / "terminal"\n'
            '(root / "strata-fixture.json").write_text(json.dumps({"exe":"fixture-engine","args":[]}))\n'
            'print(json.dumps(args))\n'))
        executable.chmod(0o755)
        self.env['PATH'] = str(binary) + os.pathsep + os.environ['PATH']

    def test_install_reuses_gguf_directory_and_never_starts(self):
        self.fake_native()
        folder = self.root / 'my models'
        folder.mkdir()
        (folder / 'fixture.gguf').write_bytes(b'GGUF')
        result = self.cli('--json', 'models', 'install', '--family', 'qwen4',
                          '--model', 'UD-IQ4_XS', '--gguf-dir', str(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(json.loads(data['stdout']), ['--setup', '--yes', '--no-start',
                         '--family', 'qwen4', '--model', 'UD-IQ4_XS', '--gguf-dir', str(folder)])
        self.assertIn('fixture', json.loads(self.cli('models', 'list', '--json').stdout)['models'])

    def test_import_passes_exact_local_file_for_native_header_selection(self):
        self.fake_native()
        source = self.root / 'arbitrary name.gguf'
        source.write_bytes(b'GGUF')
        result = self.cli('models', 'import', str(source), '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(json.loads(result.stdout)['stdout']),
                         ['--setup', '--yes', '--no-start', '--custom-gguf', str(source)])

    def test_failures_are_json_and_nonzero(self):
        self.fake_native(failure=True)
        cases = [('models', 'install', '--family', 'qwen4', '--model', 'bad'),
                 ('models', 'import', str(self.root / 'missing.gguf')),
                 ('models', 'install'), ('unknown',), ('native', 'status')]
        for args in cases:
            with self.subTest(args=args):
                result = self.cli('--json', *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(json.loads(result.stdout)['error'])
        self.assertIn('setup refused', self.cli('--json', *cases[0]).stdout)

    def test_native_preserves_arguments_and_captures_output(self):
        (self.terminal / 'strata.py').write_text(
            'import json, sys\nprint(json.dumps(sys.argv[1:]))\nprint("note", file=sys.stderr)\n')
        result = self.cli('--json', 'native', '--', 'tune', '--help', '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(json.loads(data['stdout']), ['tune', '--help', '--json'])
        self.assertEqual(data['stderr'], 'note\n')

    def test_listing_ignores_other_json_and_rejects_broken_configs(self):
        (self.terminal / 'strata-settings.json').write_text('{"port":8080}')
        self.assertEqual(json.loads(self.cli('--json', 'models', 'list').stdout), {'models': {}})
        (self.terminal / 'strata-broken.json').write_text('{broken')
        result = self.cli('--json', 'models', 'list')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('error', json.loads(result.stdout))

    def test_default_home_and_empty_install_are_read_only(self):
        self.env.pop('POLYSTRATA_HOME')
        result = self.cli('models', 'list', '--json')
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), {'models': {}})
        self.assertFalse((self.home / '.aur-version').exists())

    def test_no_arguments_does_not_launch(self):
        result = self.cli('--json')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('error', json.loads(result.stdout))

    def test_import_directory_and_reject_empty_directory_before_setup(self):
        self.fake_native()
        folder = self.root / 'shards'
        folder.mkdir()
        result = self.cli('--json', 'models', 'import', str(folder))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(self.cli('--json', 'models', 'list').stdout), {'models': {}})
        (folder / 'model-00001-of-00002.gguf').write_bytes(b'GGUF')
        (folder / 'model-00002-of-00002.gguf').write_bytes(b'GGUF')
        result = self.cli('--json', 'models', 'import', str(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(json.loads(result.stdout)['stdout'])[-2:],
                         ['--custom-gguf', str(folder)])

    def test_native_failure_is_a_failed_json_command(self):
        (self.terminal / 'strata.py').write_text(
            'import sys\nprint("port unavailable", file=sys.stderr)\nsys.exit(7)\n')
        result = self.cli('--json', 'native', 'status')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('port unavailable', json.loads(result.stdout)['error'])

    def test_native_interactive_inherits_streams(self):
        import subprocess, sys
        (self.terminal / 'strata.py').write_text('import sys\nprint("answer=" + input())\nprint("note", file=sys.stderr)\n')
        result = subprocess.run([sys.executable, '-m', 'polystrata_tui', 'native', '--', 'tune'], env=self.env, input='hello\n', capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'answer=hello\n')
        self.assertEqual(result.stderr, 'note\n')

    def test_json_foreground_rejected_before_launch(self):
        result = self.cli('--json', 'run', 'missing', '--foreground')
        self.assertEqual(result.returncode, 1)
        self.assertIn('foreground', json.loads(result.stdout)['error'])
