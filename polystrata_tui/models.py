"""Installed model discovery and explicit, never-starting native setup."""

import json
import os
from pathlib import Path
import subprocess
import sys


def terminal() -> Path:
    return (Path(os.environ.get('POLYSTRATA_HOME') or Path.home() / 'PolyStrata')
            .expanduser().resolve() / 'terminal')


def installed() -> dict[str, Path]:
    found = {}
    for config in sorted(terminal().glob('strata-*.json')):
        data = json.loads(config.read_text())
        if isinstance(data, dict) and isinstance(data.get('exe'), str) and isinstance(data.get('args'), list):
            found[config.stem.removeprefix('strata-')] = config
    return found


def execute(command: list[str], *, capture=True) -> dict:
    result = subprocess.run(command, stdin=subprocess.DEVNULL if capture else None, capture_output=capture, text=True)
    if result.returncode:
        raise RuntimeError(f'native command failed ({result.returncode}): '
                           f'{(result.stderr or result.stdout or "see terminal output").strip()}')
    return {'returncode': result.returncode, 'stdout': result.stdout, 'stderr': result.stderr}


def native(arguments: list[str], *, capture=True) -> dict:
    if arguments and arguments[0] == '--':
        arguments = arguments[1:]
    if not arguments:
        raise ValueError('native requires a PolyStrata command (for example status or tune --help)')
    return execute([*native_command(), *arguments], capture=capture)

def native_command():
    root = terminal()
    script = root / 'strata.py'
    if not script.is_file():
        raise RuntimeError(f'native command not installed: {script}; install PolyStrata first')
    python = next((p for p in (root / '.venv/bin/python', root / 'python/bin/python3')
                   if p.is_file() and os.access(p, os.X_OK)), Path(sys.executable))
    return [str(python), str(script)]


def install(family: str, model: str, gguf_dir: str | None = None) -> dict:
    command = ['polystrata', '--setup', '--yes', '--no-start', '--family', family, '--model', model]
    if gguf_dir is not None:
        folder = Path(gguf_dir).expanduser().resolve()
        if not folder.is_dir() or not any(folder.glob('*.gguf')):
            raise ValueError(f'GGUF directory must contain .gguf files: {folder}')
        command.extend(['--gguf-dir', str(folder)])
    result = execute(command)
    result['models'] = {key: str(path) for key, path in installed().items()}
    return result


def import_gguf(path: str) -> dict:
    source = Path(path).expanduser().resolve()
    if not (source.is_file() and source.suffix.lower() == '.gguf' or
            source.is_dir() and any(source.glob('*.gguf'))):
        raise ValueError(f'expected a local GGUF file or directory of shards: {source}')
    # Native header inspection selects the family and size, unlike --gguf-dir
    # alone which can fall back to a recommended download for unknown filenames.
    result = execute(['polystrata', '--setup', '--yes', '--no-start', '--custom-gguf', str(source)])
    result['models'] = {key: str(config) for key, config in installed().items()}
    return result


def add_commands(subparsers):
    parser = subparsers.add_parser('models', help='list, install or import models without starting a server')
    commands = parser.add_subparsers(dest='models_command', required=True)
    listing = commands.add_parser('list', help='list installed native run configs')
    listing.set_defaults(handler=lambda args: {'models': {k: str(v) for k, v in installed().items()}})
    installing = commands.add_parser('install', help='install a supported native family and model')
    installing.add_argument('--family', required=True)
    installing.add_argument('--model', required=True)
    installing.add_argument('--gguf-dir', help='reuse all shards in this directory')
    installing.set_defaults(handler=lambda args: install(args.family, args.model, args.gguf_dir))
    importing = commands.add_parser('import', help='inspect and prepare a local GGUF file or folder of shards')
    importing.add_argument('path')
    importing.set_defaults(handler=lambda args: import_gguf(args.path))
