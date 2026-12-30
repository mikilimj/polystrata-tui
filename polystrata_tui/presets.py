"""Named explicit overrides; resolve against current native setup at every launch.

CLI: presets list/create/edit/show/settings. --set KEY=JSON (strings may be
unquoted), --reset KEY, --raw-flags='--flag value'. Raw flags win over settings.
"""
from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
import re
import shlex
import tempfile

# Native serve/runconfig.py keys and setup's engine argv, not llama.cpp flags.
SETTINGS = {
    'port': ('int', 1, 65535), 'host': ('str',),
    'context': ('int', 1, None), 'kv': ('enum', 'int8', 'q4_0', 'k8v4', 'fp16', 'q8_0', 'int8k', 'fp8', 'nvfp4', 'fp4'),
    'lazy_load': ('bool',), 'sampling.temperature': ('number', 0, None),
    'sampling.top_p': ('positive', 0, 1), 'sampling.top_k': ('int', 0, None),
    'sampling.min_p': ('number', 0, 1), 'threads': ('int', 1, None),
    'vram_reserve_mib': ('int', 0, None), 'mtp': ('bool',),
    'idle_unload_s': ('number', 0, None), 'engine_silence_s': ('number', 0, None),
    'reasoning_budget_tokens': ('int', 0, None), 'thinking_max_codeblocks': ('int', 0, None),
    'fit_max_tokens': ('bool',), 'drop_oldest': ('bool',), 'truncate_middle': ('bool',),
    'preserve_thinking': ('bool',), 'api_monitor': ('bool',),
    'switch_on_request': ('bool',), 'open_browser': ('bool',),
    'script_filter': ('enum', 'off', 'auto', 'ban-cjk'),
    'anthropic_thinking': ('enum', 'model', 'on_request'),
    'effort_position': ('enum', 'start', 'end'),
    'conversation_cache_disk_mib': ('int', 0, None),
    'conversation_cache_disk_queue_mib': ('int', 0, None),
    'conversation_cache_disk_min_tokens': ('int', 0, None),
    'conversation_cache_prefault_mib': ('int', 0, None),
}
COMMON = {'port', 'host', 'context', 'kv', 'lazy_load', 'sampling.temperature'}
FLAGS = {'context': '--max-context', 'kv': '--kv', 'threads': '--threads',
         'vram_reserve_mib': '--vram-reserve-mib'}


def settings(query=''):
    """Searchable settings metadata, common settings first."""
    return [{'key': key, 'group': 'common' if key in COMMON else 'advanced',
             'type': spec[0], 'constraints': list(spec[1:])}
            for key, spec in sorted({**SETTINGS, 'raw_flags': ('argv',)}.items(), key=lambda item: (item[0] not in COMMON, item[0]))
            if query.lower() in key.lower()]


def _validate(overrides):
    if not isinstance(overrides, dict):
        raise ValueError('overrides must be an object')
    for key, value in overrides.items():
        if key not in SETTINGS:
            raise ValueError(f'unknown setting: {key}')
        spec = SETTINGS[key]
        kind = spec[0]
        valid = False
        if kind == 'bool':
            valid = isinstance(value, bool)
        elif kind == 'str':
            valid = isinstance(value, str) and bool(value.strip()) and not any(c.isspace() or c == '\0' for c in value)
        elif kind == 'enum':
            valid = value in spec[1:]
        elif isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            valid = (kind != 'int' or isinstance(value, int)) and value >= spec[1] and (spec[2] is None or value <= spec[2])
            if kind == 'positive':
                valid = valid and value > 0
        if not valid:
            raise ValueError(f'invalid value for {key}: {value!r}')


def _raw(value):
    if isinstance(value, str):
        value = shlex.split(value)
    if not isinstance(value, list) or not all(isinstance(t, str) and t and '\0' not in t for t in value):
        raise ValueError('raw_flags must be a list of nonempty argv strings or a shell-quoted string')
    if value and not value[0].startswith('--'):
        raise ValueError('raw_flags must begin with an engine --flag')
    return list(value)


def _groups(argv):
    result = []
    for token in argv:
        if token.startswith('--') or not result:
            result.append([token])
        else:
            result[-1].append(token)
    return result


def _merge_flags(base, override):
    extra = _groups(override)
    flags = {g[0].split('=', 1)[0] for g in extra}
    return [t for g in _groups(base) if g[0].split('=', 1)[0] not in flags for t in g] + override


