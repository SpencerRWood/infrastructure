"""Exercise the incident contract without touching a real runner or Docker."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / 'scripts/beelink-recovery.sh').read_text()


class BeelinkRecoveryTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        (self.root / '.git').mkdir()
        self.calls = self.root / 'calls'
        self.provider = self.root / 'compose/recovery-verification/compose.yml'
        self.provider.parent.mkdir(parents=True)
        self.provider.write_text('      timeout: 45s\n')
        self.state = self.root / 'incident.json'
        self.incident = dict(deployment_target='infrastructure-dev', current_release='v0.33.13',
                             last_attempt_release='v0.37.9', last_attempt_state='failure',
                             last_attempt_commit_sha='4cc911d54686ac65934ad97572bdb338418a57f6',
                             rollback_state='success', run_id='52125218852', run_attempt='1')
        self.state.write_text(json.dumps(self.incident))
        self.environment = dict(os.environ, GITHUB_WORKSPACE=str(self.root), GITHUB_SHA='candidate',
                                GITHUB_RUN_ID='123', GITHUB_RUN_ATTEMPT='1', PREVIOUS_REF='v0.33.13')

    def execute(self, operation, **overrides):
        # Shell functions record every privileged request and checkout. The state
        # fixture never substitutes a real runner file, even on a privileged host.
        body = SCRIPT.replace('state=/var/lib/github-actions-deployments/github-runner-infrastructure/'
                              'infrastructure-dev.json', 'state="$GITHUB_WORKSPACE/incident.json"')
        self.assertIn('state="$GITHUB_WORKSPACE/incident.json"', body)
        mocks = """
git() {
  case "$1 $2" in
    'rev-parse HEAD') echo "$GITHUB_SHA" ;;
    'rev-parse '*) echo "$revision" ;;
    'show '*) printf '      timeout: 15s\\n' ;;
    'checkout '*) echo "$3" >> calls ;;
    'diff '*) return "${DRIFT:-0}" ;;
    'ls-files '*) return 0 ;;
    *) return 99 ;;
  esac
}
uv() { echo "preflight $PREVIOUS_REF" >> calls; return "${CUSTODY:-0}"; }
sudo() {
  echo "$4" >> calls
  if [[ "$4" == apply && "${QUALIFY:-}" == yes ]]; then
    mv "$request" "$request.qualified"
  fi
  [[ "$4" != "${FAIL:-}" ]]
}
"""
        return subprocess.run(['bash', '-c', mocks + body, 'fixture', operation],
                              env=self.environment | overrides, cwd=self.root, timeout=10,
                              capture_output=True, text=True, check=False).returncode

    def test_exact_incident_and_custody_are_required(self):
        self.assertEqual(self.execute('preflight'), 0)
        self.assertEqual(self.calls.read_text(), 'preflight v0.37.8\n')
        self.assertNotEqual(self.execute('preflight', CUSTODY='1'), 0)
        self.assertNotEqual(self.execute('preflight', PREVIOUS_REF='v0.33.12'), 0)
        self.assertNotEqual(self.execute('preflight', DRIFT='1'), 0)
        for key in self.incident:
            with self.subTest(key=key):
                self.state.write_text(json.dumps(self.incident | {key: 'changed'}))
                self.assertNotEqual(self.execute('apply'), 0)
        self.assertNotIn('apply', self.calls.read_text())

    def test_only_the_reviewed_health_timeout_delta_is_allowed(self):
        for value in ('      timeout: 90s\n', '      timeout: 45s\n      retries: 1\n'):
            with self.subTest(value=value):
                self.provider.write_text(value)
                self.assertNotEqual(self.execute('apply'), 0)
        self.assertFalse(self.calls.exists())

    def test_incomplete_qualification_never_applies_an_unsafe_rollback(self):
        self.assertNotEqual(self.execute('apply', FAIL='apply'), 0)
        self.assertNotEqual(self.execute('rollback'), 0)
        self.assertEqual(self.calls.read_text().splitlines(), ['apply'])
        self.assertFalse((self.root / '.git/beelink-recovery').exists())

    def test_only_this_healthy_attempt_can_restore_the_pinned_baseline(self):
        self.assertNotEqual(self.execute('apply', QUALIFY='yes', FAIL='apply'), 0)
        self.assertNotEqual(self.execute('rollback', GITHUB_RUN_ATTEMPT='2'), 0)
        self.assertEqual(self.execute('rollback'), 0)
        calls = self.calls.read_text().splitlines()
        self.assertEqual(calls[0], 'apply')
        self.assertRegex(calls[1], r'^[0-9a-f]{40}$')
        self.assertEqual(calls[2:], ['check', 'apply', 'health', 'candidate'])
        self.assertEqual(json.loads(self.state.read_text()), self.incident)

    def test_ordinary_dispatch_keeps_normal_target_selection(self):
        workflow = yaml.safe_load((ROOT / '.github/workflows/deploy.yml').read_text())
        triggers = workflow.get('on', workflow.get(True))
        self.assertFalse(triggers['workflow_dispatch']['inputs']['recover_beelink']['default'])
        self.assertNotIn('recover_beelink', triggers['workflow_call']['inputs'])
        job = workflow['jobs']['deploy-dev']['with']
        self.assertIn('uv run python scripts/rollback-preflight.py', job['validation_command'])
        self.assertIn('beelink-recovery.sh rollback', job['privileged_rollback_command'])
        self.assertIn('inputs.recover_beelink', job['privileged_deploy_command'])
