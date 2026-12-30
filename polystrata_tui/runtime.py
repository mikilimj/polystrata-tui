"""Private native runtime ownership shared by the CLI and TUI."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import urllib.request

from . import models, presets


def _directory():
    root = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'polystrata-tui'
    for path in (root, root / 'profiles', root / 'runtime', root / 'configs'):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        st = path.lstat()
        if path.is_symlink() or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise RuntimeError('runtime directories must be private and owned by this user')
    return root.resolve()


def _native(*args, foreground=False):
    root = _directory()
    env = dict(os.environ, STRATA_PROFILE_DIR=str(root / 'profiles'), STRATA_RUNTIME_DIR=str(root / 'runtime'))
    command = [*models.native_command(), *args]
    if foreground:
        os.execvpe(command[0], command, env)
    result = subprocess.run(command, env=env, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f'native runtime command failed (exit {result.returncode}); inspect private logs')
    try:
        data = json.loads(result.stdout)
    except ValueError:
        raise RuntimeError('native runtime returned invalid JSON') from None
    if not isinstance(data, dict):
        raise RuntimeError('native runtime returned invalid JSON object')
    if data.get('ok') is False:
        raise RuntimeError('native runtime operation failed; inspect private logs')
    return data


def _public(data):
    allowed = {'ok', 'state', 'api_url', 'readiness_state', 'generation_ready', 'model_state', 'profile', 'instance_id'}
    return {k: v for k, v in data.items() if k in allowed}


def _name(name):
    presets._name(name)
    return 'tui-' + hashlib.sha256(name.encode()).hexdigest()[:24]


def _owned(name, action='status'):
    return _native('runtime', action, '--profile', _name(name), '--output', 'json')


def _external(port, endpoint, *, url=None, key=None):
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError('port must be between 1 and 65535')
    url = url or f'http://127.0.0.1:{port}'
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    def fetch(route):
        try:
            request = urllib.request.Request(url + route)
            if key is not None:
                request.add_header('Authorization', 'Bearer ' + key)
            with opener.open(request, timeout=3) as response:
                raw = response.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise ValueError('oversized response')
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError('expected object')
            return data
        except (OSError, ValueError, RecursionError):
            raise RuntimeError('external server unavailable or invalid response') from None
    identity = fetch('/health' if endpoint == '/health' else '/v1/status')
    if identity.get('service') != 'strata':
        raise RuntimeError('endpoint is not a PolyStrata server')
    data = identity if endpoint == '/health' else fetch(endpoint)
    # Only numeric leaves of known telemetry sections are public, never request bodies.
    def numeric(value, depth=0):
        if depth > 8:
            return None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            import math
            return value if math.isfinite(value) else None
        if isinstance(value, dict):
            return {k: numeric(v, depth + 1) for k, v in value.items()
                    if k in METRIC_FIELDS}
        return None
    safe = {k: numeric(data[k]) for k in ('hardware', 'totals', 'live', 'activity', 'time', 'requests_kept') if k in data}
    if isinstance(data.get('live'), dict) and data['live'].get('state') in ('reading', 'generating', 'unloaded', 'idle'):
        safe['live']['state'] = data['live']['state']
    safe['last_timings'] = numeric(identity.get('last_timings'))
    for key in ('max_context', 'uptime_s'):
        if key in identity:
            safe[key] = numeric(identity[key])
    safe['loaded'] = identity.get('loaded') if isinstance(identity.get('loaded'), bool) else None
    return {**safe, 'ownership': 'external', 'lifecycle_authority': False, 'api_url': url}


METRIC_FIELDS = set('prefill_tok_s_mean generated prompt_read prompt_total tok_s_mean elapsed elapsed_s max_tokens reused tok_s_window_s parallel running waiting admitting now cpu gpu memory uptime_s active pending completed total elapsed_ms tokens_per_s tokens_per_s_mean gpu_util gpu_temp gpu_power gpu_mem_used gpu_mem_total ram_used ram_total cpu_percent swap_used requests input_tokens output_tokens prompt_tokens completion_tokens prompt_ms decode_ms prefill_ms total_ms tokens_per_second tok_s prompt_tok_s decode_tok_s busy queued in_flight'.split())
METRIC_FIELDS.update('gpu_power_limit swap_total disk_read_mb disk_write_mb gpu_pcie_rx_mb gpu_pcie_tx_mb '
                     'gpu_pcie_gen gpu_pcie_gen_max gpu_pcie_width gpu_pcie_width_max since at cache_n prompt_n '
                     'prompt_per_token_ms prompt_per_second predicted_n predicted_ms predicted_per_token_ms '
                     'predicted_per_second draft_n draft_n_accepted'.split())


def status(name=None, *, port=None):
    if port is not None:
        return _external(port, '/health')
    presets.PresetStore().show(name)
    return dict(_live(_public(_owned(name))), ownership='managed', lifecycle_authority=True)


def stop(name):
    presets.PresetStore().show(name)
    with _lock(name):
        return _public(_owned(name, 'stop'))


@contextmanager
def _lock(name):
    lock = _directory() / (_name(name) + '.lock')
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield stream


def run(name, *, restart=False, foreground=False):
    with _lock(name) as lock:
        return _run(name, restart=restart, foreground=foreground, lock=lock)


def _ready(data, config):
    from urllib.parse import urlsplit
    endpoint = urlsplit(data.get('api_url') or '')
    if (data.get('state') != 'ready' or endpoint.scheme != 'http' or
            not endpoint.hostname or not endpoint.port or
            not (data.get('generation_ready') is True or
                 config.get('lazy_load') is True and data.get('readiness_state') == 'unloaded')):
        raise RuntimeError('serving instance has no ready endpoint; inspect status and logs')
    result = _live(_public(data))
    return result


def _live(data):
    if data.get('state') == 'ready':
        try:
            endpoint = _managed_endpoint(data)
            live = _external(endpoint.port, '/health', url=data['api_url'].rstrip('/'))
            data['loaded'] = live['loaded']
            if 'max_context' in live:
                data['max_context'] = live['max_context']
            if data['loaded'] is not None:
                data['model_state'] = 'ready' if data['loaded'] else 'unloaded'
        except (ValueError, RuntimeError):
            data['loaded'] = None
        data['launch_readiness_state'] = data.get('readiness_state')
    return data


def _run(name, *, restart=False, foreground=False, lock=None):
    profile = _name(name)
    config = presets.resolve(presets.PresetStore().show(name), models.installed())
    root = _directory()
    path = root / 'configs' / (profile + '.json')
    current = _owned(name)
    running = current.get('state') not in ('stopped', 'stale', 'failed')
    uncertain = path.with_suffix('.uncertain')
    same = not uncertain.exists() and path.exists() and json.loads(path.read_text()) == config
    if running and foreground:
        raise RuntimeError('foreground launch conflicts with an existing serving instance; stop it first')
    if running and not restart:
        if not same:
            raise RuntimeError('effective settings changed; explicit restart required')
        if current.get('state') != 'ready':
            raise RuntimeError('serving instance is not ready')
        return dict(_ready(current, config), reused=True)
    port = config.get('port', 8095)
    old = json.loads(path.read_text()) if path.exists() else {}
    with socket.socket() as sock:
        try:
            if not running or port != old.get('port', 8095):
                sock.bind(('127.0.0.1', port))
        except OSError:
            raise RuntimeError(f'port {port} is occupied by another server; no lifecycle authority') from None
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(config, stream)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    try:
        if not (root / 'profiles' / (profile + '.json')).exists():
            _native('profile', 'create', profile, '--from-config', str(path), '--output', 'json')
        if running:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            pins = [arg for key in ('owner_id', 'instance_id') if current.get(key)
                    for arg in ('--if-' + key.replace('_', '-'), current[key])]
            result = _native('runtime', 'restart', '--profile', profile, '--allow-source-migration', '--allow-source-switch', '--if-source-sha256', digest, *pins, '--output', 'json')
            ready = _ready(result, config)
            uncertain.unlink(missing_ok=True)
            return ready
        if foreground:
            fcntl.flock(lock, fcntl.LOCK_UN)
            return _native('serve', '--profile', profile, foreground=True)
        ready = _ready(_owned(name, 'start'), config)
        uncertain.unlink(missing_ok=True)
        return ready
    except Exception:
        uncertain.touch(mode=0o600)
        if old:
            path.write_text(json.dumps(old))
        else:
            path.unlink(missing_ok=True)
        raise


def restart(name):
    return run(name, restart=True)


def _managed_endpoint(data):
    from urllib.parse import urlsplit
    import ipaddress
    try:
        endpoint = urlsplit(data.get('api_url') or '')
        if (data.get('state') != 'ready' or endpoint.scheme != 'http' or
                endpoint.username or endpoint.password or endpoint.path not in ('', '/') or
                endpoint.query or endpoint.fragment or not endpoint.port or
                not ipaddress.ip_address(endpoint.hostname).is_loopback):
            raise ValueError
    except (ValueError, TypeError):
        raise RuntimeError('server has no verified local endpoint') from None
    return endpoint


def metrics(name=None, *, port=None):
    if port is not None:
        return _external(port, '/metrics')
    current = _owned(name)
    endpoint = _managed_endpoint(current)
    try:
        path = _directory() / 'configs' / (_name(name) + '.json')
        config = json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
        raw = os.environ.get('STRATA_API_KEY') or config.get('api_key', '')
        if isinstance(raw, str) and raw.strip().lower() == 'none':
            keys = []
        elif isinstance(raw, list):
            keys = [str(k).strip() for k in raw]
            if not keys or any(not k for k in keys):
                raise ValueError
        else:
            keys = [k.strip() for k in str(raw or '').split(',') if k.strip()]
        key = keys[0] if keys else None
        if key and any(ord(c) < 32 or ord(c) > 255 for c in key):
            raise ValueError
    except (OSError, ValueError, TypeError, AttributeError):
        raise RuntimeError('managed server credential unavailable or invalid') from None
    result = _external(endpoint.port, '/metrics', url=current['api_url'].rstrip('/'), key=key)
    result.update(ownership='managed', lifecycle_authority=True)
    return result


def logs(name, *, lines=100):
    if not 1 <= lines <= 10000:
        raise ValueError('lines must be between 1 and 10000')
    path = _directory() / 'runtime' / (_name(name) + '.server.log')
    # Native logs may contain arbitrary engine output. Redact configured secrets.
    text = ''
    if path.exists():
        with path.open('rb') as stream:
            stream.seek(0, 2)
            stream.seek(max(0, stream.tell() - 2 * 1024 * 1024))
            text = '\n'.join(stream.read().decode(errors='replace').splitlines()[-lines:])
    config = _directory() / 'configs' / (_name(name) + '.json')
    if config.exists():
        def redact(value):
            nonlocal text
            if isinstance(value, dict):
                for key, item in value.items():
                    if any(s in key.lower() for s in ('key', 'token', 'secret', 'password')) and isinstance(item, str) and item:
                        text = text.replace(item, '[REDACTED]')
                    else:
                        redact(item)
        saved = json.loads(config.read_text())
        redact(saved)
        for key in ('args', 'user_args'):
            argv = saved.get(key, [])
            for i, token in enumerate(argv):
                if token.startswith('--') and any(word in token.lower() for word in ('key', 'token', 'secret', 'password')):
                    secret = token.split('=', 1)[1] if '=' in token else (argv[i + 1] if i + 1 < len(argv) else '')
                    if secret:
                        text = text.replace(secret, '[REDACTED]')
    return {'logs': text}


def add_commands(commands):
    for action in ('run', 'restart', 'stop', 'status', 'metrics', 'logs'):
        parser = commands.add_parser(action)
        parser.add_argument('name', nargs='?' if action in ('status', 'metrics') else None)
        if action in ('status', 'metrics'):
            parser.add_argument('--port', type=int)
        if action == 'run':
            parser.add_argument('--foreground', action='store_true')
        if action == 'logs':
            parser.add_argument('--lines', type=int, default=100)
        def handle(args, action=action):
            if action in ('status', 'metrics'):
                if bool(args.name) == (args.port is not None):
                    raise ValueError('provide either a preset name or --port')
                return globals()[action](args.name, port=args.port)
            if action == 'run':
                return run(args.name, foreground=args.foreground)
            if action == 'logs':
                return logs(args.name, lines=args.lines)
            return globals()[action](args.name)
        parser.set_defaults(handler=handle)
