# Brief

## Goal and scope

- Budget: 60 minutes, unlimited tokens

Upgrade from the vendored harness 0.3.0 to the reviewed shared 0.11.1
release and enforce semantic-version bumps for future non-exempt changes.
Preserve application behavior, test coverage, existing CI requirements,
dependencies, and repository settings. Publish a standalone pull request
to `main`.

## Acceptance criteria

1. The engine is byte-identical to the shared 0.11.1 revision `2af5033`;
   refresh the managed guidance, state ignore file, and add a project-specific
   acceptance guide. `doctor` passes with no tracked machine state or legacy
   records.
2. Supersede the unpublished 0.4.0 upgrade without deleting or publishing its
   branch, worktree, or local record. Use the engine upgrade to move the
   abandoned record to ignored state with its files intact. New task briefs
   and handoffs can be committed; never track state or prior local records.
3. Declare `<Version>1.0.0</Version>` in `Directory.Build.props`, matching
   the prior SDK default. Verify that the app project imports this version
   and configure the harness to read it. Verify examples:
   a non-exempt application change at `1.0.0` fails, a `1.0.1` patch passes,
   and a documentation-only change at `1.0.0` needs no bump. This PR
   establishes the version baseline; the version check passes against
   the actual PR base, where `Directory.Build.props` does not exist.
4. Add the version gate to the existing required `build-and-test` job on
   pull requests. Verify against the PR base with sufficient Git history.
   After the policy is established, a PR cannot disable it or point it at
   a new version file by changing its own harness configuration.
   Preserve the existing restore, Release build, one xUnit test
   (`"  Ada  "` formats as `"Hello, Ada!"`), and executable smoke assertions.
5. In disposable fixtures, confirm bulk cleanup skips a finished task whose
   expected worktree path is occupied by a checkout it does not own, preserving
   the checkout, the task's branch, and its state. Confirm `ready -> in-pr`
   requires current passing or skipped acceptance: passing re-verification
   alone cannot refresh it, and repeating acceptance restores the transition.
6. Independently review the complete change. Run acceptance against a
   committed snapshot using `docs/UAT.md`, record the outcome, and confirm
   that `verify --task`, the version check, and whitespace checks pass.
7. Open one PR against `main`; confirm hosted CI for the final PR head.
   Leave existing protections and merge settings untouched.

## Risk and approvals

- `migrations`: move the prior task's machine state into the new ignored
  location while keeping all of its files and leaving its parked branch and
  worktree intact.
- `data-deletion`: 0.11.0 cleanup can delete finished tasks' local branches
  and state on request. Document the behavior and test it only on disposable
  fixtures; preserve the parked 0.4.0 work during this rollout.

- Approved: migrations by iarekk on 2026-12-24: “Yes, I approve moving the existing local task record into ignored .harness/state/ without deleting or publishing it.”
- Approved: data-deletion by iarekk on 2026-12-25: “Yes, I approve shipping the cleanup behavior. Do not delete the parked 0.4.0 work during this rollout.”

## Design and rollout

- Retarget the existing upgrade to 0.11.1 to take upstream's cleanup
  ownership and acceptance freshness fixes. Keep the 0.4.0 task abandoned
  without altering its parked worktree, branch, or migrated record.
- Set explicit `1.0.0` in a new `Directory.Build.props`, matching the SDK
  default rather than starting an unrelated release cycle. The app project
  file exists on `main` without a version, which the version check rejects.
  Use the new props file instead of sending a separate baseline PR.
  Require SemVer bumps in the harness and existing required PR job; leaving
  the gate disabled or relying on local checks alone would not enforce it.
  Use the standard harness and documentation exemptions. CI rejects changes
  to the established version policy; future version-source or exemption
  changes require a separate review of the CI enforcement.
- Adopt the release's updated cleanup behavior as-is rather than carrying a
  local engine fork. Preserve the superseded task by avoiding bulk cleanup
  during this rollout and targeting only the current task if removing it.
- Roll out together in one PR so the engine, version baseline, and check
  arrive together. Reverting the tracked upgrade would not reverse the local
  state move; restore that record separately if a rollback is required.
