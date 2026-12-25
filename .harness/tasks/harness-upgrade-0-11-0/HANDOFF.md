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
  The new fixtures cover cleanup ownership and stale acceptance. A separate
  reasoned-skip scenario and coverage of unchanged budget and progress
  features were not required for this rollout. Formal acceptance and hosted
  CI are pending.

## User acceptance

- Implementation dry run on the committed disposable snapshot:
  `python3 .harness/harness.py verify` exited 0 (all four .NET checks,
  including one passing xUnit test), and `python3 tests/harness_uat.py -v`
  exited 0 (all eight fixture tests passed). Normal staging included only
  public task documents;
  `doctor` rejected a force-staged synthetic task record, and the CI state
  guard exited 1 for a synthetic UAT log both force-staged and committed.
- With an explicit `1.0.0` base, the documentation-only edit exited 0.
  The source edit at `1.0.0` exited 1, including with uncommitted edits
  to the props file and harness config. Committing `1.0.1` in the props file
  made the gate exit 0 as a patch.
- The PR guard exited 1 before the engine ran for committed policy disablement,
  repointing, and exemption widening. On a fixture base without a policy,
  missing, disabled, and invalid policies exited 1; a valid first policy
  exited 0.
- Targeted and bulk cleanup removed finished fixture tasks' worktrees,
  branches, and state by default. The preservation flags kept the named
  branch or record without keeping the worktree; bulk cleanup left an
  in-progress fixture task intact. Bulk cleanup exited 0 and skipped a
  finished task whose expected path held a clean checkout on another branch,
  preserving that checkout, the task branch, and state, while retiring an
  owned finished task.
- After a fixture task reached `ready`, a committed input change followed by
  passing `verify --task` left the old acceptance unchanged. The attempted
  `in-pr` transition exited 2 with the stale-acceptance message and kept
  the task at `ready`. Repeating verification, review, and passing acceptance
  through `in-uat` restored the transition (exit 0).
- Negative control: running only the two new fixture tests on the same
  disposable snapshot with 0.11.0 exited 1 (two expected failures).
  Bulk cleanup retired the mismatched task, and stale acceptance wrongly
  allowed `ready -> in-pr`.

## Time and usage
