"""Explicit Google AI Studio browser lane. No API credentials, model selection or fallback."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess as sp
import sys
import tempfile
from pathlib import Path

import vault_guard


def chat_id(url):
    found = re.fullmatch(r'https://aistudio\.google\.com/(?:u/[0-9]+/)?prompts/([A-Za-z0-9_-]{10,128})(?:\?[^#\s]*)?', url)
    if not found:
        raise ValueError('Expected the saved AI Studio chat URL, not a new-chat page or a Drive search.')
    return found[1]


def observed(data, initial):
    users = [c for c in data.get('chunkedPrompt', {}).get('chunks', []) if c.get('role') == 'user']
    if len(users) != 1 or users[0].get('text', '').strip() != initial.strip():
        raise ValueError('The saved chat does not contain exactly this run’s initial user turn. Nothing submitted.')
    model = data.get('runSettings', {}).get('model', '')
    return model if isinstance(model, str) and re.fullmatch(r'[A-Za-z0-9./:_-]{1,150}', model) else None


# BR-DATA-001 · BR-STUDIO-001
def run(args):
    if args.data_class != 'public' or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9_.-]*', args.repo):
        raise ValueError('Studio requires public material and a public GitHub owner/repository.')
    directory = args.run_dir.expanduser().resolve()
    brief = args.prompt_file.expanduser().resolve()
    question = brief.read_text(encoding='utf-8').strip()
    if not question or len(question) > 16000:
        raise ValueError('Supply a nonempty public question of at most 16000 characters.')
    reasons = vault_guard.check('studio', 'read-only', None, question, [str(directory)], working=[str(brief)])
    if reasons:
        raise ValueError('; '.join(reasons))
    jail, profile = vault_guard.jail_status()
    if jail == 'refuse':
        raise ValueError(profile)
    wrap = [vault_guard.SANDBOX_EXEC, '-p', profile] if jail == 'ok' else []
    checkout = os.environ.get('CROSSFEED_CHAT_DIR')
    bridge = ([shutil.which('node'), str(Path(checkout).expanduser().resolve() / 'src/cli.ts')] if checkout
              else [shutil.which('crossfeed-chat')])
    if not bridge[0] or checkout and not Path(bridge[1]).is_file() or not shutil.which('gws'):
        raise ValueError('Install Crossfeed Chat and gws, or set CROSSFEED_CHAT_DIR to its trusted checkout.')
    directory.mkdir(mode=0o700, exist_ok=False)
    task = 'cf-' + secrets.token_hex(10)
    receipt = {'lane': 'studio-repo', 'provider': 'google-ai-studio', 'mode': 'read-only', 'task': task,
               'repo': args.repo, 'model_setting': None, 'quota': 'unknown', 'status': 'not-completed'}
    try:
        with tempfile.TemporaryDirectory() as temp:
            scratch = Path(temp).resolve()
            root = scratch / args.repo.split('/')[1]
            # Never grant a public prompt access to a local working copy or to Git credentials.
            git_env = {'PATH': '/usr/bin:/bin', 'HOME': str(scratch), 'GIT_TERMINAL_PROMPT': '0',
                       'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull}
            git = ['git', '-c', 'credential.helper=', '-c', 'core.hooksPath=' + os.devnull]
            sp.run([*git, 'clone', '--quiet', '--depth=1', '--template=', 'https://github.com/' + args.repo + '.git', str(root)],
                   cwd=scratch, env=git_env, stdin=sp.DEVNULL, check=True, timeout=120)
            receipt['revision'] = sp.check_output([*git, 'rev-parse', 'HEAD'], cwd=root, env=git_env, text=True).strip()
            cmd = [*wrap, *bridge, 'studio']
            flags = ['--root', str(root), '--task', task]
            initial = sp.check_output([*cmd, 'instructions', *flags], text=True, timeout=30).strip() + '\n\n' + question
            (directory / 'initial.txt').write_text(initial, encoding='utf-8')
            print(f'In a NEW AI Studio chat on the paired account with no paid API key, paste {directory}/initial.txt as one message and press Run ONCE. Leave that tab open. When saved, enter its URL:', flush=True)
            drive = chat_id(sys.stdin.readline().strip())
            env = dict(os.environ)
            if args.gws_config:
                env['GOOGLE_WORKSPACE_CLI_CONFIG_DIR'] = str(args.gws_config.expanduser().resolve())
            sp.run([*wrap, 'gws', 'drive', 'files', 'get', '--params', json.dumps({'fileId': drive, 'alt': 'media'}),
                    '--output', 'saved.json'], cwd=scratch, env=env, stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=60, check=True)
            receipt['model_setting'] = observed(json.loads((scratch / 'saved.json').read_text()), initial)
            receipt['drive'] = drive
            with (directory / 'watch.log').open('x') as log:
                result = sp.run([*cmd, 'watch', *flags, '--drive', drive, '--out', str(scratch / 'answer')], cwd=scratch,
                                env=env, stdout=log, timeout=1800)
            receipt['exit'] = result.returncode
            if result.returncode:
                return result.returncode
            answer = (scratch / 'answer').read_text().strip()
            if not answer:
                raise ValueError('Studio completed without a saved answer.')
            (directory / 'answer.md').write_text(answer + '\n')
            receipt['status'] = 'completed'
            print(directory / 'answer.md')
            return 0
    except (sp.SubprocessError, KeyboardInterrupt) as exc:
        print(f'Studio stopped ({type(exc).__name__}); no fallback.', file=sys.stderr)
        return 2
    finally:
        (directory / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
