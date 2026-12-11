"""Destructive-operation tests use temporary fixtures only."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

spec = importlib.util.spec_from_file_location('versioning', Path(__file__).resolve().parents[1] / 'versioning.py')
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='sleepgate-retention-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project, self.install = self.root / 'project', self.root / 'install'
        (self.install / 'backups').mkdir(parents=True)
        (self.project / 'verification').mkdir(parents=True)
        (self.project / 'releases').mkdir()
        self.entries = [{'version': version, 'git_commit': 'commit-' + version, 'exe_sha256': 'exe-' + version}
                        for version in ['0.2.0', '0.2.7', '0.2.8', '0.3.0', '0.3.1']]
        self.receipts = {e['version']: dict(e, published=True, remote_download_verified=True,
                                          self_check={'passed': True}) for e in self.entries}
        self.remote = {'passed': True, 'versions': [dict(e, passed=True) for e in self.entries]}
        self.deployment = {'passed': True, 'version': '0.3.1', 'exe_sha256': 'exe-0.3.1'}
        self.registry = []
        self.backup('old-0.2.7', '0.2.7')
        self.backup('a-0.2.8', '0.2.8')
        self.backup('b-0.3.0', '0.3.0')

    def backup(self, name, version):
        path = self.install / 'backups' / name
        path.mkdir()
        (path / 'SleepGate.exe').write_bytes(version.encode())
        self.registry.append({'kind': 'backup', 'path': str(path), 'version': version,
                              'files': v.tree_hashes(path)})
        return path

    def gates(self):
        return v.check_gates(self.entries, self.receipts, self.remote, 'exe-0.3.1', self.deployment)

    def plan(self, **kwargs):
        return v.retention_plan(self.entries, self.registry, self.receipts, '0.3.1',
                                self.install, self.project, **kwargs)

    def test_success_gates(self):
        self.assertEqual(self.gates(), '0.3.1')

    def test_missing_or_failed_restore(self):
        for remote in ({}, {'passed': False}):
            with self.assertRaises(RuntimeError):
                v.check_gates(self.entries, self.receipts, remote, 'exe-0.3.1', self.deployment)

    def test_missing_tag_restore(self):
        self.remote['versions'].pop()
        with self.assertRaises(RuntimeError):
            self.gates()

    def test_restore_commit_mismatch(self):
        self.remote['versions'][0]['git_commit'] = 'wrong'
        with self.assertRaises(RuntimeError):
            self.gates()

    def test_upload_or_download_failure(self):
        for field in ('published', 'remote_download_verified'):
            with self.subTest(field=field):
                self.receipts['0.2.0'][field] = False
                with self.assertRaises(RuntimeError):
                    self.gates()
                self.receipts['0.2.0'][field] = True

    def test_release_evidence_hash_conflict(self):
        self.receipts['0.3.0']['exe_sha256'] = 'different'
        with self.assertRaises(RuntimeError):
            self.gates()

    def test_failed_self_check(self):
        self.receipts['0.3.0']['self_check']['passed'] = False
        with self.assertRaises(RuntimeError):
            self.gates()

    def test_installed_hash_conflict(self):
        with self.assertRaises(RuntimeError):
            v.check_gates(self.entries, self.receipts, self.remote, 'unknown-exe', self.deployment)

    def test_missing_acceptance(self):
        self.deployment['passed'] = False
        with self.assertRaises(RuntimeError):
            self.gates()

    def test_wrong_acceptance_hash(self):
        self.deployment['exe_sha256'] = 'changed'
        with self.assertRaises(RuntimeError):
            self.gates()

    def test_keep_two_distinct_recent_versions(self):
        plan = self.plan()
        self.assertEqual(plan['rollback_versions'], ['0.3.0', '0.2.8'])
        self.assertEqual([p['version'] for p in plan['delete']], ['0.2.7'])

    def test_duplicate_backup_does_not_take_slot(self):
        self.backup('c-0.3.0', '0.3.0')
        plan = self.plan()
        kept = [p for p in plan['preserve'] if p.get('version') == '0.3.0']
        self.assertEqual(len(kept), 1)
        self.assertTrue(kept[0]['path'].endswith('c-0.3.0'))

    def test_milestones_keep_minor_and_explicit_versions(self):
        plan = self.plan(milestones=['0.2.7'])
        self.assertEqual(plan['retained_package_versions'], ['0.2.0', '0.2.7', '0.2.8', '0.3.0', '0.3.1'])

    def test_unknown_backup_preserved(self):
        unknown = self.install / 'backups/unknown-0.1.0'
        unknown.mkdir()
        (unknown / 'unique.exe').write_bytes(b'keep')
        plan = self.plan()
        self.assertTrue(any(p['path'] == str(unknown) for p in plan['preserve']))
        self.assertFalse(any(p['path'] == str(unknown) for p in plan['delete']))

    def test_modified_backup_preserved(self):
        path = Path(self.registry[0]['path'])
        (path / 'SleepGate.exe').write_bytes(b'modified')
        self.assertTrue(any(p['path'] == str(path) for p in self.plan()['preserve']))

    def test_unknown_file_preserves_whole_backup(self):
        path = Path(self.registry[0]['path'])
        (path / 'config.json').write_text('private')
        self.assertTrue(any(p['path'] == str(path) for p in self.plan()['preserve']))

    def test_missing_rollback_prevents_all_cleanup(self):
        self.registry = [r for r in self.registry if r['version'] != '0.2.8']
        with self.assertRaises(RuntimeError):
            self.plan()

    def test_outside_boundary_rejected(self):
        path = self.root / 'outside'
        path.mkdir()
        self.registry[0]['path'] = str(path)
        with self.assertRaises(ValueError):
            self.plan()

    def test_boundary_itself_rejected(self):
        with self.assertRaises(ValueError):
            v.safe_child(self.install / 'backups', self.install / 'backups')

    def test_dotdot_escape_rejected(self):
        with self.assertRaises(ValueError):
            v.safe_child(self.install / 'backups/../../outside', self.install / 'backups')

    def test_preview_does_not_delete(self):
        plan = self.plan()
        self.assertTrue(all(Path(p['path']).exists() for p in plan['delete']))

    def test_apply_removes_only_planned_files(self):
        unknown = self.install / 'backups/unknown'
        unknown.mkdir()
        plan = self.plan()
        removed = v.apply_retention(plan, self.install, self.project)
        self.assertEqual(len(removed), 1)
        self.assertFalse(Path(plan['delete'][0]['path']).exists())
        self.assertTrue(unknown.exists())
        self.assertTrue((self.install / 'backups/a-0.2.8').exists())

    def test_change_after_preview_prevents_delete(self):
        plan = self.plan()
        path = Path(plan['delete'][0]['path'])
        (path / 'new-file').write_bytes(b'keep')
        with self.assertRaises(RuntimeError):
            v.apply_retention(plan, self.install, self.project)
        self.assertTrue(path.exists())

    def test_package_hash_conflict_preserved(self):
        path = self.project / 'releases/v0.2.7'
        path.mkdir()
        archive = path / 'SleepGate-v0.2.7-windows.zip'
        archive.write_bytes(b'changed')
        archive.with_suffix('.zip.sha256').write_text('wrong')
        self.receipts['0.2.7']['zip_sha256'] = 'original'
        self.assertTrue(any(p['path'] == str(path) for p in self.plan()['preserve']))

    def test_package_unknown_file_preserved(self):
        path = self.project / 'releases/v0.2.7'
        path.mkdir()
        (path / 'personal.txt').write_text('keep')
        self.assertTrue(any(p['path'] == str(path) for p in self.plan()['preserve']))

    def test_source_snapshot_can_be_removed(self):
        path = self.project / 'verification/old/source-before'
        path.mkdir(parents=True)
        (path / 'app.py').write_bytes(b'old-source')
        self.registry.append({'kind': 'source_snapshot', 'path': str(path), 'version': '0.2.7',
                              'files': v.tree_hashes(path)})
        self.assertTrue(any(p['path'] == str(path) for p in self.plan()['delete']))

    def test_unregistered_kind_rejected(self):
        self.registry[0]['kind'] = 'arbitrary'
        with self.assertRaises((ValueError, RuntimeError)):
            self.plan()

    def test_symlink_rejected(self):
        link = self.install / 'backups/link'
        try:
            link.symlink_to(self.project, target_is_directory=True)
        except OSError:
            if os.name != 'nt':
                raise
            result = subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(self.project)],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(result.returncode, 0, 'Could not create test directory junction')
        with self.assertRaises(ValueError):
            v.safe_child(link, self.install / 'backups')

    def test_private_file_in_nested_package_rejected(self):
        archive = self.root / 'private-package.zip'
        with zipfile.ZipFile(archive, 'w') as zf:
            zf.writestr('licenses/config.json', '{}')
        with self.assertRaisesRegex(RuntimeError, 'Private data'):
            v.inspect_package(archive, {})

    def test_archive_traversal_rejected(self):
        archive = self.root / 'unsafe-package.zip'
        with zipfile.ZipFile(archive, 'w') as zf:
            zf.writestr('../outside', b'data')
        with self.assertRaisesRegex(RuntimeError, 'Unsafe archive member'):
            v.inspect_package(archive, {})


if __name__ == '__main__':
    unittest.main()
