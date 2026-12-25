# Handoff

## Changes and evidence

- Vendored the reviewed shared 0.11.1 engine from
  `2af5033472b50ea8be09af43cf2547cf73927147`. A direct byte comparison
  with that revision's `engine/harness.py` matched (Git blob
  `2b58099fd4e6ddef72e8c2b3b72544bcd225b959`). The managed `AGENTS.md`
  block and `.harness/.gitignore` match the engine. Extended `docs/UAT.md`
  and its disposable fixtures for both fixes.
- Imported the engine and its managed guidance selectively, without
  rerunning `upgrade` or migrating state again. The earlier 0.11.0
  upgrade moved the abandoned record into ignored state. The parked 0.4.0
  worktree, branch, and record were left intact. No cleanup ran on real
  tasks. Before merge, the old primary checkout is covered by the existing
  repository-local `/.harness/state/` exclude rule.
- Declared `1.0.0` in `Directory.Build.props`, the single MSBuild version
  source, and configured the SemVer gate to read it with the engine's
  standard exemptions. The application project file is unchanged.
  MSBuild reported `Version=1.0.0` and identified the root props file.
  With `VersionPrefix=0.0.0` as a control, the app still evaluated to
  `1.0.0` with the import enabled and to `0.0.0` with it disabled.
  The existing `build-and-test` job now uses full history and checks PRs
  against the event's exact base SHA. The guard requires a valid, enabled
  candidate policy at rollout and an unchanged policy once the base has
  established one, before invoking the unchanged vendored gate. The job
  also rejects every tracked path under `.harness/state` on pushes and PRs.
  The four .NET commands, application sources, test dependencies, permissions,
  and repository settings were not changed.
- `python3 .harness/harness.py doctor` exited 0: 0.11.1, current guidance,
  no tracked task state or legacy records. `git ls-files -- .harness/state tasks`
  printed nothing. `python3 .harness/harness.py verify --task harness-upgrade-0-11-0`
  exited 0: restore, Release build (zero warnings and errors), xUnit
  (one passed, none failed or skipped), and executable smoke all passed.
  No check timed out. Workflow YAML parsed, and all four .NET commands
  match `harness.json`. `git diff --check` passed.

## Review and disposition

- Verified a committed candidate in a disposable Git repository with full
  history, without committing the task work. Against `origin/main`
  (`fcc54dfb3cdeebfedb9389a234754ddd355448c3`, confirmed with `git ls-remote`),
  `python3 .github/harness_ci.py --state`,
  `python3 .github/harness_ci.py --base "$BASE_SHA"`,
  `python3 .harness/harness.py version check --base "$BASE_SHA"`, and
  `git diff --check "$BASE_SHA" HEAD` all exited 0. Both version checks
  reported `Version 1.0.0; no base version at the merge-base` because
  `Directory.Build.props` is absent there.
- Policy and enforcement changes need separate review. The PR's workflow,
  guard, and engine can themselves be edited by the candidate; this check
  is not a tamper-proof enforcement boundary.
- Independent review of the full diff against `fcc54df` found no blockers.
  The new fixtures cover cleanup ownership and stale acceptance.
  Hosted CI follows publication.

## User acceptance

The independent acceptance role passed the local criteria on `1c13b19`.
Detailed command output stays in ignored task state.

1. **Pass:** The committed engine matched upstream `2af5033` byte for byte.
   `doctor` exited 0 with current guidance, an active state ignore rule,
   an acceptance guide, and no tracked state or legacy records.
2. **Pass:** The abandoned 0.4.0 worktree and branch remained at `99c2e16`;
   the migrated record retained its brief, handoff, evidence, and task record.
   The ignore probe matched and no state files were tracked. Only disposable
   fixtures ran cleanup.
3. **Pass:** MSBuild imported `1.0.0` from the root `Directory.Build.props`.
   The version gate exempted a docs-only edit, rejected an app change at
   `1.0.0`, and accepted the committed `1.0.1` patch.
4. **Pass:** The required job uses full history and the event's PR base SHA.
   The state and version guards exited 0 against `fcc54df`; the latter
   reported no base version at the merge-base. Fixtures rejected policy
   disablement, repointing, and exemption widening. All four .NET checks
   passed, including one xUnit test.
5. **Pass:** All eight fixture tests passed. Bulk cleanup preserved the
   wrong-branch checkout, task branch, and state and retired an owned task.
   Re-verification alone left acceptance stale and blocked `in-pr`; fresh
   acceptance restored the transition. A separate fixture rejected a skip
   without a reason and allowed one with a reason. The two regression tests
   failed as expected under 0.11.0.
6. **Pass:** Independent review found no blockers. The committed snapshot
   passed formal acceptance, `verify --task` evidence, the version gate, and
   the base-relative whitespace check.
7. **Publication:** [Pull request #4](https://github.com/iarekk/harness-pilot-dotnet/pull/4)
   targets `main`. Hosted CI runs on the published head.

## Time and usage

- Track: feature, 7 acceptance criteria
- Elapsed: 47 minutes
- Tokens: about 2,624,225 (approximate)
- Budget: 60 minutes, unlimited tokens
- Overruns: none
