"""Keyboard terminal panel. All writes and runtime actions use the shared CLI."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import curses
import json
import shlex
import subprocess
import sys
import time
import textwrap

from . import presets


def command(*args):
    result = subprocess.run([sys.executable, '-m', 'polystrata_tui', '--json', *args],
                            capture_output=True, text=True, stdin=subprocess.DEVNULL)
    try:
        data = json.loads(result.stdout)
    except ValueError:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or 'Command returned no result')
    if result.returncode:
        raise RuntimeError(data.get('error', str(data)) if isinstance(data, dict) else str(data))
    return data


def readable(value, prefix=''):
    """Compact labeled readouts, including runtime fields added by newer engines."""
    lines = []
    if isinstance(value, dict):
        for key, item in value.items():
            lines.extend(readable(item, f'{prefix}{key}: '))
    elif isinstance(value, list):
        for item in value:
            lines.extend(readable(item, prefix))
    else:
        for line in str(value).splitlines() or ['—']:
            lines.append(prefix + line)
    return lines


class Panel:
    def __init__(self, screen, command=command):
        self.screen, self.command = screen, command
        self.names, self.models = [], {}
        self.index = 0
        self.port = None
        self.view = 'status'
        self.details = []
        self.message = 'Ready'
        self.error = False
        self.offset = 0
        self.prompt_rows = 0
        self.future = None
        self.next_refresh = 0
        self.pool = ThreadPoolExecutor(max_workers=2)

    def call(self, *args):
        return self.command(*args)

    def reload(self):
        self.models = self.call('models', 'list')['models']
        self.names = [p['name'] for p in self.call('presets', 'list')]
        self.index = min(self.index, max(0, len(self.names) - 1))

    def selected(self):
        if not self.names:
            raise ValueError('Create a preset first (n), or monitor an external port (o).')
        return self.names[self.index]

    def target(self):
        return ('--port', str(self.port)) if self.port else (self.selected(),)

    def line(self, row, text, attr=0):
        height, width = self.screen.getmaxyx()
        if 0 <= row < height and width > 1:
            # Native logs and names must never inject terminal controls.
            text = ''.join(c if c.isprintable() else ' ' for c in str(text))
            try:
                self.screen.addnstr(row, 0, text, width - 1, attr)
            except curses.error:
                pass

    def usable(self):
        height, width = self.screen.getmaxyx()
        return height >= 14 and width >= 46

    def page_size(self):
        return max(1, self.screen.getmaxyx()[0] - 11 - self.prompt_rows)

    def scroll(self, key):
        self.offset = max(0, min(max(0, len(self.details) - self.page_size()),
                                self.offset + (self.page_size() if key == curses.KEY_NPAGE else -self.page_size())))

    def draw(self):
        self.screen.erase()
        height, width = self.screen.getmaxyx()
        self.line(0, ' POLYSTRATA  /  Terminal control panel', curses.A_BOLD)
        if not self.usable():
            self.line(1, 'Resize to 46 x 14; q quits.')
            self.line(2, self.message)
            self.screen.refresh()
            return
        if width < 76:
            self.line(1, '↑↓/jk select  n new  e edit  a advanced')
            self.line(2, 'i Import  d Download  v metrics/logs/status')
            self.line(3, 'r/s/R run/stop/restart o port p presets x native')
            self.line(4, 'PgUp/PgDn scroll  ? help  q quit')
        else:
            self.line(1, '↑↓ select  n preset  e settings  a advanced  i Import  d Download')
            self.line(2, 'r run  s stop  R restart  o port  p presets  v status/metrics/logs')
            self.line(3, 'x native commands  PgUp/PgDn scroll  ? help  q quit')
        if self.port:
            self.line(5, f'EXTERNAL :{self.port}  • read-only monitoring', curses.A_REVERSE)
        elif self.names:
            self.line(5, f'PRESET {self.index + 1}/{len(self.names)}  ▸ {self.selected()}', curses.A_REVERSE)
        else:
            self.line(5, 'WELCOME • i Import local GGUF / d Download supported model', curses.A_BOLD)
        self.line(6, f'{len(self.models)} installed models • setup never starts a server • n creates a preset')
        self.line(7, self.view.upper() + ('  [working…]' if self.future else '  [refresh every 3s]'), curses.A_BOLD)
        for row, text in enumerate(self.details[self.offset:self.offset + self.page_size()], 8):
            self.line(row, text)
        self.line(height - 2, ('ERROR: ' if self.error else '') + self.message,
                  curses.A_BOLD if self.error else 0)
        self.line(height - 1, 'Inherited settings follow model setup; overrides apply on explicit restart.')
        self.screen.refresh()

    def prompt(self, label):
        value = ''
        self.screen.timeout(-1)
        self.offset = 0
        try:
            while True:
                height, width = self.screen.getmaxyx()
                rows = textwrap.wrap(label, max(1, width - 1))[-max(1, height - 3):]
                self.prompt_rows = len(rows)
                self.draw()
                if not self.usable():
                    key = self.screen.get_wch()
                    if key in (27, '\x1b'):
                        return None
                    continue
                for row, text in enumerate(rows, height - 2 - len(rows)):
                    self.line(row, text.ljust(width - 1))
                self.line(height - 2, ('> ' + value[-max(1, width - 4):]).ljust(width - 1))
                self.screen.refresh()
                key = self.screen.get_wch()
                if isinstance(key, str) and key in ('\n', '\r', '\x1b', '\x08', '\x7f'):
                    key = ord(key)
                if key in (curses.KEY_NPAGE, curses.KEY_PPAGE):
                    self.scroll(key)
                    self.draw()
                    continue
                if key == 27:
                    return None
                if key in (10, 13):
                    return value
                if key in (8, 127, curses.KEY_BACKSPACE):
                    value = value[:-1]
                elif isinstance(key, str) and key.isprintable():
                    value += key
        finally:
            self.prompt_rows = 0
            self.screen.timeout(100)

    def confirm(self, label):
        return (self.prompt(label + ' [type yes; Esc cancels]') or '').lower() == 'yes'

    def submit(self, args, setup=False, monitor=False):
        if self.future:
            if self.monitor_pending and not monitor:
                self.future.cancel()  # A read-only poll must not block an explicit action.
            else:
                raise ValueError('Wait for the current operation to finish.')
        if not monitor:
            self.message = 'Working: ' + shlex.join(args)
        self.request_message = self.message
        self.future = self.pool.submit(self.call, *args)
        self.setup_pending = setup
        self.monitor_pending = monitor
        self.request_target = (self.port, self.names[self.index] if self.names else None, self.view)

    def create(self):
        self.offset = 0
        self.details = ['Installed models:'] + list(self.models)
        self.draw()
        model = self.prompt('Installed model ID')
        if not model:
            return
        name = self.prompt('New preset name')
        if name:
            self.call('presets', 'create', name, '--model', model)
            self.reload()
            self.index = self.names.index(name)
            self.port = None
            self.message = 'Preset saved with inherited settings. Press r explicitly to launch.'

    def editor(self, advanced=False):
        name = self.selected()
        query = self.prompt('Search advanced settings (blank lists all)') if advanced else ''
        if query is None:
            return
        items = [s for s in presets.settings(query) if (s['group'] == 'advanced') == advanced]
        if advanced:
            items.sort(key=lambda s: s['key'] != 'raw_flags')
        data = self.call('presets', 'show', name)
        self.offset = 0
        self.details = ['Settings: type any matching key; PgUp/PgDn scroll; Esc cancels.']
        for item in items:
            key = item['key']
            value = data['raw_flags'] if key == 'raw_flags' else data['overrides'].get(key, '(inherited from installed model)')
            self.details.append(f"{key} [{item['type']}] = {value}")
        self.draw()
        key = self.prompt('Setting key')
        if not key:
            return
        if key not in [s['key'] for s in items]:
            raise ValueError('Choose a listed setting; use a advanced search for other settings.')
        spec = next(s for s in items if s['key'] == key)
        value = self.prompt(f"{key} {spec['constraints']} (blank resets inheritance)")
        if value is None:
            return
        args = ['presets', 'edit', name]
        if not value:
            args += ['--reset', key]
        elif key == 'raw_flags':
            args += ['--raw-flags=' + value]
        else:
            args += ['--set', key + '=' + value]
        self.call(*args)
        self.message = 'Saved. Inherited defaults remain live; restart explicitly to apply to a running instance.'
        self.next_refresh = 0

    def handle(self, key):
        if not self.usable():
            return
        self.error = False
        if key in (curses.KEY_UP, ord('k'), curses.KEY_DOWN, ord('j')):
            step = -1 if key in (curses.KEY_UP, ord('k')) else 1
            self.index = (self.index + step) % max(1, len(self.names))
            self.port, self.details, self.offset = None, [], 0
            self.next_refresh = 0
        elif key in (curses.KEY_NPAGE, curses.KEY_PPAGE):
            self.scroll(key)
        elif key == ord('n'):
            self.create()
        elif key in (ord('e'), ord('a')):
            self.editor(key == ord('a'))
        elif key in (ord('i'), ord('d')):
            if key == ord('i'):
                path = self.prompt('Local GGUF file or shard directory')
                args = ['models', 'import', path] if path else None
            else:
                family = self.prompt('Family (example: qwen4; download may be tens of GB)')
                model = self.prompt('Model ID (example: UD-IQ4_XS)') if family else None
                args = ['models', 'install', '--family', family, '--model', model] if model else None
            if args and self.confirm('Prepare model without starting server'):
                self.submit(args, setup=True)
        elif key in (ord('r'), ord('s'), ord('R')):
            if self.port:
                raise ValueError('External servers are read-only; use their original launcher.')
            action = {ord('r'): 'run', ord('s'): 'stop', ord('R'): 'restart'}[key]
            name = self.selected()
            if self.confirm(f'{action} {name}'):
                self.submit([action, name])
        elif key == ord('o'):
            value = self.prompt('External server port (read-only)')
            if value:
                port = int(value)
                if not 1 <= port <= 65535:
                    raise ValueError('Port must be 1–65535')
                self.port, self.view, self.details, self.offset = port, 'status', [], 0
                self.next_refresh = 0
        elif key == ord('p'):
            self.offset, self.details = 0, []
            self.port = None
            self.reload()
            self.next_refresh = 0
        elif key == ord('v'):
            views = ['status', 'metrics'] if self.port else ['status', 'metrics', 'logs']
            self.view = views[(views.index(self.view) + 1) % len(views)] if self.view in views else 'status'
            self.offset, self.next_refresh = 0, 0
        elif key == ord('x'):
            self.offset = 0
            self.details = ['Native commands: bench, tune, update, connect (client integrations).',
                            'Enter command --help to inspect native options. Commands may change installation.',
                            'Interactive commands need a separate terminal: polystrata-tui native -- COMMAND']
            self.draw()
            value = self.prompt('Native command and arguments')
            if value and self.confirm('Execute native command'):
                self.submit(['native', '--', *shlex.split(value)])
        elif key == ord('?'):
            self.offset = 0
            self.details = ['GETTING STARTED', '1. i imports local GGUF; d downloads a supported model.',
                            '2. n creates a named preset from an installed model.',
                            '3. e edits common settings; a searches advanced settings and raw_flags.',
                            'Blank setting resets to inherited model defaults. Esc cancels prompts.',
                            '4. r explicitly launches; R explicitly restarts with changed settings.',
                            'v cycles live status, metrics and logs. o monitors external ports read-only.',
                            'p returns to presets; arrows select; PgUp/PgDn scroll; q quits.',
                            'Servers remain running when this panel closes.']
            self.next_refresh = time.monotonic() + 30

    def run(self):
        self.screen.timeout(100)
        try:
            try:
                self.reload()
            except (OSError, ValueError, RuntimeError) as exc:
                self.message, self.error = str(exc), True
            while True:
                if self.future and self.future.done():
                    future, self.future = self.future, None
                    try:
                        result = future.result()
                        current = (self.port, self.names[self.index] if self.names else None, self.view)
                        if self.monitor_pending and (current != self.request_target or self.message != self.request_message):
                            self.next_refresh = time.monotonic() + 3
                            continue
                        self.details = readable(result)
                        self.offset = min(self.offset, max(0, len(self.details) - 1))
                        self.error = False
                        if self.setup_pending:
                            self.reload()
                            self.message = 'Model prepared; press n to create a preset. Server has not been started.'
                        else:
                            self.message = 'Updated ' + time.strftime('%H:%M:%S')
                    except (OSError, ValueError, RuntimeError) as exc:
                        current = (self.port, self.names[self.index] if self.names else None, self.view)
                        if not self.monitor_pending or (current == self.request_target and self.message == self.request_message):
                            self.message, self.error = str(exc), True
                    self.next_refresh = time.monotonic() + 3
                self.draw()
                key = self.screen.getch()
                if key == ord('q'):
                    return 0
                try:
                    if key != -1:
                        self.handle(key)
                    if not self.future and (self.names or self.port) and time.monotonic() >= self.next_refresh:
                        self.submit([self.view, *self.target()], monitor=True)
                except (OSError, ValueError, RuntimeError) as exc:
                    self.message, self.error = str(exc), True
        finally:
            self.pool.shutdown(wait=False, cancel_futures=True)


def main() -> int:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print('The terminal panel requires a TTY. Use --help for scriptable commands.', file=sys.stderr)
        return 1
    try:
        return curses.wrapper(lambda screen: Panel(screen).run())
    except (curses.error, KeyboardInterrupt) as exc:
        if isinstance(exc, KeyboardInterrupt):
            return 130
        print(f'Cannot open terminal panel: {exc}', file=sys.stderr)
        return 1
