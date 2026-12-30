"""Terminal behavior at the screen and CLI subprocess boundaries."""
import unittest
import unicodedata
from pathlib import Path
from unittest.mock import patch
from polystrata_tui import tui


class Screen:
    def __init__(self, keys, size=(24, 90)):
        self.keys = iter(keys)
        self.size = size
        self.frames = []
        self.lines = []
        self.writes = []
    def getmaxyx(self): return self.size
    def erase(self):
        self.lines = []
        self.writes = []
    def addnstr(self, y, x, text, n, *attrs):
        self.lines.append(text[:n])
        self.writes.append((y, x, text[:n], attrs))
    def refresh(self):
        height, width = self.size
        grid = [[' '] * width for _ in range(height)]
        for y, x, text, _ in self.writes:
            for char in text:
                cells = 0 if unicodedata.combining(char) else 2 if unicodedata.east_asian_width(char) in ('W', 'F') else 1
                if cells:
                    assert 0 <= y < height and 0 <= x < width - cells + 1
                    grid[y][x] = char
                    x += cells
        self.frames.append('\n'.join(''.join(row).rstrip() for row in grid))
    def timeout(self, value): pass
    def get_wch(self):
        key = next(self.keys)
        return chr(key) if isinstance(key, int) and key < 256 else key
    def getch(self):
        import time
        time.sleep(0.002)
        return next(self.keys, ord('q'))


