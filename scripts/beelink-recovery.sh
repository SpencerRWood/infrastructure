#!/usr/bin/env bash
# One incident, one immutable configuration. The pinned workflow owns state and locking.
set -euo pipefail
baseline=v0.37.8
revision=0f341592ecc7b6e33854f3911a07257831de161a
state=/var/lib/github-actions-deployments/github-runner-infrastructure/infrastructure-dev.json
wrapper=/usr/local/sbin/github-runner-infrastructure-deploy
request="$GITHUB_WORKSPACE/.git/beelink-recovery"
attempt="${GITHUB_RUN_ID:?}-${GITHUB_RUN_ATTEMPT:?}"
cd "$GITHUB_WORKSPACE"

check_incident() {
  jq -e '
    .deployment_target == "infrastructure-dev" and .current_release == "v0.33.13" and
    .last_attempt_release == "v0.37.9" and .last_attempt_state == "failure" and
    .last_attempt_commit_sha == "4cc911d54686ac65934ad97572bdb338418a57f6" and
    .rollback_state == "success" and (.run_id | tostring) == "52125218852" and
    (.run_attempt | tostring) == "1"
  ' "$state" >/dev/null
  test "$(git rev-parse "refs/tags/$baseline^{commit}")" = "$revision"
  test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
  git diff --exit-code --quiet HEAD --
  test -z "$(git ls-files --others --exclude-standard -- ansible environments compose scripts)"
  # The only runtime difference from the verified fallback is the combined probe budget.
  provider=compose/recovery-verification/compose.yml
  git show "$revision:$provider" | sed 's/^      timeout: 15s$/      timeout: 45s/' | cmp - "$provider"
  git diff --exit-code --quiet "$revision" HEAD -- . ":!$provider" \
    ':!.github/workflows/deploy.yml' ':!scripts/beelink-recovery.sh' ':!docs/rollback-contract.md' \
    ':!tests/test_beelink_recovery.py' ':!tests/test_recovery_runtime.py'
}

case "${1:?operation required}" in
  preflight)
    test "$PREVIOUS_REF" = v0.33.13
    check_incident
    PREVIOUS_REF="$baseline" uv run --frozen python scripts/rollback-preflight.py
    ;;
  apply)
    check_incident
    test ! -e "$request"
    test ! -L "$request"
    rm -f -- "$request.qualified"
    trap 'rm -f -- "$request"' EXIT
    (set -C; printf '%s\n' "$attempt" > "$request")
    sudo -n "$wrapper" "$GITHUB_WORKSPACE" apply
    test "$(cat "$request.qualified")" = "$attempt"
    echo "Qualified $baseline at $revision via full runtime health during attempt $attempt"
    ;;
  rollback)
    test "$PREVIOUS_REF" = v0.33.13
    check_incident
    test "$(cat "$request.qualified")" = "$attempt"
    echo "Restoring health-qualified $baseline at $revision for run $attempt"
    git checkout --detach "$revision"
    trap 'git checkout --detach "$GITHUB_SHA"' EXIT
    sudo -n "$wrapper" "$GITHUB_WORKSPACE" check
    sudo -n "$wrapper" "$GITHUB_WORKSPACE" apply
    sudo -n "$wrapper" "$GITHUB_WORKSPACE" health
    echo "Verified recovery to $baseline at $revision"
    ;;
  *) exit 64 ;;
esac
