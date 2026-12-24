# Brief

## Goal and scope

- Budget: 60 minutes, unlimited tokens

Upgrade from the vendored harness 0.3.0 to the reviewed shared 0.11.0
release and enforce semantic-version bumps for future non-exempt changes.
Preserve application behavior, test coverage, existing CI requirements,
dependencies, and repository settings. Publish a standalone pull request
to `main`.

## Acceptance criteria

1. The engine is byte-identical to the shared 0.11.0 revision `d7d22e1`;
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
   Preserve the existing restore, Release build, one xUnit test
   (`"  Ada  "` formats as `"Hello, Ada!"`), and executable smoke assertions.
5. Independently review the complete change. Run acceptance against a
   committed snapshot using `docs/UAT.md`, record the outcome, and confirm
   that `verify --task`, the version check, and whitespace checks pass.
6. Open one PR against `main`; confirm hosted CI for the final PR head.
   Leave existing protections and merge settings untouched.

## Risk and approvals

- `migrations`: move the prior task's machine state into the new ignored
  location while keeping all of its files and leaving its parked branch and
  worktree intact.

- Approved: migrations by iarekk on 2026-12-24: “Yes, I approve moving the existing local task record into ignored .harness/state/ without deleting or publishing it.”

## Design and rollout

- Upgrade directly to 0.11.0 instead of publishing the intermediate 0.4.0
  upgrade. Mark the old task abandoned as superseded and preserve its work.
- Set explicit `1.0.0` in a new `Directory.Build.props`, matching the SDK
  default rather than starting an unrelated release cycle. The app project
  file exists on `main` without a version, which the version check rejects.
  Use the new props file instead of sending a separate baseline PR.
  Require SemVer bumps in the harness and existing required PR job; leaving
  the gate disabled or relying on local checks alone would not enforce it.
  Use the standard harness and documentation exemptions.
- Roll out together in one PR so the engine, version baseline, and check
  arrive together. Reverting the tracked upgrade would not reverse the local
  state move; restore that record separately if a rollback is required.
