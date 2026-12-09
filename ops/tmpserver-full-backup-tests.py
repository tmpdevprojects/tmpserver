#!/usr/bin/env python3
import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import os
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SCRIPT = Path(__file__).with_name('tmpserver-full-backup')
sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader('tmpserver_full_backup', str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
b = importlib.util.module_from_spec(spec)
loader.exec_module(b)

class BackupTests(unittest.TestCase):
    def test_mount_uuid_and_inode_fail_closed(self):
        hdd = [b.HDD, '/dev/fake1', 'fuseblk', '8:1']
        cloud = [b.CLOUD, '/dev/fake1[/tmpserver-cloud]', 'fuseblk', '8:1']
        def fake_row(path):
            return hdd if path == b.HDD else cloud
        stat1 = SimpleNamespace(st_mode=0o040755, st_dev=12, st_ino=4)
        stat2 = SimpleNamespace(st_mode=0o040755, st_dev=12, st_ino=5)
        with mock.patch.object(b, 'row', side_effect=fake_row), \
             mock.patch.object(b, 'command', side_effect=lambda *x: b.UUID if x[2] == 'UUID' else 'ntfs'), \
             mock.patch.object(b.os, 'stat', side_effect=[stat1, stat2]):
            with self.assertRaises(b.Refusal):
                b.verify_cloud()
        with mock.patch.object(b, 'row', side_effect=fake_row), \
             mock.patch.object(b, 'command', return_value='WRONG'):
            with self.assertRaises(b.Refusal):
                b.verify_cloud()
        with mock.patch.object(b, 'row', side_effect=b.Refusal('no bind')):
            with self.assertRaises(b.Refusal):
                b.verify_cloud()

    def test_no_follow_and_no_clobber(self):
        with tempfile.TemporaryDirectory() as t:
            parent = os.open(t, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.symlink('/tmp', Path(t) / 'evil')
                with self.assertRaises(OSError):
                    b.open_dir_at(parent, 'evil')
                (Path(t) / 'existing').write_text('keep')
                with self.assertRaises(FileExistsError):
                    b.make_temp(parent, 'existing')
                (Path(t) / 'pending').write_text('new')
                with self.assertRaises(FileExistsError):
                    b.rename_noreplace(parent, 'pending', 'existing')
                self.assertEqual((Path(t) / 'existing').read_text(), 'keep')
                b.rename_noreplace(parent, 'pending', 'published')
                self.assertEqual((Path(t) / 'published').read_text(), 'new')
                self.assertFalse((Path(t) / 'pending').exists())
            finally:
                os.close(parent)

    def test_snapshot_stale_or_checksum_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root / b.SNAP).mkdir()
            name = 'minecraft-20261209T090000+0000.tar.gz'
            path = root / b.SNAP / name
            with tarfile.open(path, 'w:gz') as tf:
                info = tarfile.TarInfo('world'); info.size = 1
                tf.addfile(info, io.BytesIO(b'x'))
            (root / b.SNAP / (name + '.sha256')).write_text('0' * 64 + '  ' + name + '\n')
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                with self.assertRaises(b.Refusal):
                    b.open_snapshot(fd)
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                (root / b.SNAP / (name + '.sha256')).write_text(digest + '  ' + name + '\n')
                old = time.time() - b.MAX_SNAPSHOT_AGE - 5
                os.utime(path, (old, old))
                with self.assertRaises(b.Refusal):
                    b.open_snapshot(fd)
            finally:
                os.close(fd)

    @unittest.skipUnless(os.geteuid() == 0, 'test needs root for key ownership')
    def test_full_pipeline_encryption_wal_and_no_recursion(self):
        with tempfile.TemporaryDirectory() as t:
            top = Path(t)
            root = top / 'root'
            cloud = top / 'cloud'
            keydir = top / 'key'
            root.mkdir(); cloud.mkdir()
            dbpath = root / 'var/lib/tmpserver-auth/auth.sqlite3'
            dbpath.parent.mkdir(parents=True)
            db = sqlite3.connect(dbpath)
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE accounts(secret TEXT)')
            db.execute('INSERT INTO accounts VALUES (?)', ('super-private-WAL-value',))
            db.commit()
            self.assertTrue(Path(str(dbpath) + '-wal').exists())
            (root / 'config-secret').write_text('root-config-secret')
            (cloud / 'user-document').write_text('cloud-secret')
            prior = cloud / b.DEST / 'preexisting'
            prior.mkdir(parents=True)
            (prior / 'keep').write_text('unchanged')
            snaps = cloud / b.SNAP
            snaps.mkdir()
            snap_name = 'minecraft-20261209T090000+0000.tar.gz'
            with tarfile.open(snaps / snap_name, 'w:gz') as tf:
                data = b'compose-secret'
                info = tarfile.TarInfo('compose.yml'); info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
            digest = hashlib.sha256((snaps / snap_name).read_bytes()).hexdigest()
            (snaps / (snap_name + '.sha256')).write_text(digest + '  ' + snap_name + '\n')
            original_scan = b.scan_and_snapshot
            def scan(stage, allowed, blocked):
                return original_scan(stage, allowed, blocked, root=str(root))
            def fake_metadata(stage):
                p = Path(stage) / 'metadata' / 'packages.tsv'
                p.parent.mkdir()
                p.write_text('fixture-package\n')
                return [str(p)]
            with mock.patch.multiple(b, CLOUD=str(cloud), KEYDIR=str(keydir), KEY=str(keydir / 'backup.key'),
                                     AUTH=str(dbpath), EXCLUDED=()), \
                 mock.patch.object(b, 'activate_cloud'), \
                 mock.patch.object(b, 'verify_cloud', side_effect=lambda: os.stat(cloud)), \
                 mock.patch.object(b, 'allowed_mounts', return_value=({'/'}, set())), \
                 mock.patch.object(b, 'scan_and_snapshot', side_effect=scan), \
                 mock.patch.object(b, 'metadata', side_effect=fake_metadata), \
                 contextlib.redirect_stdout(io.StringIO()):
                b.init_key()
                key = (keydir / 'backup.key').read_bytes()
                with self.assertRaises(FileExistsError):
                    b.init_key()
                self.assertEqual((keydir / 'backup.key').read_bytes(), key)
                b.backup()
                runs = [p for p in (cloud / b.DEST).iterdir() if p.name != 'preexisting']
                self.assertEqual(len(runs), 1)
                run = runs[0]
                self.assertTrue((run / 'COMPLETE').is_file())
                self.assertEqual((prior / 'keep').read_text(), 'unchanged')
                for line in (run / 'SHA256SUMS').read_text().splitlines():
                    value, name = line.split('  ')
                    self.assertEqual(hashlib.sha256((run / name).read_bytes()).hexdigest(), value)
                    self.assertNotIn(b'secret', (run / name).read_bytes())
                def members(name):
                    raw = subprocess.check_output(['gpg', '--batch', '--pinentry-mode', 'loopback',
                        '--passphrase-file', str(keydir / 'backup.key'), '--decrypt', str(run / name)],
                        stderr=subprocess.DEVNULL)
                    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as tf:
                        return {x.name: tf.extractfile(x).read() if x.isfile() else b'' for x in tf.getmembers()}
                system = members('server.tar.gz.gpg')
                name = str(dbpath).lstrip('/')
                self.assertIn(name, system)
                self.assertNotIn(name + '-wal', system)
                recovered = top / 'recovered.sqlite3'
                recovered.write_bytes(system[name])
                rdb = sqlite3.connect(recovered)
                self.assertEqual(rdb.execute('SELECT secret FROM accounts').fetchone()[0], 'super-private-WAL-value')
                rdb.close()
                self.assertEqual(system[str(root / 'config-secret').lstrip('/')], b'root-config-secret')
                self.assertIn('tmpserver-full-backup-metadata/packages.tsv', system)
                c = members('cloud.tar.gz.gpg')
                self.assertEqual(c['user-document'], b'cloud-secret')
                self.assertFalse(any(b.DEST in name or b.SNAP in name for name in c))
                self.assertEqual(members('minecraft.tar.gz.gpg')['compose.yml'], b'compose-secret')
            db.close()

if __name__ == '__main__':
    unittest.main(verbosity=2)
