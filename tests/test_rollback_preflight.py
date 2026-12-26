"""Isolated regression for the v0.32.1 automatic rollback custody failure."""

import copy
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('preflight', ROOT / 'scripts/rollback-preflight.py')
PREFLIGHT = importlib.util.module_from_spec(SPEC)
with patch.object(sys, 'path', [str(ROOT / 'scripts'), *sys.path]):
    SPEC.loader.exec_module(PREFLIGHT)


class RollbackCustodyTests(unittest.TestCase):
    def setUp(self):
        # Commit hooks export paths for the outer worktree. Follow the same
        # isolation as the recovery and rollback fixtures before any Git call.
        local_git_variables = subprocess.run(
            ['git', 'rev-parse', '--local-env-vars'], check=True,
            capture_output=True, text=True, timeout=10,
        ).stdout.splitlines()
        environment = {key: value for key, value in os.environ.items()
                       if key not in local_git_variables}
        environment_patch = patch.dict(os.environ, environment, clear=True)
        environment_patch.start()
        self.addCleanup(environment_patch.stop)

    def test_fixture_preserves_outer_repository_when_run_from_git_hook(self):
        with tempfile.TemporaryDirectory() as directory:
            outer = self.target(directory)
            index = outer / '.git/index'
            before = index.read_bytes()
            revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=outer)
            result = subprocess.run(
                [sys.executable, '-m', 'unittest',
                 'test_rollback_preflight.RollbackCustodyTests.'
                 'test_existing_approved_binding_passes_without_changing_custody'],
                cwd=ROOT / 'tests', capture_output=True, text=True, timeout=30,
                env=os.environ | {'GIT_DIR': str(outer / '.git'),
                                  'GIT_WORK_TREE': str(outer),
                                  'GIT_INDEX_FILE': str(index)},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(index.read_bytes(), before)
            self.assertEqual(subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=outer), revision)

    def target(self, directory, independent=False, binding=True):
        root = Path(directory)
        sources = ['ansible/roles/caddy/tasks/retire-openwebui.yml',
                   'ansible/roles/backups/defaults/main.yml', 'environments/dev.yml',
                   'ansible/roles/recovery_verification/tasks/main.yml', 'recovery/ansible.cfg']
        for source in sources:
            path = root / source
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text((ROOT / source).read_text())
        environment = yaml.safe_load((ROOT / 'environments/dev.yml').read_text())
        environment = copy.deepcopy(environment)
        environment['backups_configuration']['independent_custody_verified'] = independent
        if not binding:
            # v0.32.1 contained the nested approval but omitted its role binding.
            environment.pop('backups_temporary_operator_custody_authorized')
        (root / 'environments/dev.yml').write_text(yaml.safe_dump(environment))
        for args in (['init', '-q'], ['add', '.'],
                     ['-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                      '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture'],
                     ['tag', 'v0.1.0']):
            subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)
        return root

    def test_missing_binding_blocks_even_with_nested_temporary_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.target(directory, binding=False)
            with self.assertRaises(subprocess.CalledProcessError):
                PREFLIGHT.check(root, 'v0.1.0')

    def test_existing_approved_binding_passes_without_changing_custody(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.target(directory)
            before = subprocess.check_output(['git', 'status', '--porcelain'], cwd=root)
            self.assertEqual(len(PREFLIGHT.check(root, 'v0.1.0')), 40)
            self.assertEqual(subprocess.check_output(['git', 'status', '--porcelain'], cwd=root), before)

    def test_independent_custody_passes_without_temporary_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.target(directory, independent=True, binding=False)
            self.assertEqual(len(PREFLIGHT.check(root, 'v0.1.0')), 40)

    def test_events_image_change_blocks_before_apply(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.target(directory)
            manifest = root / 'environments/dev.yml'
            manifest.write_text(manifest.read_text().replace('events-service:v', 'events-service:v9'))
            subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                            '-c', 'commit.gpgsign=false', 'commit', '-qam', 'changed Events pin'],
                           cwd=root, check=True)
            with self.assertRaisesRegex(ValueError, 'incompatible_dev_rollback_target'):
                PREFLIGHT.check(root, 'v0.1.0')

    def test_missing_or_mutable_release_blocks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.target(directory)
            for ref in ('', 'main', 'v9.9.9'):
                with self.subTest(ref=ref), self.assertRaises((ValueError, subprocess.CalledProcessError)):
                    PREFLIGHT.check(root, ref)
