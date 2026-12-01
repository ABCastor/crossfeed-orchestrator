#!/usr/bin/env python3
import io
import json
import os
from types import SimpleNamespace
from unittest.mock import patch
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import studio_repo


# BR-STUDIO-001 · BR-DATA-001
class StudioLane(unittest.TestCase):
    def command(self, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / 'crossfeed_cli.py'), *args],
                              capture_output=True, text=True, timeout=20)

    def test_explicit_and_discoverable(self):
        self.assertIn('studio-repo', self.command('--help').stdout)
        help_text = self.command('studio-repo', '--help').stdout
        for flag in ('--local-repo', '--share', '--expect-model', '--data-class {public,code,private}'):
            self.assertIn(flag, help_text)

    def test_snapshot_contains_only_reviewed_commit_blob(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            src = base / 'private'; src.mkdir()
            git = ['git', '-c', 'core.hooksPath=/dev/null']
            env = {'PATH': '/usr/bin:/bin', 'HOME': t, 'GIT_CONFIG_NOSYSTEM': '1'}
            def run(*cmd):
                return subprocess.check_output([*git, *cmd], cwd=src, env=env, text=True).strip()
            run('init', '-q', '--template=')
            (src / 'allowed.py').write_text('port = 4329\n')
            (src / 'other.txt').write_text('not approved')
            (src / 'link.py').symlink_to('other.txt')
            run('add', '.'); run('-c', 'user.email=a@example.invalid', '-c', 'user.name=Fixture', 'commit', '-qm', 'fixture')
            oid = run('rev-parse', 'HEAD:allowed.py')
            (src / 'allowed.py').write_text('not approved either')
            root = base / 'shared'
            studio_repo.scoped_snapshot(src, ['allowed.py=' + oid], root, git, env)
            self.assertEqual('port = 4329\n', (root / 'allowed.py').read_text())
            self.assertEqual({'.git', 'allowed.py'}, {p.name for p in root.iterdir()})
            for i, spec in enumerate(('other.txt=' + oid, '../allowed.py=' + oid, 'link.py=' + run('rev-parse', 'HEAD:link.py'))):
                with self.assertRaises(ValueError):
                    studio_repo.scoped_snapshot(src, [spec], base / str(i), git, env)

    def test_unscoped_private_or_local_never_starts(self):
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / 'run'
            for repo, cls in [('owner/project', 'private'), ('owner/project', 'code'), ('/tmp/repo', 'public')]:
                result = self.command('studio-repo', '--repo', repo, '--data-class', cls,
                                      '--prompt-file', __file__, '--run-dir', str(out))
                self.assertNotEqual(0, result.returncode)
                self.assertFalse(out.exists())

    def test_watcher_refusal_or_success_reaches_caller_without_substitution(self):
        for status in (2, 0):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as t:
                base = Path(t)
                (base / 'question').write_text('Which port?')
                out = base / 'run'
                args = SimpleNamespace(repo='example/public', data_class='public', run_dir=out,
                                       prompt_file=base / 'question', gws_config=None)
                routes = []
                def execute(argv, **kwargs):
                    if 'clone' in argv:
                        self.assertEqual('0', kwargs['env']['GIT_TERMINAL_PROMPT'])
                        Path(argv[-1]).mkdir()
                    elif 'gws' in argv:
                        initial = (out / 'initial.txt').read_text()
                        (kwargs['cwd'] / 'saved.json').write_text(json.dumps({'chunkedPrompt': {
                            'chunks': [{'role': 'user', 'text': initial}]}}))
                    else:
                        routes.append(argv[:3])
                        self.assertEqual(['crossfeed-chat', 'studio', 'watch'], argv[:3])
                        if not status:
                            Path(argv[-1]).write_text('4329')
                    return subprocess.CompletedProcess(argv, status)
                with patch.dict(os.environ, {'CROSSFEED_CHAT_DIR': ''}), patch('studio_repo.shutil.which', side_effect=lambda n:n), \
                        patch('studio_repo.vault_guard.jail_status', return_value=('none', '')), \
                        patch('studio_repo.sp.check_output', side_effect=['aaaa', 'issued task']), \
                        patch('studio_repo.sp.run', side_effect=execute), \
                        patch('studio_repo.run_identity.append') as ledger, patch('sys.stdin', io.StringIO('https://aistudio.google.com/prompts/abcdefghij\n')):
                    self.assertEqual(status, studio_repo.run(args))
                ledger.assert_called_once()
                self.assertIsNone(ledger.call_args.args[0]['actual_model'])
                self.assertEqual(1, len(routes))
                self.assertEqual(not status, (out / 'answer.md').exists())
                self.assertEqual('completed' if not status else 'not-completed', json.loads((out / 'receipt.json').read_text())['status'])

    def test_fresh_bound_chat_only(self):
        prompt = 'public question with unique task id'
        user = {'role': 'user', 'text': prompt}
        def saved(chunks):
            return {'chunkedPrompt': {'chunks': chunks}, 'runSettings': {'model': 'models/example'}}
        self.assertEqual('models/example', studio_repo.observed(saved([user]), prompt))
        for chunks in [[], [dict(user, text='wrong question')], [user, user]]:
            with self.assertRaises(ValueError):
                studio_repo.observed(saved(chunks), prompt)
        self.assertEqual('abcdefghij', studio_repo.chat_id('https://aistudio.google.com/u/2/prompts/abcdefghij'))
        for url in ['https://aistudio.google.com.evil.test/prompts/abcdefghij', 'https://aistudio.google.com/prompts/new_chat']:
            with self.assertRaises(ValueError):
                studio_repo.chat_id(url)


if __name__ == '__main__':
    unittest.main()
