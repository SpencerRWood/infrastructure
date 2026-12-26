#!/usr/bin/env bash
# One incident, one immutable configuration. The pinned workflow owns state and locking.
set -euo pipefail
baseline=v0.37.6
revision=2e0867f9b0d03cddbd786851b32190fcebe318b3
state=/var/lib/github-actions-deployments/github-runner-infrastructure/infrastructure-dev.json
wrapper=/usr/local/sbin/github-runner-infrastructure-deploy
request="$GITHUB_WORKSPACE/.git/beelink-recovery"
attempt="${GITHUB_RUN_ID:?}-${GITHUB_RUN_ATTEMPT:?}"
cd "$GITHUB_WORKSPACE"

check_incident() {
  jq -e '
    .deployment_target == "infrastructure-dev" and .current_release == "v0.33.13" and
    .last_attempt_release == "v0.37.5" and .last_attempt_state == "failure" and
    .rollback_state == "failure" and (.run_id | tostring) == "51974005393"
  ' "$state" >/dev/null
  test "$(git rev-parse "refs/tags/$baseline^{commit}")" = "$revision"
  test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
  git diff --exit-code --quiet HEAD --
  test -z "$(git ls-files --others --exclude-standard -- ansible environments compose scripts)"
  # The release may only add recovery orchestration, not new workloads or migration inputs.
  git diff --exit-code --quiet "$revision" HEAD -- . \
    ':!.github/workflows/deploy.yml' ':!scripts/beelink-recovery.sh' ':!tests/*' \
    ':!docs/rollback-contract.md' ':!ansible/playbooks/dev.yml' ':!ansible/playbooks/qualify-beelink.yml' \
    ':!ansible/roles/caddy/tasks/main.yml' ':!ansible/roles/caddy/tasks/reload.yml' \
    ':!ansible/roles/caddy/tasks/verify-retirement.yml' ':!ansible/roles/events_service/tasks/main.yml' \
    ':!ansible/roles/events_service/tasks/compose-inputs.yml' ':!ansible/roles/overleaf/tasks/main.yml' \
    ':!ansible/roles/overleaf/tasks/install-verifier.yml'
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
