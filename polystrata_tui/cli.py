"""Shared CLI foundation: handlers return JSON-serializable results."""

import argparse
import json
import sys

from . import __version__, models, presets, runtime


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        from . import tui
        return tui.main()
    # Accept the output switch at any command depth; after -- it belongs to native.
    boundary = argv.index('--') if '--' in argv else len(argv)
    as_json = '--json' in argv[:boundary]
    argv = [arg for i, arg in enumerate(argv) if not (i < boundary and arg == '--json')]
    parser = Parser(prog='polystrata-tui', description='PolyStrata control panel CLI; commands never launch implicitly.')
    parser.add_argument('--version', action='version', version=__version__)
    parser.add_argument('--json', action='store_true', help='emit JSON (accepted at any command depth)')
    commands = parser.add_subparsers(dest='command', required=True)
    models.add_commands(commands)
    presets.add_commands(commands)
    runtime.add_commands(commands)
    native = commands.add_parser('native', help='explicitly run a native strata command; use -- before its arguments')
    native.add_argument('arguments', nargs=argparse.REMAINDER)
    native.set_defaults(handler=lambda args: models.native(args.arguments, capture=as_json))
    try:
        args = parser.parse_args(argv)
        if as_json and getattr(args, 'foreground', False):
            raise ValueError('--json cannot be combined with --foreground; omit --json for an attached terminal, or omit --foreground for a background launch')
        result = args.handler(args)
        if args.command == 'native' and not as_json:
            return 0
        print(json.dumps(result, indent=None if as_json else 2))
        return 0
    except KeyboardInterrupt:
        if as_json:
            print(json.dumps({'error': 'interrupted'}))
        return 130
    except (ValueError, RuntimeError, OSError, TypeError) as exc:
        if as_json:
            print(json.dumps({'error': str(exc)}))
        else:
            print(f'polystrata-tui: {exc}', file=sys.stderr)
        return 1
