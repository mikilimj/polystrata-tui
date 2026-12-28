"""Terminal behavior at the screen and CLI subprocess boundaries."""
import unittest
from unittest.mock import patch
from polystrata_tui import tui


class Screen:
    def __init__(self, keys, size=(24, 90)):
        self.keys = iter(keys)
        self.size = size
        self.frames = []
        self.lines = []
    def getmaxyx(self): return self.size
    def erase(self): self.lines = []
    def addnstr(self, y, x, text, n, *attrs): self.lines.append(text[:n])
    def refresh(self): self.frames.append('\n'.join(self.lines))
    def timeout(self, value): pass
    def get_wch(self):
        key = next(self.keys)
        return chr(key) if isinstance(key, int) and key < 256 else key
    def getch(self):
        import time
        time.sleep(0.002)
        return next(self.keys, ord('q'))


class PanelTests(unittest.TestCase):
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
        self.assertIn('v metrics', screen.frames[-1])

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
                    ord('e'), *map(ord, 'port'), 10, *map(ord, '99999'), 10, ord('q')]
            screen = Screen(keys)
            with patch.dict(os.environ, env):
                self.assertEqual(tui.Panel(screen).run(), 0)
                data = tui.command('presets', 'show', 'daily')
            self.assertEqual(data['model'], 'demo')
            self.assertEqual(data['overrides'], {})
            self.assertTrue(any('invalid value for port' in f for f in screen.frames))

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
                keys = [ord('a'), *map(ord, 'raw'), 10, *map(ord, 'raw_flags'), 10,
                        *map(ord, '--threads 4'), 10, ord('q')]
                self.assertEqual(tui.Panel(Screen(keys)).run(), 0)
                self.assertEqual(tui.command('presets', 'show', 'daily')['raw_flags'], ['--threads', '4'])
                keys = [ord('a'), *map(ord, 'raw'), 10, *map(ord, 'raw_flags'), 10, 10, ord('q')]
                self.assertEqual(tui.Panel(Screen(keys)).run(), 0)
                self.assertEqual(tui.command('presets', 'show', 'daily')['raw_flags'], [])

    def test_nonterminal_entry_returns_actionable_error(self):
        import io
        with patch('sys.stdin', io.StringIO()), patch('sys.stderr', new_callable=io.StringIO) as error:
            self.assertEqual(tui.main(), 1)
        self.assertIn('requires a TTY', error.getvalue())

    def test_lifecycle_requires_explicit_confirmation(self):
        screen = Screen([ord('r'), 27, ord('R'), *map(ord, 'yes'), 10, ord('q')])
        calls = []
        def cli(*args):
            calls.append(args)
            if args[0] == 'models': return {'models': {'demo': '/fake'}}
            if args[0] == 'presets': return [{'name': 'daily'}]
            return {'state': 'ready'}
        self.assertEqual(tui.Panel(screen, command=cli).run(), 0)
        self.assertNotIn(('run', 'daily'), calls)
        self.assertIn(('restart', 'daily'), calls)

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
        screen = Screen([-1, ord('R'), *map(ord, 'yes'), 10, -1, -1, ord('q')])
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