class PanelTests(unittest.TestCase):
    def test_color_highlights_keep_monochrome_cues(self):
        screen = Screen([])
        panel = tui.Panel(screen)
        self.addCleanup(panel.pool.shutdown)
        panel.names = ['daily']
        panel.error, panel.message = True, 'Offline'
        with patch.dict(tui.os.environ, NO_COLOR='1'), patch.object(tui.curses, 'has_colors', return_value=True) as supported:
            panel.enable_colors()
            supported.assert_not_called()
            panel.draw()
            plain = screen.frames[-1]
            tui.os.environ['NO_COLOR'] = ''
            with patch.object(tui.curses, 'use_default_colors'), patch.object(tui.curses, 'init_pair') as init, \
                    patch.object(tui.curses, 'color_pair', side_effect=lambda n: n << 8):
                panel.enable_colors()
                init.assert_any_call(5, tui.curses.COLOR_RED, -1)
        panel.draw()
        self.assertEqual(screen.frames[-1], plain)
        styles = {text: attr for _, _, text, (attr,) in screen.writes}
        self.assertEqual(styles['> daily'], tui.curses.A_REVERSE | 1 << 8)
        self.assertEqual(styles['ERROR: Offline'], tui.curses.A_BOLD | 5 << 8)

    def test_dashboard_frames_and_resize_preserve_selection(self):
        screen = Screen([])
        panel = tui.Panel(screen, command=lambda *args: self.fail('Rendering called the CLI'))
        self.addCleanup(panel.pool.shutdown)
        panel.names = ['daily', 'coding', 'research']
        panel.models = {'demo': '/fake'}
        panel.index = 1
        panel.details = ['state: ready', 'endpoint: http://127.0.0.1:9000', 'model_loaded: True']
        for size, fixture in [((24, 100), 'dashboard-wide.txt'), ((16, 54), 'dashboard-narrow.txt')]:
            screen.size = size
            panel.draw()
            self.assertEqual(screen.frames[-1] + '\n',
                             (Path(__file__).parent / 'fixtures' / fixture).read_text())
            self.assertTrue(any('q quit' in text for _, _, text, _ in screen.writes))
        screen.size = (5, 24)
        panel.draw()
        self.assertIn('Resize', screen.frames[-1])
        screen.size = (24, 100)
        panel.draw()
        self.assertIn('> coding', screen.frames[-1])
        self.assertEqual(panel.index, 1)

    def test_installed_models_empty_state_goes_straight_to_presets(self):
        screen = Screen([], (14, 46))
        panel = tui.Panel(screen)
        self.addCleanup(panel.pool.shutdown)
        panel.models = {'demo': '/fake'}
        panel.draw()
        self.assertIn('Create your first preset', screen.frames[-1])
        self.assertIn('n Create a preset', screen.frames[-1])
        self.assertIn('1 model', screen.frames[-1])
        self.assertIn('q quit', screen.frames[-1])

    def test_preset_list_scrolls_and_external_footer_is_read_only(self):
        screen = Screen([], (14, 90))
        panel = tui.Panel(screen)
        self.addCleanup(panel.pool.shutdown)
        panel.names = [f'preset-{i}' for i in range(40)]
        panel.index = 39
        panel.draw()
        self.assertIn('> preset-39', screen.frames[-1])
        self.assertNotIn('preset-0', screen.frames[-1])
        selected = [write for write in screen.writes if '> preset-39' in write[2]]
        self.assertEqual(selected[0][3], (tui.curses.A_REVERSE,))
        panel.port = 8080
        panel.draw()
        self.assertIn('EXTERNAL :8080 / read-only', screen.frames[-1])
        self.assertIn('o change port  p presets', screen.frames[-1])
        self.assertNotIn('r run', screen.frames[-1])
        self.assertNotIn('> preset-39', screen.frames[-1])
        self.assertIn('v status/metrics', screen.frames[-1])
        self.assertNotIn('logs', screen.frames[-1])
        panel.handle(ord('v'))
        self.assertEqual(panel.view, 'metrics')
        panel.handle(ord('v'))
        self.assertEqual(panel.view, 'status')

    def test_unicode_cell_clipping_and_control_sanitizing(self):
        for text, width, expected in [
            ('中文 demo', 5, '中文…'), ('e\u0301 abc', 3, 'e\u0301 …'),
            ('👨‍💻 dev', 4, '👨‍💻 …'), ('🇮🇶 flag', 4, '🇮🇶 …'),
            ('👍🏽 okay', 4, '👍🏽 …'), ('Hello مرحبا', 11, 'Hello مرحبا'),
            ('مرحبا', 4, 'مرح…'), ('unsafe\x1b[31m', 50, 'unsafe [31m')]:
            with self.subTest(text=text):
                self.assertEqual(tui.fit_text(text, width), expected)
        self.assertEqual(tui.fit_text('prefix 中文', 5, tail=True), '…中文')
        self.assertEqual(tui.fit_text('abc', 0), '')

    def test_prompt_labels_keep_every_character_at_narrow_cell_width(self):
        for label in ('x' * 45, 'Import ' + '中文' * 16 + ' model'):
            with self.subTest(label=label):
                screen = Screen([27], (16, 46))
                panel = tui.Panel(screen)
                self.addCleanup(panel.pool.shutdown)
                self.assertIsNone(panel.prompt(label))
                shown = [text for y, _, text, attrs in screen.writes
                         if y >= 11 and attrs == (tui.curses.A_BOLD,)]
                self.assertEqual(''.join(''.join(shown).split()), ''.join(label.split()))
                self.assertNotIn('…', ''.join(shown))

    def test_wide_prompt_input_is_clipped_once_without_padding(self):
        for width in (46, 90):
            with self.subTest(width=width):
                value = '中' * (width // 2)
                screen = Screen([*value, 10], (16, width))
                panel = tui.Panel(screen)
                self.addCleanup(panel.pool.shutdown)
                self.assertEqual(panel.prompt('Local GGUF path'), value)
                inputs = [text for y, _, text, attrs in screen.writes
                          if y == 14 and attrs == (tui.curses.A_REVERSE,)]
                self.assertEqual(inputs, ['> ' + tui.fit_text(value, width - 4, tail=True)])

    def test_numeric_readouts_show_units_and_wrap_at_minimum_width(self):
        screen = Screen([], (14, 46))
        panel = tui.Panel(screen)
        self.addCleanup(panel.pool.shutdown)
        panel.details = tui.readable({
            'last_timings': {'predicted_per_token_ms': 4.25},
            'hardware': {'gpu_mem_total': 16_000_000_000, 'gpu_temp': 65, 'gpu_power': 72.5,
                         'cpu': 0, 'disk_read_mb': 8, 'swap_used': None},
            'live': {'generated': 1024, 'tok_s': 24.5, 'elapsed_s': 10},
            'port': 8080, 'generation_ready': True,
        })
        self.assertEqual(panel.details, [
            'last_timings: predicted_per_token_ms: 4.25 ms/token',
            'hardware: gpu_mem_total: 16 GB', 'hardware: gpu_temp: 65 °C',
            'hardware: gpu_power: 72.5 W', 'hardware: cpu: 0 %',
            'hardware: disk_read_mb: 8 MiB/s', 'hardware: swap_used: None',
            'live: generated: 1,024 tokens', 'live: tok_s: 24.5 tokens/s',
            'live: elapsed_s: 10 s', 'port: 8080', 'generation_ready: True',
        ])
        panel.draw()
        self.assertIn('ms/token', screen.frames[-1])

    def test_narrow_prompt_scroll_has_no_gaps_and_unicode_edits(self):
        screen = Screen([tui.curses.KEY_NPAGE, tui.curses.KEY_NPAGE,
                         'ż', 'ó', tui.curses.KEY_LEFT, tui.curses.KEY_BACKSPACE,
                         'ł', 10], (16, 54))
        panel = tui.Panel(screen)
        self.addCleanup(panel.pool.shutdown)
        panel.details = [f'Setting {i}' for i in range(12)]
        self.assertEqual(panel.prompt('Setting key'), 'żł')
        shown = '\n'.join(screen.frames)
        for i in range(9):
            self.assertIn(f'Setting {i}', shown)
        panel.draw()
        self.assertIn('d Download', screen.frames[-1])
        self.assertIn('v view', screen.frames[-1])

    def test_navigation_resets_scroll_and_small_screen_blocks_actions(self):
        screen = Screen([], (16, 54))
        calls = []
        panel = tui.Panel(screen, command=lambda *args: calls.append(args) or ({'models': {}} if args[0] == 'models' else []))
        self.addCleanup(panel.pool.shutdown)
        panel.names = ['one', 'two']
        for key in (tui.curses.KEY_DOWN, ord('?'), ord('v'), ord('p')):
            panel.offset = 99
            panel.handle(key)
            self.assertEqual(panel.offset, 0)
        screen.size = (8, 30)
        panel.message = 'Existing result'
        panel.error = True
        panel.handle(ord('r'))
        panel.draw()
        self.assertEqual(panel.message, 'Existing result')
        self.assertTrue(panel.error)
        self.assertIn('Existing result', screen.frames[-1])
        self.assertFalse(any(args[0] in ('run', 'stop', 'restart') for args in calls))

    def test_fresh_install_explains_explicit_launch(self):
        screen = Screen([ord('q')])
        def cli(*args):
            return {'models': {}} if args[0] == 'models' else []
        self.assertEqual(tui.Panel(screen, command=cli).run(), 0)
        self.assertIn('Import', screen.frames[0])
        self.assertIn('never starts', screen.frames[0])

    def test_small_terminal_can_quit(self):
        screen = Screen([ord('q')], (5, 24))
        cli = lambda *a: {'models': {}} if a[0] == 'models' else []
        self.assertEqual(tui.Panel(screen, command=cli).run(), 0)
        self.assertIn('Resize', screen.frames[0])

    def test_external_port_blocks_lifecycle_and_shows_error(self):
        keys = [ord('o'), *map(ord, '8080'), 10, ord('r'), ord('q')]
        screen = Screen(keys)
        calls = []
        def cli(*args):
            calls.append(args)
            if args[0] == 'models': return {'models': {}}
            if args[0] == 'presets': return []
            return {'state': 'ready', 'port': 8080}
        self.assertEqual(tui.Panel(screen, command=cli).run(), 0)
        self.assertTrue(any('External servers are read-only' in f for f in screen.frames))
        self.assertFalse(any(c[0] in ('run', 'stop', 'restart') for c in calls))

    def test_create_and_edit_use_real_cli_validation_without_launch(self):
        import tempfile
        import os
        import json
        from pathlib import Path
        with tempfile.TemporaryDirectory() as root:
            terminal = Path(root) / 'native' / 'terminal'
            terminal.mkdir(parents=True)
            (terminal / 'strata-demo.json').write_text(json.dumps({
                'exe': '/fake/engine', 'args': ['--max-context', '4096'], 'port': 9000}))
            env = {'POLYSTRATA_HOME': str(Path(root) / 'native'), 'XDG_CONFIG_HOME': str(Path(root) / 'config'), 'HOME': root, 'XDG_STATE_HOME': str(Path(root) / 'state')}
            # Create preset; invalid edit must remain visible and preserve inheritance.
            keys = [ord('n'), *map(ord, 'demo'), 10, *map(ord, 'daily'), 10,
                    ord('e'), ord('/'), *map(ord, 'port'), 10,
                    10, 21, *map(ord, '99999'), 10, 27, ord('q')]
            screen = Screen(keys)
            with patch.dict(os.environ, env):
                self.assertEqual(tui.Panel(screen).run(), 0)
                data = tui.command('presets', 'show', 'daily')
            self.assertEqual(data['model'], 'demo')
            self.assertEqual(data['overrides'], {})
            self.assertTrue(any('invalid value for port' in f for f in screen.frames))

    def test_settings_grid_shows_model_values_and_restores_inheritance(self):
        import tempfile
        import os
        import json
        with tempfile.TemporaryDirectory() as root:
            terminal = Path(root) / 'terminal'
            terminal.mkdir()
            (terminal / 'strata-demo.json').write_text(json.dumps({
                'exe': '/fake', 'args': ['--ctx', '4096'], 'user_args': ['--max-context=8192',
                '--vram-reserve-mib', '256', '--api-key', 'SECRET'], 'port': 9000,
                'sampling': {'temperature': 0.7}}))
            env = {'POLYSTRATA_HOME': root, 'XDG_CONFIG_HOME': root, 'HOME': root}
            with patch.dict(os.environ, env):
                tui.command('presets', 'create', 'daily', '--model', 'demo', '--set', 'port=9100')
                screen = Screen([ord('e'), tui.curses.KEY_DOWN, ord('/'), *map(ord, 'port'), 10,
                                 tui.curses.KEY_DC, 27, ord('q')])
                self.assertEqual(tui.Panel(screen).run(), 0)
                self.assertEqual(tui.command('presets', 'show', 'daily')['overrides'], {})
                wide = '\n'.join(screen.frames)
                rows = [line.split() for line in wide.splitlines()]
                self.assertIn(['Setting', 'Value'], rows)
                self.assertIn(['host', '127.0.0.1'], rows)
                self.assertIn(['lazy_load', 'False'], rows)
                self.assertIn(['kv', 'Engine', 'default'], rows)
                self.assertIn(['engine_silence_s', '300', 's'], rows)
                self.assertIn('8,192 tokens', wide)
                self.assertIn(['>', 'port', '9100', '*'], [line.split() for line in wide.splitlines()])
                self.assertIn(['>', 'port', '9000'], [line.split() for line in wide.splitlines()])
                self.assertIn('0.7', wide)
                narrow = Screen([ord('a'), ord('/'), *map(ord, 'vram_reserve_mib'), 10,
                                 10, 21, *map(ord, '512'), 10, 27, ord('q')], (14, 46))
                self.assertEqual(tui.Panel(narrow).run(), 0)
                self.assertEqual(tui.command('presets', 'show', 'daily')['overrides'], {'vram_reserve_mib': 512})
                shown = '\n'.join(narrow.frames)
                rows = [line.split() for line in shown.splitlines()]
                self.assertIn(['>', 'vram_reserve_mib', '256', 'MiB'], rows)
                self.assertIn(['>', 'vram_reserve_mib', '512', 'MiB', '*'], rows)
                self.assertNotIn('SECRET', wide + shown)

    def test_advanced_raw_flags_and_reset_round_trip(self):
        import tempfile
        import os
        import json
        from pathlib import Path
        with tempfile.TemporaryDirectory() as root:
            terminal = Path(root) / 'terminal'
            terminal.mkdir()
            (terminal / 'strata-demo.json').write_text(json.dumps({'exe': '/fake', 'args': []}))
            with patch.dict(os.environ, {'POLYSTRATA_HOME': root, 'XDG_CONFIG_HOME': root, 'HOME': root, 'XDG_STATE_HOME': str(Path(root) / 'state')}):
                tui.command('presets', 'create', 'daily', '--model', 'demo')
                keys = [ord('a'), ord('/'), *map(ord, 'raw'), 10, 10,
                        *map(ord, '--threads 4'), 10, 27, ord('q')]
                self.assertEqual(tui.Panel(Screen(keys)).run(), 0)
                self.assertEqual(tui.command('presets', 'show', 'daily')['raw_flags'], ['--threads', '4'])
                keys = [ord('a'), ord('/'), *map(ord, 'raw'), 10, 10, 21, 10, 27, ord('q')]
                self.assertEqual(tui.Panel(Screen(keys)).run(), 0)
                self.assertEqual(tui.command('presets', 'show', 'daily')['raw_flags'], [])

    def test_nonterminal_entry_returns_actionable_error(self):
        import io
        with patch('sys.stdin', io.StringIO()), patch('sys.stderr', new_callable=io.StringIO) as error:
            self.assertEqual(tui.main(), 1)
        self.assertIn('requires a TTY', error.getvalue())

    def test_action_bindings_submit_after_required_input(self):
        cases = [
            ('r', [], ['run', 'daily'], False),
            ('s', [], ['stop', 'daily'], False),
            ('R', [], ['restart', 'daily'], False),
            ('i', [*'/tmp/model.gguf', 10], ['models', 'import', '/tmp/model.gguf'], True),
            ('d', [*'qwen4', 10, *'demo', 10], ['models', 'install', '--family', 'qwen4', '--model', 'demo'], True),
            ('x', [*'bench --help', 10], ['native', '--', 'bench', '--help'], False),
        ]
        for key, inputs, args, setup in cases:
            with self.subTest(key=key):
                panel = tui.Panel(Screen(inputs))
                self.addCleanup(panel.pool.shutdown)
                panel.names = ['daily']
                with patch.object(panel, 'submit') as submit:
                    panel.handle(ord(key))
                    if setup:
                        submit.assert_called_once_with(args, setup=True)
                    else:
                        submit.assert_called_once_with(args)

    def test_slow_background_refresh_does_not_block_restart(self):
        import threading
        release = threading.Event()
        calls = []
        def cli(*args):
            calls.append(args)
            if args[0] == 'models': return {'models': {'demo': '/fake'}}
            if args[0] == 'presets': return [{'name': 'daily'}]
            if args[0] == 'status':
                release.wait(2)
                return {'state': 'OLD STATUS'}
            if args[0] == 'restart':
                release.set()
                return {'state': 'RESTARTED'}
        screen = Screen([-1, ord('R'), -1, -1, ord('q')])
        try:
            self.assertEqual(tui.Panel(screen, command=cli).run(), 0)
            self.assertIn(('restart', 'daily'), calls)
            self.assertFalse(any('OLD STATUS' in frame for frame in screen.frames))
        finally:
            release.set()

    def test_monitor_recovers_after_failure_without_tight_retry(self):
        calls = []
        def cli(*args):
            if args[0] == 'models': return {'models': {}}
            if args[0] == 'presets': return [{'name': 'daily'}]
            calls.append(args)
            if len(calls) == 1: raise RuntimeError('temporary failure')
            return {'state': 'RECOVERED'}
        screen = Screen([-1] * 30 + [ord('q')])
        ticks = iter(range(1000))
        with patch('polystrata_tui.tui.time.monotonic', side_effect=lambda: next(ticks)):
            self.assertEqual(tui.Panel(screen, command=cli).run(), 0)
        self.assertTrue(any('temporary failure' in frame for frame in screen.frames))
        self.assertTrue(any('RECOVERED' in frame for frame in screen.frames))
        self.assertLess(len(calls), 20)
