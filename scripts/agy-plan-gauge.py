#!/usr/bin/env python3
"""Read an Antigravity account's displayed limits via official `agy`; never open a credential store or infer tokens."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess

from native_usage import parse_antigravity


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--binary', required=True)
    p.add_argument('--account', required=True)
    p.add_argument('--home', help='Optional isolated HOME directory for a secondary account sign-in')
    p.add_argument('--timeout', type=float, default=12.0)
    args = p.parse_args()
    binary = str(Path(args.binary).expanduser())
    env = dict(os.environ)
    if args.home:
        env['HOME'] = str(Path(args.home).expanduser())

    def run(*cmd):
        proc = subprocess.run([binary, *cmd], capture_output=True, text=True, timeout=args.timeout,
                              stdin=subprocess.DEVNULL, env=env)
        if proc.returncode:
            raise ValueError('CLI unavailable')
        return proc.stdout

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_status = pool.submit(run, 'login', '--status')
            f_usage = pool.submit(run, 'usage', '--json')
            status_out = f_status.result()
            usage_out = f_usage.result()
        if f'Signed in as {args.account} (Google OAuth).' not in status_out.splitlines():
            raise ValueError('different account')
        snapshot = parse_antigravity(usage_out)
        if not snapshot or not snapshot.get('available'):
            raise ValueError('missing limits')
        for row in snapshot.get('idle_windows', {}).values():
            row['reset_unknown'] = True
    except (OSError, ValueError, subprocess.TimeoutExpired):
        snapshot = {'available': False, 'source': 'antigravity-cli', 'reason': 'Expected Google-account CLI quota unavailable'}
    print(json.dumps(snapshot))


if __name__ == '__main__':
    main()
