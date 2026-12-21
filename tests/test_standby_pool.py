#!/usr/bin/env python3
"""Check the standby controller with local Slurm command doubles."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


HARNESS = Path(__file__).resolve().parents[1]
SCHEDULER = r"""
import json
import os
import pwd
import sys
import time
from pathlib import Path

root = Path(os.environ['SCHEDULER_ROOT'])
queue = root / 'queue'
args = sys.argv[1:]
assert not any(key.startswith(('SLURM_', 'SBATCH_', 'SQUEUE_')) for key in os.environ)
program = Path(sys.argv[0]).name
if program == 'squeue':
    if os.environ.get('QUERY_FAILED'):
        sys.exit(1)
    if queue.exists():
        print(queue.read_text(), end='')
elif program == 'scontrol':
    metadata = root / f'metadata-{args[-1]}'
    if not metadata.exists():
        sys.exit(1)
    record = json.loads(metadata.read_text())
    if args[:3] == ['-o', 'show', 'job']:
        print(' '.join(f'{key}={value}' for key, value in record.items()))
    elif len(args) == 2 and args[0] == 'release':
        assert record['Reason'] == 'JobHeldUser'
        with (root / 'releases').open('a') as output:
            print(args[-1], file=output)
        if not os.environ.get('RELEASE_NOT_APPLIED'):
            record.update(Priority='1', Reason='Priority')
            metadata.write_text(json.dumps(record))
        if os.environ.get('RELEASE_LOST'):
            sys.exit(1)
    else:
        sys.exit(2)
else:
    assert '--hold' in args and '--nodes=1' in args and '--ntasks=1' in args
    log = root / 'calls'
    prior = log.read_text().splitlines() if log.exists() else []
    job = 100 + len(prior)
    comment = next(arg.removeprefix('--comment=') for arg in args if arg.startswith('--comment='))
    with log.open('a') as output:
        print(comment, file=output)
    while (root / 'block').exists():
        time.sleep(0.02)
    if not os.environ.get('ABSENT'):
        opts = dict(arg.split('=', 1) for arg in args if arg.startswith('--') and '=' in arg)
        name, part, qos, cpus = (args[args.index(key) + 1] for key in ('-J', '-p', '-q', '-c'))
        gpu = opts.get('--gres', 'gpu:0').split(':')[1]
        gres = f',gres/gpu={gpu}' if gpu != '0' else ''
        record = dict(JobId=str(job), JobName=name, Partition=part, QOS=qos, Comment=comment,
                      UserId=f'{pwd.getpwuid(os.geteuid()).pw_name}({os.geteuid()})',
                      Account=opts.get('--account', 'fixture-account'), JobState='PENDING',
                      Priority='0', Reason='JobHeldUser', ReqNodeList=opts.get('--nodelist', '(null)'),
                      NumCPUs=cpus, NumNodes='1-1', NumTasks='1', Requeue='1', ReqTRES=f'cpu={cpus},node=1{gres}')
        update = os.environ.get('MISMATCH')
        if update:
            key, val = update.split('=', 1)
            record[key] = val
        (root / f'metadata-{job}').write_text(json.dumps(record))
        with queue.open('a') as output:
            print(job, name, part, qos, comment, sep='|', file=output)
    if os.environ.get('LOST'):
        sys.exit(1)
    print(job)
