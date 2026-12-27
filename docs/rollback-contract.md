# Previous-known-good rollback contract v1 (OP-480)

Infrastructure and homelab expose the same `scripts/rollback.py` CLI and
`.github/workflows/rollback.yml` endpoint. The result schema is
[rollback-result.schema.json](rollback-result.schema.json). Repo-specific identity,
environment, deployment state, privileged entrypoint, and policy live in
`rollback.toml` in each consumer. No rollback implementation or exceptions belong
in automerge-repair. Its current notification-only policy remains unchanged.

## Invocation

Dispatch `rollback.yml` in either repository with identical input names:
`environment`, `failed_target` (an immutable `vX.Y.Z` release tag), and `apply`
(boolean, default false). Use `infrastructure-dev` for infrastructure and `homelab`
for homelab. The reusable workflow accepts the same inputs and exposes `result`.
Every completed CLI invocation prints one JSON object on stdout; operation logs
go to stderr. The workflow retains `rollback-result.json` as the `rollback-result`
artifact, including blocked and failed results. Always inspect that JSON, not
only job success. Preview `ready` is not a completed rollback.

From a clean, trusted runner checkout, the equivalent CLI is:

```sh
python3 scripts/rollback.py --environment infrastructure-dev \
  --failed-target v0.20.2 --json
# Add --apply to execute; use environment homelab in the homelab repository.
```

Use the workflow for operational calls. It checks out the authoritative `main`
contract, runs on the isolated consumer runner, and serializes with normal
deployment via the existing `deploy-infrastructure-dev` or `deploy-homelab`
concurrency group. CLI callers must provide equivalent deployment serialization;
the additional local lock only serializes contract clients. Production is
unsupported. This Story implements no orchestration, notifications, repair,
promotion, database restoration, or incident provenance correlation.

## Selection and execution

The existing protected runner-local deployment state is the sole known-good
authority. `deployment_target` must match the configured environment;
`last_attempt_release` must match the failed tag and `last_attempt_state` must be
`failure`. A newer successful or unrelated failed deployment blocks a stale
request. Missing/corrupt state, policy, tags, wrong repository, dirty checkout,
unsupported environment, and concurrent clients all fail closed before apply.
There is no guessed latest release, operator tag override, or API-history fallback.

Select `current_release` (the last successfully applied and health-checked tag).
If that is the failed tag itself (a failed redeploy), select
`previous_successful_release`. Resolve full tag names to commit SHAs. The selected
commit must differ from and be an ancestor of the failed commit. Branches, aliases
of the failed commit, unrelated release lines, and absent known-good targets are
blocked. This relies on the existing immutable release-tag policy and trusted
runner state; legacy deployment metadata does not attest to image digests or
database compatibility. Selection does not prove a database/schema downgrade safe.

With consumer policy `enabled` or `required` and `--apply`, persist an incomplete
attempt first, check out the pinned known-good commit, and invoke the existing
root-owned wrapper's `check`, `apply`, and `health` operations once each.
Check/apply use the selected commit; health uses the authoritative contract
checkout so an older tag cannot silently weaken verification. The health gates
check the restored runtime using its protected deployed environment inputs.
Both modes execute identically; `required` tells the caller that unavailable or
failed rollback must stop its incident. `notification_only` never executes.
Absent or unknown policy blocks. The normal runner-local secret resolution and
privilege boundaries remain authoritative. Each operation has a bounded timeout.

If existing automatic deployment recovery already restored the selected release,
or this contract previously succeeded for the same targets, only re-run health.
Return `already_restored` plus fresh verification. A failed or interrupted contract
attempt cannot automatically apply again. Conflicting saved target evidence blocks.
An operator must investigate and reconcile state before another attempt.

Restore the original Git checkout afterward, preserving the actual recovered host
configuration. Atomically retain the result in `rollback_contract` alongside the
existing `rollback_release`/`rollback_state`. Preserve the original failed attempt
and unrelated deployment metadata. A write/checkout-restore failure is a failed
operation even if host health passed. Never infer success solely from apply.

## Results

All results include repository/environment, failed target, previous known-good
target (null when unavailable), policy, observation time, reason, execution
outcome, and verification result. Targets include tag and resolved commit SHA.

| Status | Execution / verification | Exit | Meaning |
| --- | --- | --- | --- |
| `ready` | `not_attempted` / `not_run` | 0 | Preview selected a safe target |
| `notification_only` | `not_attempted` / `not_run` | 3 | Policy prevents execution |
| `blocked` | `not_attempted` / `not_run` | 3 | Prerequisite absent or unsafe |
| `failed` | Individual stage outcomes | 1 | Check/apply/health/evidence failed |
| `succeeded` | `succeeded` or `already_restored` / `passed` | 0 | Recovery verified |

Only `status=succeeded` **and** `verification_result=passed` attest to recovery.
Invalid CLI syntax exits 2 before creating a result; use the documented inputs.

## Recovery after the v0.37.9 provider health timeout

In run 52125218852, attempt 1, the provider's two sequential probes exceeded
their shared 15-second limit. The hook reapplied v0.37.8 and verified full health.
The runner still records v0.33.13. Only this failed revision, run and attempt
with a successful fallback can select `recover_beelink` on an approved full
manual dispatch from main. Leave both component scopes off.

