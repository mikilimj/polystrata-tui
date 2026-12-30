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
        import http.server
        import threading
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b'{"service":"strata","loaded":true}')
            def log_message(self, *args): pass
        server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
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
print(json.dumps({'ok': True, 'state': 'ready' if p.exists() else 'stopped', 'api_url': 'http://127.0.0.1:45679', 'generation_ready': True, 'readiness_state': 'generation_ready', 'api_key': 'SECRET'}))
''')
            script = terminal / 'strata.py'
            script.write_text(script.read_text().replace('http://127.0.0.1:45679', f'http://127.0.0.1:{server.server_port}'))
            env = dict(os.environ, HOME=folder, POLYSTRATA_HOME=str(home / 'PolyStrata'), XDG_STATE_HOME=str(home / 'state'), XDG_CONFIG_HOME=str(home / 'config'))
            def cli(*args):
                result = subprocess.run([sys.executable, '-m', 'polystrata_tui', *args, '--json'], env=env, capture_output=True, text=True)
                self.assertNotIn('SECRET', result.stdout)
                return result.returncode, json.loads(result.stdout)
            self.assertEqual(cli('presets', 'create', 'test', '--model', 'fake')[0], 0)
            self.assertEqual(cli('run', 'test')[0], 0)
            self.assertTrue(cli('run', 'test')[1]['reused'])
            self.assertEqual(cli('status', 'missing')[0], 1)
            self.assertEqual(cli('run', 'test', '--foreground')[0], 1)
            self.assertEqual(cli('presets', 'edit', 'test', '--set', 'port=45680')[0], 0)
            self.assertEqual(cli('run', 'test')[0], 1)
            self.assertEqual(cli('restart', 'test')[0], 0)
            self.assertEqual(cli('stop', 'test')[1]['state'], 'stopped')
            script = terminal / 'strata.py'
            script.write_text(script.read_text().replace("'generation_ready': True", "'generation_ready': False"))
            self.assertEqual(cli('run', 'test')[0], 1)
            self.assertEqual(cli('run', 'test')[0], 1)
            self.assertEqual(cli('stop', 'test')[0], 0)
            config = terminal / 'strata-fake.json'
            config.write_text(json.dumps({'exe': '/fake', 'args': [], 'port': 'bad'}))
            self.assertEqual(cli('presets', 'create', 'bad', '--model', 'fake')[0], 1)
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

    def test_cli_managed_metrics_credentials_stay_private(self):
        import http.server
        import json
        import os
        from pathlib import Path
        import subprocess
        import sys
        import tempfile
        import threading
        requests = []
        redirect = False
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                auth = self.headers.get('Authorization')
                requests.append((self.path, auth))
                if redirect:
                    self.send_response(302)
                    self.send_header('Location', '/credential-target')
                    self.end_headers()
                    return
                self.send_response(200 if auth == 'Bearer PRIVATE' else 401)
                self.end_headers()
                self.wfile.write(b'{"service":"strata","loaded":true,"max_context":8192,"uptime_s":12,'
                                 b'"totals":{"completed":7},"hardware":{"gpu_mem_total":16000000000,'
                                 b'"gpu_power_limit":300,"disk_read_mb":8,"unknown":123},'
                                 b'"last_timings":{"predicted_per_token_ms":4.25}}')
            def log_message(self, *args): pass
        with http.server.HTTPServer(('127.0.0.1', 0), Handler) as server, tempfile.TemporaryDirectory() as folder:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            self.addCleanup(thread.join)
            self.addCleanup(server.shutdown)
            home = Path(folder)
            terminal = home / 'PolyStrata/terminal'
            terminal.mkdir(parents=True)
            script = terminal / 'strata.py'
            script.write_text('import json\nprint(json.dumps(' + repr({'ok': True, 'state': 'ready', 'api_url': f'http://127.0.0.1:{server.server_port}'}) + '))')
            configs = home / 'state/polystrata-tui/configs'
            configs.mkdir(parents=True, mode=0o700)
            configs.parent.chmod(0o700)
            config = configs / (runtime._name('test') + '.json')
            env = dict(os.environ, HOME=folder, POLYSTRATA_HOME=str(home / 'PolyStrata'), XDG_STATE_HOME=str(home / 'state'), STRATA_API_KEY='', http_proxy='http://127.0.0.1:1', HTTP_PROXY='http://127.0.0.1:1', NO_PROXY='', no_proxy='')
            def cli(*args):
                result = subprocess.run([sys.executable, '-m', 'polystrata_tui', 'metrics', *args, '--json'], env=env, capture_output=True, text=True)
                self.assertNotIn('PRIVATE', result.stdout + result.stderr)
                return result
            for key in (' PRIVATE ,second', ['PRIVATE', 'second']):
                config.write_text(json.dumps({'api_key': key}))
                result = cli('test')
                self.assertEqual(result.returncode, 0, result.stdout)
                data = json.loads(result.stdout)
                self.assertEqual(data['totals']['completed'], 7)
                self.assertEqual(data['hardware'], {'gpu_mem_total': 16_000_000_000,
                                                   'gpu_power_limit': 300, 'disk_read_mb': 8})
                self.assertEqual(data['last_timings']['predicted_per_token_ms'], 4.25)
                self.assertEqual(data['max_context'], 8192)
                self.assertEqual(data['uptime_s'], 12)
            env['STRATA_API_KEY'] = 'PRIVATE,second'
            config.write_text('{"api_key":"wrong"}')
            self.assertEqual(cli('test').returncode, 0)
            requests.clear()
            self.assertEqual(cli('--port', str(server.server_port)).returncode, 1)
            self.assertEqual(requests, [('/v1/status', None)])
            env['STRATA_API_KEY'] = 'none'
            requests.clear()
            self.assertEqual(cli('test').returncode, 1)
            self.assertEqual(requests, [('/v1/status', None)])
            env['STRATA_API_KEY'] = 'PRIVATE'
            redirect = True
            requests.clear()
            self.assertEqual(cli('test').returncode, 1)
            self.assertEqual(requests, [('/v1/status', 'Bearer PRIVATE')])
            for url in ('http://192.0.2.1:1234', 'http://PRIVATE@127.0.0.1:1234', 'http://127.0.0.1:1234/path'):
                script.write_text('import json\nprint(json.dumps(' + repr({'ok': True, 'state': 'ready', 'api_url': url}) + '))')
                requests.clear()
                self.assertEqual(cli('test').returncode, 1)
                self.assertEqual(requests, [])
