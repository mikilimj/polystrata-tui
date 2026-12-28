import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class PresetsCLI(unittest.TestCase):
    def test_saved_overrides_follow_current_defaults_without_exposing_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            terminal = root / 'native' / 'terminal'
            terminal.mkdir(parents=True)
            config = terminal / 'strata-demo.json'
            native = {'exe': 'engine', 'args': [], 'port': 8000, 'api_key': 'fixture-secret'}
            config.write_text(json.dumps(native))
            env = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=str(root / 'config'),
                       POLYSTRATA_HOME=str(root / 'native'))

            def cli(*args):
                result = subprocess.run([sys.executable, '-m', 'polystrata_tui', 'presets',
                                         *args, '--json'], env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                self.assertNotIn('fixture-secret', result.stdout)
                return json.loads(result.stdout)

            saved = cli('create', 'daily', '--model', 'demo', '--set', 'context=4096')
            self.assertEqual(saved['overrides'], {'context': 4096})
            self.assertEqual(cli('show', 'daily'), saved)
            effective = cli('show', 'daily', '--effective')
            self.assertEqual(effective['port'], 8000)
            self.assertIn('4096', effective['args'])
            native['port'] = 9000
            config.write_text(json.dumps(native))
            self.assertEqual(cli('show', 'daily', '--effective')['port'], 9000)
            cli('edit', 'daily', '--set', 'context=8192')
            self.assertIn('8192', cli('show', 'daily', '--effective')['args'])