"""


class StandbyPool(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        for name in ('sbatch', 'squeue', 'scontrol'):
            path = self.bin / name
            path.write_text(f'#!{sys.executable}\n{SCHEDULER}')
            path.chmod(0o700)
        self.env = dict(os.environ, PATH=f'{self.bin}:{os.environ["PATH"]}',
                        SCHEDULER_ROOT=str(self.root), SBATCH_ACCOUNT='foreign',
                        SLURM_CLUSTERS='foreign', SQUEUE_USERS='foreign')
        self.command = [sys.executable, HARNESS / 'lib/standby-pool.py', '--root', self.root,
                        '--script', HARNESS / 'lib/standby.sh', '--states', 'PD,R,RQ', '--signal', 'B:USR1@120']
        self.calls = self.root / 'calls'
        self.releases = self.root / 'releases'
        self.state = self.root / '.standby-pool'

    def tier(self, want, name='standby'):
        return ['--tier', name, str(want), 'preempt', 'preempt_cpu_qos', '0', '1', '00:05:00']

    def run_pool(self, *args, **env):
        return subprocess.run([*self.command, *args], env=dict(self.env, **env),
                              capture_output=True, text=True, timeout=8)

    def test_concurrent_submitter_counts_existing_capacity(self):
        block = self.root / 'block'
        block.touch()
        with subprocess.Popen([*self.command, *self.tier(1)], env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as first:
            try:
                deadline = time.monotonic() + 4
                while not self.calls.exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(self.calls.exists())
                second = self.run_pool(*self.tier(1))
                self.assertIn('owns the workspace standby lease', second.stderr)
            finally:
                block.unlink()
            stdout, stderr = first.communicate(timeout=4)
            self.assertEqual(first.returncode, 0, stderr)
            self.assertIn('submitted 100', stdout)
        after = self.run_pool(*self.tier(1))
        self.assertEqual(after.returncode, 0, after.stderr)
        self.assertIn('1 alive', after.stdout)
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)
        self.assertEqual(self.releases.read_text(), '100\n')

    def test_lost_reply_has_one_exact_comment_and_blocks_next_slot(self):
        lost = self.run_pool(*self.tier(2), LOST='1')
        self.assertIn('submission outcome unknown', lost.stderr)
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)
        self.assertFalse(self.releases.exists())
        pending = json.loads((self.state / 'pending.json').read_text())
        self.assertEqual(pending['comment'], self.calls.read_text().strip())
        found = self.run_pool(*self.tier(1))
        self.assertEqual(found.returncode, 0, found.stderr)
        self.assertIn('reconciled standby 100', found.stdout)
        self.assertFalse((self.state / 'pending.json').exists())
        receipt = json.loads((self.state / f'{pending["comment"]}.json').read_text())
        self.assertEqual(receipt['job_id'], '100')
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)
        self.assertEqual(self.releases.read_text(), '100\n')

    def test_empty_queue_needs_explicit_confirmation_if_reply_was_lost(self):
        original = self.run_pool(*self.tier(1), LOST='1', ABSENT='1')
        self.assertNotEqual(original.returncode, 0)
        comment = self.calls.read_text().strip()
        blocked = self.run_pool(*self.tier(1, 'renamed'))
        self.assertIn('needs reconciliation', blocked.stderr)
        wrong = self.run_pool('--confirm-absent', 'ae-standby-' + '0' * 32)
        self.assertNotEqual(wrong.returncode, 0)
        cleared = self.run_pool('--confirm-absent', comment)
        self.assertEqual(cleared.returncode, 0, cleared.stderr)
        self.assertEqual(self.calls.read_text().splitlines(), [comment])

    def test_squeue_failure_or_malformed_rows_prevent_pool_mutations(self):
        failed = self.run_pool(*self.tier(1), QUERY_FAILED='1')
        self.assertIn('standby count is unknown', failed.stderr)
        (self.root / 'queue').write_text('not a Slurm row\n')
        malformed = self.run_pool(*self.tier(1))
        self.assertIn('standby count is unknown', malformed.stderr)
        self.assertFalse(self.calls.exists())

    def test_held_job_must_match_effective_metadata_before_release(self):
        for mismatch in ('UserId=wrong(0)', 'Reservation=reserved', 'Account=wrong', 'ReqNodeList=wrong',
                         'Priority=1', 'ReqTRES=cpu=1,node=1,gres/gpu=1', 'NumNodes=2', 'QOS=wrong'):
            with self.subTest(mismatch=mismatch):
                result = self.run_pool('--account', 'pinned', '--node', 'safe-node', *self.tier(1), MISMATCH=mismatch)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertFalse(self.releases.exists())
                (self.state / 'pending.json').unlink()
                (self.root / 'queue').unlink()
        accepted = self.run_pool('--account', 'pinned', '--node', 'safe-node', *self.tier(1))
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual(self.releases.read_text(), '108\n')

    def test_release_reply_loss_reconciles_without_another_mutation(self):
        lost = self.run_pool(*self.tier(2), RELEASE_LOST='1')
        self.assertIn('release outcome unknown', lost.stderr)
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)
        reconciled = self.run_pool(*self.tier(1))
        self.assertEqual(reconciled.returncode, 0, reconciled.stderr)
        self.assertIn('reconciled standby 100', reconciled.stdout)
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)
        self.assertEqual(self.releases.read_text(), '100\n')

    def test_release_without_scheduler_effect_pauses_after_one_attempt(self):
        result = self.run_pool(*self.tier(2), RELEASE_LOST='1', RELEASE_NOT_APPLIED='1')
        self.assertIn('release outcome unknown', result.stderr)
        blocked = self.run_pool(*self.tier(2))
        self.assertIn('release remains unconfirmed', blocked.stderr)
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)
        self.assertEqual(self.releases.read_text(), '100\n')

    def test_pool_counts_exact_route_only_and_rejects_duplicate_tiers(self):
        duplicate = self.run_pool(*self.tier(1), *self.tier(2))
        self.assertIn('unique job names', duplicate.stderr)
        self.assertFalse(self.calls.exists())
        (self.root / 'queue').write_text('66|standby|preempt|wrong-qos|legacy\n')
        result = self.run_pool(*self.tier(1))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('0 alive, want 1', result.stdout)
        self.assertEqual(self.releases.read_text(), '100\n')


if __name__ == '__main__':
    unittest.main(verbosity=2)