def _preset(data):
    if not isinstance(data, dict) or set(data) != {'name', 'model', 'overrides', 'raw_flags'}:
        raise ValueError('invalid preset document')
    _name(data['name'])
    if not isinstance(data['model'], str) or not data['model'].strip():
        raise ValueError('model must be an installed model id')
    _validate(data['overrides'])
    _raw(data['raw_flags'])
    return copy.deepcopy(data)


def _name(name):
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', name):
        raise ValueError('preset name must be 1-80 letters, digits, dots, underscores or hyphens')
    return name


class PresetStore:
    def __init__(self, directory=None):
        self.directory = Path(directory) if directory is not None else Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'polystrata-tui' / 'presets'

    def show(self, name):
        data = _preset(json.loads((self.directory / (_name(name) + '.json')).read_text(encoding='utf-8')))
        if data['name'] != name:
            raise ValueError('preset filename and name disagree')
        return data

    def list(self):
        return [self.show(p.stem) for p in sorted(self.directory.glob('*.json'))]

    def create(self, name, model, overrides=None, raw_flags=None):
        data = _preset({'name': name, 'model': model, 'overrides': overrides if overrides is not None else {}, 'raw_flags': _raw(raw_flags if raw_flags is not None else [])})
        self._write(data, create=True)
        return data

    def edit(self, name, overrides=None, reset=(), raw_flags=None, model=None, installed=None):
        data = self.show(name)
        for key in reset:
            if key == 'raw_flags':
                data['raw_flags'] = []
            elif key in SETTINGS:
                data['overrides'].pop(key, None)
            else:
                raise ValueError(f'unknown setting: {key}')
        if overrides is not None:
            _validate(overrides)
            data['overrides'].update(overrides)
        if raw_flags is not None:
            data['raw_flags'] = _raw(raw_flags)
        if model is not None:
            data['model'] = model
        _preset(data)
        if installed is not None:
            resolve(data, installed)
        self._write(data)
        return data

    def _write(self, data, create=False):
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / (data['name'] + '.json')
        fd, tmp = tempfile.mkstemp(prefix='.preset-', dir=self.directory)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump(data, stream, indent=2, allow_nan=False)
                stream.write('\n')
                stream.flush()
                os.fsync(stream.fileno())
            if create:
                os.link(tmp, path)  # Atomic no-clobber creation, even with concurrent writers.
            else:
                os.replace(tmp, path)
        finally:
            Path(tmp).unlink(missing_ok=True)


def _model_config(model, installed):
    if model not in installed:
        raise ValueError(f'model is not installed: {model}')
    cfg = json.loads(Path(installed[model]).read_text(encoding='utf-8-sig'))
    if not isinstance(cfg, dict) or not isinstance(cfg.get('args'), list) or not all(isinstance(t, str) for t in cfg['args']):
        raise ValueError('native setup config must contain an args list of strings')
    if not isinstance(cfg.get('exe'), str) or not cfg['exe']:
        raise ValueError('native setup config must contain an engine exe')
    user = _raw(cfg.get('user_args', []))
    # Match native user_args.capture: hand edits since setup's last stamp win.
    written = cfg.get('args_written')
    if written is not None:
        if not isinstance(written, list) or not all(isinstance(t, str) for t in written):
            raise ValueError('native args_written must be an argv list')
        def by_flag(argv):
            out = {}
            for group in _groups(argv):
                out.setdefault(group[0], []).append(group)
            return out
        current, previous, mine = by_flag(cfg['args']), by_flag(written), by_flag(user)
        for flag, groups in current.items():
            if flag.startswith('--') and previous.get(flag) != groups:
                mine[flag] = groups
        for flag in list(mine):
            if flag in previous and flag not in current:
                del mine[flag]
        user = [token for groups in mine.values() for group in groups for token in group]
    return cfg, user


def inherited_settings(model, installed):
    """Read the supported settings supplied by the installed model."""
    config, user = _model_config(model, installed)
    values = {}
    for key in SETTINGS:
        section, dot, field = key.partition('.')
        source = config.get(section) if dot else config
        value = source.get(field if dot else key) if isinstance(source, dict) else None
        if type(value) in (str, int, float, bool):
            values[key] = value
    flags = {flag: key for key, flag in FLAGS.items()}
    flags['--ctx'] = 'context'
    for option, *args in _groups(_merge_flags(config['args'], user)):
        flag, equals, attached = option.partition('=')
        if flag in flags and (equals or args):
            key = flags[flag]
            value = attached if equals else args[0]
            values[key] = int(value) if SETTINGS[key][0] == 'int' and value.isdecimal() else value
    return values


