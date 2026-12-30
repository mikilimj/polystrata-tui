"""Keyboard terminal panel. All writes and runtime actions use the shared CLI."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import curses
import json
import os
import shlex
import subprocess
import sys
import time
import unicodedata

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


BYTE_FIELDS = {'gpu_mem_used', 'gpu_mem_total', 'ram_used', 'ram_total', 'swap_used', 'swap_total'}
# Display fallbacks from PolyStrata's serve defaults. Never write these into a preset.
SETTING_DEFAULTS = {
    'host': '127.0.0.1',
    'lazy_load': False,
    'anthropic_thinking': 'model',
    'api_monitor': False,
    'conversation_cache_disk_min_tokens': 1024,
    'conversation_cache_disk_queue_mib': 4096,
    'drop_oldest': False,
    'effort_position': 'start',
    'engine_silence_s': 300,
    'fit_max_tokens': True,
    'idle_unload_s': 0,
    'preserve_thinking': False,
    'reasoning_budget_tokens': 0,
    'script_filter': 'off',
    'switch_on_request': False,
    'thinking_max_codeblocks': 0,
    'truncate_middle': False,
}
RUNTIME_DEFAULT_LABELS = {
    'kv': 'Engine default',
    'context': 'Engine default',
    'threads': 'Engine default',
    'mtp': 'As installed',
    'sampling.temperature': 'Model / request',
    'sampling.top_p': 'Model / request',
    'sampling.top_k': 'Model / request',
    'sampling.min_p': 'Model / request',
}
VALUE_UNITS = {
    key: unit
    for unit, keys in {
        '%': 'cpu cpu_percent gpu_util',
        '°C': 'gpu_temp',
        'W': 'gpu_power gpu_power_limit',
        'MiB/s': 'disk_read_mb disk_write_mb gpu_pcie_rx_mb gpu_pcie_tx_mb',
        'lanes': 'gpu_pcie_width gpu_pcie_width_max',
        'ms': 'elapsed_ms prompt_ms decode_ms prefill_ms total_ms predicted_ms',
        'ms/token': 'prompt_per_token_ms predicted_per_token_ms',
        's': 'elapsed elapsed_s uptime_s tok_s_window_s idle_unload_s engine_silence_s',
        's since epoch': 'time now since at',
        'tokens/s': ('prefill_tok_s_mean tok_s_mean tokens_per_s tokens_per_s_mean tokens_per_second '
                     'tok_s prompt_tok_s decode_tok_s prompt_per_second predicted_per_second'),
        'tokens': ('context max_context max_tokens generated prompt_read prompt_total reused input_tokens '
                   'output_tokens prompt_tokens completion_tokens cache_n prompt_n predicted_n draft_n '
                   'draft_n_accepted reasoning_budget_tokens conversation_cache_disk_min_tokens sampling.top_k'),
        'MiB': ('vram_reserve_mib conversation_cache_disk_mib conversation_cache_disk_queue_mib '
                'conversation_cache_prefault_mib'),
        'requests': 'requests requests_kept active pending completed running waiting admitting queued in_flight',
        'slots': 'parallel',
        'threads': 'threads',
        'codeblocks': 'thinking_max_codeblocks',
    }.items()
    for key in keys.split()
}


def display_number(key, value):
    if type(value) not in (int, float):
        return str(value)
    if key in BYTE_FIELDS:
        return f'{value / 1_000_000_000:,.3f}'.rstrip('0').rstrip('.') + ' GB'
    unit = VALUE_UNITS.get(key)
    if unit == 'MiB/s':
        return f'{value:.4g} {unit}'
    return f'{value:,} {unit}' if unit else str(value)


def readable(value, prefix='', field=''):
    """Compact labeled readouts, including runtime fields added by newer engines."""
    lines = []
    if isinstance(value, dict):
        for key, item in value.items():
            lines.extend(readable(item, f'{prefix}{key}: ', key))
    elif isinstance(value, list):
        for item in value:
            lines.extend(readable(item, prefix, field))
    else:
        for line in display_number(field, value).splitlines() or ['—']:
            lines.append(prefix + line)
    return lines


def text_cells(text):
    """Yield sanitized common terminal clusters and their cell widths."""
    # shortcut: common terminal clusters; use a grapheme library for full Unicode editing.
    clusters = []
    for char in str(text):
        if not char.isprintable() and char not in ('\u200c', '\u200d'):
            char = ' '
        follows = (unicodedata.category(char).startswith('M') or char in ('\u200c', '\u200d')
                   or '\U0001f3fb' <= char <= '\U0001f3ff')
        flag = '\U0001f1e6' <= char <= '\U0001f1ff'
        if clusters and (follows or clusters[-1].endswith('\u200d')
                         or (flag and len(clusters[-1]) == 1
                             and '\U0001f1e6' <= clusters[-1] <= '\U0001f1ff')):
            clusters[-1] += char
        else:
            clusters.append(char)
    for cluster in clusters:
        sizes = [2 if unicodedata.east_asian_width(c) in ('W', 'F') else 1
                 for c in cluster if not unicodedata.category(c).startswith('M') and c not in ('\u200c', '\u200d')]
        joined = '\u200d' in cluster or any('\U0001f3fb' <= c <= '\U0001f3ff' for c in cluster)
        size = max(sizes, default=0) if joined else sum(sizes)
        if '\ufe0f' in cluster or all('\U0001f1e6' <= c <= '\U0001f1ff' for c in cluster):
            size = 2
        yield cluster, size


def fit_text(text, width, tail=False):
    """Clip terminal text by cells, keeping common combining/emoji clusters intact."""
    if width <= 0:
        return ''
    parts = list(text_cells(text))
    if sum(size for _, size in parts) <= width:
        return ''.join(cluster for cluster, _ in parts)
    result, used = [], 0
    for cluster, size in reversed(parts) if tail else parts:
        if used + size > width - 1:
            break
        result.append(cluster)
        used += size
    return '…' + ''.join(reversed(result)) if tail else ''.join(result) + '…'


def wrap_text(text, width):
    """Word-wrap labels within drawable cells without dropping long words."""
    rows, line, used = [], [], 0
    for cluster, size in text_cells(text):
        if line and used + size > width:
            split = next((i for i in range(len(line) - 1, 0, -1)
                          if line[i][0].isspace()), len(line))
            rows.append(''.join(char for char, _ in line[:split]))
            line = line[split:]
            while line and line[0][0].isspace():
                line.pop(0)
            used = sum(cells for _, cells in line)
        if line or not cluster.isspace():
            line.append((cluster, size))
            used += size
    if line:
        rows.append(''.join(char for char, _ in line))
    return rows


class Panel:
    accent = heading = success = pending = failure = 0

    def enable_colors(self):
        if os.getenv('NO_COLOR'):
            return
        try:
            if not curses.has_colors():
                return
            curses.use_default_colors()
            colors = (curses.COLOR_CYAN, curses.COLOR_MAGENTA, curses.COLOR_GREEN,
                      curses.COLOR_YELLOW, curses.COLOR_RED)
            for pair, foreground in enumerate(colors, 1):
                curses.init_pair(pair, foreground, -1)
            self.accent, self.heading, self.success, self.pending, self.failure = (
                curses.color_pair(pair) for pair in range(1, len(colors) + 1)
            )
        except (curses.error, ValueError):
            pass  # Keep monochrome attributes on limited terminals.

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

    def line(self, row, text, attr=0, col=1, width=None):
        height, columns = self.screen.getmaxyx()
        width = min(columns - col - 1, width if width is not None else columns)
        if 0 <= row < height and width > 0:
            try:
                text = fit_text(text, width)
                self.screen.addnstr(row, col, text, len(text), attr)
            except curses.error:
                pass

    def usable(self):
        height, width = self.screen.getmaxyx()
        return height >= 14 and width >= 46

    def page_size(self):
        return max(1, self.screen.getmaxyx()[0] - 11 - self.prompt_rows)

    def detail_lines(self):
        _, width = self.screen.getmaxyx()
        left = 30 if width >= 90 and self.names else 1
        return [row for line in self.details for row in wrap_text(line, max(1, width - left - 1)) or ['']]

    def scroll(self, key):
        self.offset = max(0, min(max(0, len(self.detail_lines()) - self.page_size()),
                                self.offset + (self.page_size() if key == curses.KEY_NPAGE else -self.page_size())))

    def draw(self):
        self.screen.erase()
        height, width = self.screen.getmaxyx()
        self.line(0, 'POLYSTRATA  /  Control panel', curses.A_BOLD | self.accent)
        if not self.usable():
            self.line(1, 'Resize to 46 x 14; q quits.')
            self.line(2, self.message)
            self.screen.refresh()
            return
        model_label = 'model' if len(self.models) == 1 else 'models'
        preset_label = 'preset' if len(self.names) == 1 else 'presets'
        self.line(1, f'{len(self.names)} {preset_label} / {len(self.models)} {model_label} • setup never starts a server')
        sidebar = width >= 90 and bool(self.names)
        left = 30 if sidebar else 1
        if sidebar:
            self.line(3, f'PRESETS  {self.index + 1}/{len(self.names)}', curses.A_BOLD | self.heading, width=25)
            count = max(1, height - 8 - self.prompt_rows)
            start = max(0, min(self.index - count + 1, len(self.names) - count))
            for row, name in enumerate(self.names[start:start + count], 5):
                active = name == self.names[self.index] and not self.port
                self.line(row, ('> ' if active else '  ') + name,
                          curses.A_REVERSE | self.accent if active else 0, width=25)
        if self.port:
            target = f'EXTERNAL :{self.port} / read-only'
        elif self.names:
            target = f'PRESET {self.index + 1}/{len(self.names)} / {self.selected()}'
        else:
            target = 'WELCOME / Create your first preset' if self.models else 'WELCOME / Set up your first model'
        self.line(3, target, curses.A_BOLD | self.heading, col=left)
        progress = 'Working…' if self.future else 'Refresh every 3s'
        self.line(4, f'[{self.view.upper()}]  v next view  /  {progress}',
                  self.pending if self.future else self.accent, col=left)
        details = self.detail_lines()
        self.offset = min(self.offset, max(0, len(details) - self.page_size()))
        if not details:
            if self.future:
                details = ['Waiting for the current operation…']
            elif self.names or self.port:
                details = ['Waiting for the first readout…']
            elif self.models:
                details = ['1. n Create a preset from an installed model',
                           '2. e Edit settings; a searches advanced settings',
                           '3. r Run when ready; launch is always explicit']
            else:
                details = ['1. i Import local GGUF / d Download model',
                           '2. n Create a preset from an installed model',
                           '3. r Run when ready; launch is always explicit']
        for row, text in enumerate(details[self.offset:self.offset + self.page_size()], 6):
            self.line(row, text, col=left)
        if self.details:
            end = min(len(details), self.offset + self.page_size())
            self.line(height - 5 - self.prompt_rows,
                      f'{self.offset + 1}–{end} of {len(details)} lines / PgUp/PgDn scroll', col=left)
        self.line(height - 3, ('ERROR: ' if self.error else '') + self.message,
                  curses.A_BOLD | self.failure if self.error else self.success)
        if self.prompt_rows:
            self.line(height - 1, 'Enter submit  /  Esc cancel  /  PgUp/PgDn scroll')
        else:
            actions = ('o change port  p presets' if self.port else
                       'r run  s stop  R restart' if self.names else 'i Import  d Download  n new preset')
            self.line(height - 2, actions + ('  e settings  a advanced' if width >= 76 and self.names and not self.port else ''),
                      self.accent)
            views = 'status/metrics' if self.port else 'metrics/logs/status'
            self.line(height - 1, f'↑↓/jk select  v {views}  ? help  q quit' if width >= 76 else
                      'j/k select  v view  ? help  q quit')
        self.screen.refresh()

    def prompt(self, label, initial='', draw=None):
        value = initial
        redraw = draw or self.draw
        self.screen.timeout(-1)
        if draw is None:
            self.offset = 0
        try:
            while True:
                height, width = self.screen.getmaxyx()
                rows = wrap_text(label, max(1, width - 2))[-max(1, height - 3):]
                self.prompt_rows = len(rows)
                redraw()
                if not self.usable():
                    key = self.screen.get_wch()
                    if key in (27, '\x1b'):
                        return None
                    continue
                for row, text in enumerate(rows, height - 2 - len(rows)):
                    self.line(row, text, curses.A_BOLD | self.pending)
                self.line(height - 2, '> ' + fit_text(value, width - 4, tail=True), curses.A_REVERSE | self.accent)
                self.screen.refresh()
                key = self.screen.get_wch()
                if isinstance(key, str) and key in ('\n', '\r', '\x1b', '\x08', '\x7f'):
                    key = ord(key)
                if key in (curses.KEY_NPAGE, curses.KEY_PPAGE):
                    if draw is None:
                        self.scroll(key)
                    continue
                if key == 27:
                    return None
                if key in (10, 13):
                    return value
                if key in (8, 127, curses.KEY_BACKSPACE):
                    value = value[:-1]
                elif key in (21, '\x15'):
                    value = ''
                elif isinstance(key, str) and key.isprintable():
                    value += key
        finally:
            self.prompt_rows = 0
            self.screen.timeout(100)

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
        data = self.call('presets', 'show', name)
        inherited = {**SETTING_DEFAULTS, **presets.inherited_settings(data['model'], self.models)}
        query = ''
        index = start = 0
        message = ''
        failed = False

        def grid_layout():
            height, width = self.screen.getmaxyx()
            value_col = min(38, width - 18)
            row_height = 2 if value_col < 38 else 1
            count = max(0, (height - 6 - self.prompt_rows) // row_height)
            return value_col, row_height, count

        def draw():
            nonlocal start
            self.screen.erase()
            height, width = self.screen.getmaxyx()
            if not self.usable():
                self.line(1, 'Resize to 46 x 14; Esc returns.')
                self.screen.refresh()
                return
            title = 'ADVANCED SETTINGS' if advanced else 'PRESET SETTINGS'
            self.line(0, f'{title} / {name}', curses.A_BOLD | self.heading)
            self.line(1, f"Model: {data['model']}" + (f' / Filter: {query}' if query else ''))
            self.line(2, '* preset override')
            value_col, row_height, count = grid_layout()
            self.line(3, '  Setting', self.heading)
            self.line(3, 'Value', self.heading, col=value_col)
            start = max(0, min(start, index, len(items) - count), index - count + 1)
            if not items:
                self.line(4, 'No matching settings.')
            for position, item in enumerate(items[start:start + count], start):
                key = item['key']
                if key == 'raw_flags':
                    value = shlex.join(data['raw_flags'])
                    overridden = bool(value)
                    value = value or 'None'
                else:
                    overridden = key in data['overrides']
                    default = inherited.get(key, RUNTIME_DEFAULT_LABELS.get(key, 'Runtime default'))
                    value = display_number(key, data['overrides'].get(key, default))
                attr = curses.A_REVERSE | self.accent if position == index else 0
                row = 4 + (position - start) * row_height
                marker = '> ' if position == index else '  '
                for offset, label in enumerate(wrap_text(key, value_col - 4)):
                    self.line(row + offset, (marker if offset == 0 else '  ') + label, attr)
                if overridden:
                    value = fit_text(value, width - value_col - 3) + ' *'
                self.line(row, value, attr, col=value_col)
            if self.prompt_rows:
                self.line(height - 1, 'Enter submit  Ctrl+U clear  Esc cancel')
            else:
                self.line(height - 2, message, self.failure if failed else self.success)
                self.line(height - 1, '↑↓/jk  Enter edit  Del reset  / find  Esc')
            self.screen.refresh()

        def matching():
            return [item for item in presets.settings(query) if not advanced or item['group'] == 'advanced']

        items = matching()
        try:
            while True:
                self.screen.timeout(-1)
                draw()
                key = self.screen.getch()
                if key in (27, ord('q')):
                    return
                if not self.usable():
                    continue
                if key == ord('/'):
                    value = self.prompt('Find a setting (blank shows all)', query, draw)
                    if value is not None:
                        query = value
                        items = matching()
                        index = start = 0
                        message = ''
                    continue
                if key in (curses.KEY_UP, ord('k'), curses.KEY_DOWN, ord('j'),
                           curses.KEY_NPAGE, curses.KEY_PPAGE):
                    _, _, count = grid_layout()
                    step = {curses.KEY_NPAGE: count, curses.KEY_PPAGE: -count,
                            curses.KEY_UP: -1, ord('k'): -1}.get(key, 1)
                    index = max(0, min(len(items) - 1, index + step))
                    continue
                if not items or key not in (10, 13, curses.KEY_ENTER, curses.KEY_DC):
                    continue
                spec = items[index]
                setting = spec['key']
                overridden = setting in data['overrides']
                current = data['overrides'].get(setting, inherited.get(setting, ''))
                if setting == 'raw_flags':
                    current = shlex.join(data['raw_flags'])
                    overridden = bool(current)
                elif not isinstance(current, str):
                    current = json.dumps(current)
                value = ''
                if key != curses.KEY_DC:
                    unit = f' ({VALUE_UNITS[setting]})' if setting in VALUE_UNITS else ''
                    value = self.prompt(f"{setting}{unit} {spec['constraints']}", current, draw)
                if value is None or value == current or (not value and not overridden):
                    continue
                args = ['presets', 'edit', name]
                if not value:
                    args += ['--reset', setting]
                elif setting == 'raw_flags':
                    args += ['--raw-flags=' + value]
                else:
                    args += ['--set', setting + '=' + value]
                try:
                    data = self.call(*args)
                except (OSError, ValueError, RuntimeError) as exc:
                    message, failed = 'ERROR: ' + str(exc), True
                else:
                    message, failed = 'Saved. Restart to apply to a running instance.', False
                    self.message = message
                    self.next_refresh = 0
        finally:
            self.screen.timeout(100)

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
            if args:
                self.submit(args, setup=True)
        elif key in (ord('r'), ord('s'), ord('R')):
            if self.port:
                raise ValueError('External servers are read-only; use their original launcher.')
            action = {ord('r'): 'run', ord('s'): 'stop', ord('R'): 'restart'}[key]
            self.submit([action, self.selected()])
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
            if value:
                self.submit(['native', '--', *shlex.split(value)])
        elif key == ord('?'):
            self.offset = 0
            self.details = ['GETTING STARTED', '1. i imports local GGUF; d downloads a supported model.',
                            '2. n creates a named preset from an installed model.',
                            '3. e opens the preset settings grid; a shows advanced settings.',
                            'In the grid, Enter edits, Del restores inheritance, and / filters.',
                            '4. r explicitly launches; R explicitly restarts with changed settings.',
                            'v cycles live status, metrics and logs. o monitors external ports read-only.',
                            'p returns to presets; arrows select; PgUp/PgDn scroll; q quits.',
                            'n new preset; e settings; a advanced settings; x native commands.',
                            'i Import; d Download; o external port; p return to presets.',
                            'Servers remain running when this panel closes.']
            self.next_refresh = time.monotonic() + 30

    def run(self):
        self.enable_colors()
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