The hook pins v0.37.8 by tag and commit. It allows only the combined probe timeout
to change from 15 to 45 seconds in the managed runtime. Both probes must still
pass. The usual Events, retirement and backup custody checks remain mandatory.

Before dispatch, follow the [attended checkout procedure](recovery-verification-runtime.md).
Under the operation lock, retain the original checkout and configuration,
advance infrastructure to the clean v0.37.7 source selected by v0.37.8, and
verify both exports as the verifier user. Preserve the local backup policy,
history and notification settings. The recovery and fallback plays use the
same reviewed checkout selection.

The pinned runner first verifies the live Events image, aligns the Compose
inputs with those healthy writers, installs the local TLS probe, and retires
the stopped container and route. The complete health suite must pass before
the ordinary deployment play starts. A failure during qualification stops the
rollout and requires incident review. Preserve both the Events database and
all retained Open WebUI data. Never edit the protected deployment record.

Only a baseline qualified in this same run and attempt can be reapplied on
failure. The recovery hook checks out v0.37.8, checks it, applies it and requires
full health. The pinned workflow retains its original previous selection in
`rollback_release`. Use the recovery step's revision and health evidence to
identify the actual restoration. Confirm the full job, recorded release, health
and protected service routes before closing the incident. A changed incident
record closes this option. Use normal deployment preflight thereafter.

## Beelink retirement and Events compatibility

Full deployment preflight and manual rollback reject targets missing the
managed Open WebUI retirement tasks, retaining the retired role or changing
the pinned Events image. Review migration compatibility before changing that
image in a full release. Direct deployment also checks the resolved release
for the retirement tasks before handing it to the Beelink.

The recorded v0.33.13 baseline enables Open WebUI and its Events image stops
at migration 0005. The live database has advanced to 0006 and holds edit
history. Preserve the database and the deployment record. A recovery release
must pass full health checks to qualify as a future known-good target.

## Audit of existing recovery (2026-10-05)

### Deployment custody preflight (2026-10-18)

Deployment run 38951471755 failed embedding verification, then reapplication of
v0.32.1 stopped at its Recovery Verification custody assertion. That release
contained the nested temporary custody approval without the binding required by
the role. The binding was fixed before v0.33.4; run 38953613519 restored forward
successfully. It did not prove v0.32.1 could be reapplied.

Before deployment apply, `scripts/rollback-preflight.py` now checks the exact
`PREVIOUS_REF` selected by the pinned deployment workflow. It resolves the full
release tag and ancestry, then evaluates that release's custody assertion with
its own environment and role defaults in a disposable localhost check. A blocked
target stops deployment before apply. It never copies newer approvals into an
older release or executes rollback. The existing backup, immutable selection,
apply, recovery and runtime health controls remain authoritative. This focused
check attests to custody eligibility only, not full rollback or schema safety.
Regression tests reproduce the missing-binding failure without a live host.

A fresh check also reproduced the intermittent embedding verification failure;
the unchanged real-vector verifier then passed in 15 seconds. Infrastructure
health now retries that complete request once. Both attempts retain the same
immutable identity, readiness, model, vector dimension, normalization and
input-dependence checks. A second failure still fails health and invokes existing
recovery. Tests cover transient success and persistent rejection.

Audited current `origin/main` at infrastructure `ab6619a` and homelab `c0166cb`,
plus the shared `deploy-ansible.yml@v1` implementation in the workflows checkout.
Both consumers call the same release resolver/deployment workflow, with separate
runner labels, protected inputs, environment metadata, and concurrency groups.
The shared deployment workflow checks release tags, validates, applies, checks
health, and reapplies the previously successful release once on apply/health
failure. It records runner-local `current_release`, `previous_successful_release`,
the failed attempt, and rollback state. It does not blindly restore databases.

Gaps: previous selection mixes local state, optional override, and GitHub history;
an absent target skips rollback without a rollback result; output is shell text
and step outcomes rather than a complete versioned result. A consumer caller
cannot distinguish execution from verification using that interface alone.
The new endpoint closes these gaps for remediation consumption and can normalize
and verify an already completed automatic recovery. Normal release deployment
continues through the existing shared workflow; automerge-repair must consume
this endpoint, not infer recovery from legacy step outcomes.

Infrastructure's `rollback-infrastructure-infisical-service` and homelab's
`rollback-infisical-service`/`rollback-mealie-infisical` restore retained migration
Compose/secret sources. Storage/media/database migration runbooks also contain
attended recovery procedures. These sources are not attested release targets and
are deliberately excluded from the common release rollback contract.

Health differs by consumer: infrastructure validates explicitly selected dev
services and readiness; homelab checks migrated containers while allowing staged
services to be absent. Consumer health commands stay behind the contract. The
homelab readiness check must require its deployed Caddy baseline and reject
non-running, starting/unhealthy, and unavailable Docker inspection states.

Tests in each repository cover real Git/tag selection, missing/stale/unsafe
evidence, policy modes, preview, failure stages, atomic state preservation,
duplicate recovery, interrupted attempts, and concurrent clients. No live rollback
is executed by development validation. Requirement coverage: FR-005/006/026 and
QR-005/007/010 for this prerequisite only; subsequent incident orchestration and
repair tests belong to their own Stories.

See [rollback exercise preparation](rollback-exercise.md) for isolated target
prerequisites, approval inputs, execution evidence, and the remaining runtime
verification gap. That runbook does not attest to an executed recovery drill.