def resolve(preset, installed):
    """Return a fresh native serve config; installed maps model IDs to setup paths.

    Precedence: setup args < setup user_args < preset settings < raw_flags.
    Both args and user_args are updated so native engine_args cannot undo overrides.
    """
    preset = _preset(preset)
    cfg, user = _model_config(preset['model'], installed)
    extra = []
    for key, value in preset['overrides'].items():
        if key in FLAGS:
            flag = FLAGS[key]
            # Some native profiles use --ctx instead of --max-context.
            if key == 'context':
                cfg['args'] = [t for g in _groups_without_ctx(cfg['args']) for t in g]
                user = [t for g in _groups_without_ctx(user) for t in g]
            extra.extend([flag, str(value)])
        elif key.startswith('sampling.'):
            if not isinstance(cfg.get('sampling', {}), dict):
                raise ValueError('native sampling must be an object')
            cfg.setdefault('sampling', {})[key.split('.')[1]] = value
        else:
            cfg[key] = value
    user = _merge_flags(user, extra)
    user = _merge_flags(user, preset['raw_flags'])
    cfg['args'] = _merge_flags(cfg['args'], user)
    cfg['user_args'] = user
    if cfg.get('lazy_load') and cfg.get('vision'):
        raise ValueError('lazy loading is text-only; model has vision enabled')
    _validate({key: cfg[key] for key in ('port', 'host', 'lazy_load') if key in cfg})
    return cfg


def _groups_without_ctx(args):
    return [g for g in _groups(args) if g[0].split('=', 1)[0] != '--ctx']

def _installed(args):
    mapping = getattr(args, 'installed_models', None)
    if mapping is None:
        from .models import installed
        mapping = installed()
    return mapping


def _public_effective(config):
    # Native configs may contain credentials and arbitrary private metadata.
    # Expose only settings understood by this interface; argv is redacted
    # entirely when a credential-bearing flag occurs.
    def sensitive(value):
        value = value.lower().replace('-', '_')
        return any(word in value for word in ('key', 'token', 'secret', 'password', 'credential', 'authorization'))

    result = {key: copy.deepcopy(value) for key, value in config.items()
              if key in SETTINGS or key == 'sampling'}
    for key in ('args', 'user_args'):
        argv = config.get(key, [])
        result[key] = (['[REDACTED]'] if any(sensitive(t.split('=', 1)[0])
                       for t in argv if t.startswith('--')) else argv)
    return result


def _handle(args):
    store = PresetStore(getattr(args, 'presets_dir', None))
    action = args.preset_action
    if action == 'list':
        return store.list()
    if action == 'settings':
        return settings(args.search)
    if action == 'show':
        preset = store.show(args.name)
        return _public_effective(resolve(preset, _installed(args))) if args.effective else preset
    overrides = {}
    for assignment in args.set_values:
        key, sep, value = assignment.partition('=')
        if not sep:
            raise ValueError('--set expects KEY=VALUE')
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            pass
        overrides[key] = value
    if action == 'create':
        data = {'name': args.name, 'model': args.model, 'overrides': overrides, 'raw_flags': _raw(args.raw_flags or [])}
        resolve(data, _installed(args))
        return store.create(args.name, args.model, overrides, args.raw_flags)
    return store.edit(args.name, overrides, args.reset, args.raw_flags, args.model, _installed(args))


def add_commands(subparsers):
    """Register presets commands; handlers accept Namespace and return JSON data."""
    parser = subparsers.add_parser('presets', help='manage named launch overrides')
    parser.add_argument('--presets-dir', type=Path, help='override preset storage directory')
    commands = parser.add_subparsers(dest='preset_action', required=True)
    for action in ('list', 'create', 'edit', 'show', 'settings'):
        command = commands.add_parser(action)
        command.set_defaults(handler=_handle)
        if action in ('create', 'edit', 'show'):
            command.add_argument('name')
        if action in ('create', 'edit'):
            command.add_argument('--model', required=action == 'create')
            command.add_argument('--set', dest='set_values', action='append', default=[], metavar='KEY=VALUE')
            command.add_argument('--raw-flags', help='shell-quoted engine argv; use --raw-flags=...')
        if action == 'edit':
            command.add_argument('--reset', action='append', default=[], metavar='KEY')
        if action == 'show':
            command.add_argument('--effective', action='store_true')
        if action == 'settings':
            command.add_argument('--search', default='')
