import json
from pathlib import Path
import tempfile
import unittest
from polystrata_tui.presets import PresetStore, resolve


class PresetTests(unittest.TestCase):
    def test_preset_persists_only_overrides_and_inherits_current_setup(self):
        with tempfile.TemporaryDirectory() as root:
            setup = Path(root) / 'setup.json'
            setup.write_text(json.dumps({'exe': '/engine', 'args': ['--max-context', '4096'], 'port': 8080}))
            store = PresetStore(Path(root) / 'presets')
            store.create('work', 'model', {'port': 9000})
            preset = PresetStore(store.directory).show('work')
            self.assertEqual(preset['overrides'], {'port': 9000})
            setup.write_text(json.dumps({'exe': '/engine', 'args': ['--max-context', '8192'], 'port': 8081}))
            config = resolve(preset, {'model': setup})
            self.assertEqual(config['args'], ['--max-context', '8192'])
            self.assertEqual(config['port'], 9000)

    def test_native_flags_and_reset_follow_user_args_precedence(self):
        with tempfile.TemporaryDirectory() as root:
            setup = Path(root) / 'setup.json'
            setup.write_text(json.dumps({'exe': '/engine', 'args': ['--pack', '/pack', '--ctx', '4096'],
                                         'user_args': ['--max-context', '2048', '--kv', 'int8']}))
            store = PresetStore(Path(root) / 'presets')
            store.create('work', 'm', {'context': 8192, 'kv': 'q4_0'}, '--max-context 16384 --control-vector-layer-range 4 44')
            cfg = resolve(store.show('work'), {'m': setup})
            self.assertEqual(cfg['args'], ['--pack', '/pack', '--kv', 'q4_0', '--max-context', '16384', '--control-vector-layer-range', '4', '44'])
            store.edit('work', reset=['context', 'kv', 'raw_flags'])
            self.assertEqual(resolve(store.show('work'), {'m': setup})['user_args'], ['--max-context', '2048', '--kv', 'int8'])

    def test_validation_duplicate_and_corrupt_presets(self):
        with tempfile.TemporaryDirectory() as root:
            store = PresetStore(root)
            for overrides in ({'port': 0}, {'port': True}, {'context': 0}, {'sampling.top_p': 0},
                              {'sampling.temperature': float('nan')}, {'unknown': 1}, {'kv': 'q4'}):
                with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                    store.create('invalid', 'm', overrides)
            for name in ('../escape', '', '/absolute'):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    store.create(name, 'm')
            store.create('work', 'm', {'port': 9000})
            with self.assertRaises(FileExistsError):
                store.create('work', 'other')
            with self.assertRaises(ValueError):
                store.edit('work', {'port': 99999})
            self.assertEqual(store.show('work')['overrides'], {'port': 9000})
            self.assertEqual([p['name'] for p in store.list()], ['work'])
            Path(root, 'broken.json').write_text('{')
            with self.assertRaises(ValueError):
                store.list()

    def test_cli_handlers_and_invalid_edit_preserve_saved_data(self):
        import argparse
        from polystrata_tui.presets import add_commands
        with tempfile.TemporaryDirectory() as root:
            setup = Path(root) / 'setup.json'
            setup.write_text(json.dumps({'exe': '/engine', 'args': [], 'vision': {'model': '/vision'},
                                         'sampling': {'top_p': 0.9}}))
            parser = argparse.ArgumentParser()
            add_commands(parser.add_subparsers())
            def run(*argv):
                args = parser.parse_args(['presets', '--presets-dir', str(Path(root) / 'presets'), *argv])
                args.installed_models = {'m': setup}
                result = args.handler(args)
                json.dumps(result, allow_nan=False)
                return result
            run('create', 'work', '--model', 'm', '--set', 'sampling.temperature=0.5')
            self.assertEqual(run('show', 'work', '--effective')['sampling'], {'top_p': 0.9, 'temperature': 0.5})
            with self.assertRaises(ValueError):
                run('edit', 'work', '--set', 'lazy_load=true')
            self.assertEqual(run('show', 'work')['overrides'], {'sampling.temperature': 0.5})
            run('edit', 'work', '--reset', 'sampling.temperature', '--set', 'port=9000')
            self.assertEqual(run('list')[0]['overrides'], {'port': 9000})
            self.assertTrue(run('settings', '--search', 'cache'))
            with self.assertRaises(ValueError):
                run('create', 'missing', '--model', 'absent')
            self.assertEqual(len(run('list')), 1)

    def test_resolution_reports_missing_and_malformed_models(self):
        with tempfile.TemporaryDirectory() as root:
            store = PresetStore(Path(root) / 'presets')
            preset = store.create('work', 'm')
            with self.assertRaises(ValueError):
                resolve(preset, {})
            setup = Path(root) / 'setup.json'
            for document in ([], {'args': []}, {'exe': '/engine', 'args': [1]}):
                setup.write_text(json.dumps(document))
                with self.subTest(document=document), self.assertRaises(ValueError):
                    resolve(preset, {'m': setup})
            with self.assertRaises(OSError):
                resolve(preset, {'m': Path(root) / 'absent.json'})

    def test_settings_include_searchable_raw_engine_flags(self):
        from polystrata_tui.presets import settings
        self.assertEqual(settings('raw_flags'), [{'key': 'raw_flags', 'group': 'advanced', 'type': 'argv', 'constraints': []}])

    def test_hand_edits_to_native_args_keep_native_precedence(self):
        with tempfile.TemporaryDirectory() as root:
            setup = Path(root) / 'setup.json'
            setup.write_text(json.dumps({'exe': '/engine', 'args': ['--max-context', '8192'],
                                         'args_written': ['--max-context', '4096'],
                                         'user_args': ['--max-context', '2048']}))
            preset = PresetStore(Path(root) / 'presets').create('work', 'm')
            self.assertEqual(resolve(preset, {'m': setup})['args'], ['--max-context', '8192'])
