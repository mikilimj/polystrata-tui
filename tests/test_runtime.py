import unittest
from polystrata_tui import runtime

class RuntimeTests(unittest.TestCase):
    def test_external_port_validation(self):
        with self.assertRaises(ValueError):
            runtime.status(port=0)

    def test_cli_private_runtime_and_changed_settings(self):
        import json
        import os
        from pathlib import Path
        import subprocess
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            terminal = home / 'PolyStrata/terminal'
            terminal.mkdir(parents=True)
            (terminal / 'strata-fake.json').write_text(json.dumps({'exe': '/fake', 'args': [], 'port': 45679}))
            (terminal / 'strata.py').write_text('''import json, os, sys
from pathlib import Path
assert "polystrata-tui" in os.environ['STRATA_RUNTIME_DIR']
assert "polystrata-tui" in os.environ['STRATA_PROFILE_DIR']
p = Path(os.environ['STRATA_RUNTIME_DIR']) / 'fake-state'
a = sys.argv[1:]
if a[:2] == ['runtime', 'start']: p.write_text('ready')
if a[:2] == ['runtime', 'stop']: p.unlink(missing_ok=True)
print(json.dumps({'ok': True, 'state': 'ready' if p.exists() else 'stopped', 'api_key': 'SECRET'}))
''')
            env = dict(os.environ, HOME=folder, POLYSTRATA_HOME=str(home / 'PolyStrata'), XDG_STATE_HOME=str(home / 'state'), XDG_CONFIG_HOME=str(home / 'config'))
            def cli(*args):
                result = subprocess.run([sys.executable, '-m', 'polystrata_tui', *args, '--json'], env=env, capture_output=True, text=True)
                self.assertNotIn('SECRET', result.stdout)
                return result.returncode, json.loads(result.stdout)
            self.assertEqual(cli('presets', 'create', 'test', '--model', 'fake')[0], 0)
            self.assertEqual(cli('run', 'test')[0], 0)
            self.assertTrue(cli('run', 'test')[1]['reused'])
            self.assertEqual(cli('presets', 'edit', 'test', '--set', 'port=45680')[0], 0)
            self.assertEqual(cli('run', 'test')[0], 1)
            self.assertEqual(cli('restart', 'test')[0], 0)
            self.assertEqual(cli('stop', 'test')[1]['state'], 'stopped')
            for path in (home / 'state/polystrata-tui/configs').glob('*.json'):
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_external_rejects_unidentified_and_redirected_server(self):
        import http.server
        import threading
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"lifecycle_authority": true}')
            def log_message(self, *args): pass
        with http.server.HTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                with self.assertRaises(RuntimeError):
                    runtime.status(port=server.server_port)
            finally:
                server.shutdown()
                thread.join()
