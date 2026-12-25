# User acceptance

Run these scenarios after independent review, from a clean checkout of the
committed candidate. Use Git, Python 3.10+, and .NET SDK `11.0.101`. Do not
commit sample edits or create sample tasks in the candidate checkout.

## Build and run the application

- Given the committed snapshot, run `python3 .harness/harness.py verify` to
  restore, build in Release, run the xUnit test, and run the executable smoke
  assertions. Use `verify --task <task-id>` instead if recording task evidence
  from the actual task worktree.
- Expect four passing checks, exactly one passing xUnit test (the padded
  `"  Ada  "` yields `"Hello, Ada!"`), and a zero exit status from the smoke run.
- Run `dotnet msbuild HarnessPilotDotnet.csproj -getProperty:Version,DirectoryBuildPropsPath`.
  Expect `Version` to match the committed `Directory.Build.props` (`1.0.0`
  for the rollout) and `DirectoryBuildPropsPath` to point to that file.

## Disposable fixture checks

Run `python3 tests/harness_uat.py -v`. It imports only the current **committed**
`HEAD` into disposable local Git repositories with no remotes. Each fixture is
removed along with any linked worktrees when the test exits. Neither the
candidate checkout nor its real task records are modified.

1. **Task records:** On the committed snapshot, no files under `tasks/` or
   `.harness/state/` are tracked, and `.harness/tasks/` contains only public
   briefs and handoffs. In a fixture worktree, `task new` creates the two
   documents there and `task.json` in the fixture's primary checkout. Add
   synthetic evidence and acceptance files in that same state folder: all
   state files must be ignored. `git add -A` in the primary checkout stages
   nothing; in the worktree it stages only `BRIEF.md` and `HANDOFF.md`, which
   can be committed. `doctor` reports no tracked state or legacy records.
   Force-stage just the synthetic `task.json`: `doctor` exits 1. Unstage it
   and force-stage just the synthetic `uat/example.log`:
   `python3 .github/harness_ci.py --state` exits 1 both before and after
   the fixture commit. This CI check covers the entire state tree, not just
   filenames that `doctor` recognizes.
2. **Version steps:** Use the candidate commit as the base so it contains the
   explicit version in `Directory.Build.props` (`1.0.0` for the rollout). On
   one fixture branch, a committed edit only under `docs/` exits 0 with
   `no bump required`. On a separate branch, commit a change to `Greeting.cs`
   with the version unchanged: the guarded CI command exits 1
   and asks for a bump. Uncommitted edits to both `Directory.Build.props`
   and `harness.json` do not change that verdict. Restore the config and
   commit only the patch bump (`1.0.1` for the rollout): the same command
   exits 0 and reports a patch step.
3. **Version policy:** With an established base, separately commit
   `"version": false`, a policy pointing to a different version file, and
   a policy exempting all paths. Each must exit 1 in the CI guard before
   the engine runs. On a fixture base with no version policy or version
   file, missing, disabled, and invalid candidate policies likewise exit 1;
   a valid enabled policy introducing the version file exits 0.
4. **Cleanup:** Run only in disposable repositories containing synthetic
   tasks. From the fixture primary checkout, `worktree remove <id>` on an
   abandoned task removes its worktree and, by default, its local branch and
   state. Exercise `--keep-branch` and `--keep-record` separately: each
   preserves only what it names, not the worktree. Exercise `worktree clean`
   on merged and abandoned tasks: it removes their worktrees, branches, and
   state by default, and preserves branches and state when both flags are
   supplied. An in-progress task remains intact in both bulk runs.
   For a finished task, switch its clean checkout to a different branch at
   the expected worktree path. `worktree clean` exits 0 and reports the
   task was skipped because the checkout is not on its recorded branch.
   The checkout, both branches, and task state remain intact, and cleanup
   still removes another finished task whose checkout it owns.
5. **Acceptance freshness:** With a fast fixture check, advance a synthetic
   task through verification, review, and passing `task uat` to `ready`.
   Commit an edit under `docs/` outside the task's own documents (no version
   bump needed). Run `verify --task <id>` again: it passes without
   updating acceptance. `task status in-pr` exits 2 with the stale
   acceptance message and leaves the task at `ready`. Return to
   `in-progress`, repeat verification and review, and record a new pass in
   `in-uat`. Then `task status ready` and `task status in-pr` both exit 0.

Do not run cleanup on real tasks for this rollout. Bulk cleanup would include
the parked abandoned upgrade; the preservation flags do not keep its worktree.

## Check the actual PR base

In the committed candidate checkout (or a disposable Git copy of it), set
`BASE_SHA` to the PR event's base commit SHA. The checkout must have full
history and contain that commit, as the `build-and-test` job does. Run

```sh
python3 .github/harness_ci.py --state
python3 .github/harness_ci.py --base "${BASE_SHA:?missing PR base SHA}"
```

Expect exit 0 for a mergeable change. For the initial rollout against
`origin/main`, expect `Version 1.0.0; no base version at the merge-base`:
the candidate introduces `Directory.Build.props`, which does not exist
at that base. This is separate from the post-rollout fixture checks,
which start from a committed version.

Changes to the version policy or the enforcement itself need separate review.
Ordinary PR workflows are not tamper-proof: the candidate can edit the
workflow, guard, or engine.

## Pre-merge state privacy

The old primary checkout does not yet have the new tracked ignore rule.
Keep a repository-local `/.harness/state/` rule in Git's `info/exclude`
until that checkout has the upgraded `.harness/.gitignore`. From the primary
checkout, verify this before staging anything:

```sh
git check-ignore -v -- .harness/state/ignore-probe/uat/probe.log
git ls-files -- .harness/state
```

Expect the probe to match an ignore rule and `git ls-files` to print nothing.
Do not force-add real task state.

## Evidence

Record the observed outcomes and exit statuses in the public handoff,
including the actual-base gate result. Keep raw task evidence and acceptance
logs in the ignored state area; do not publish local paths or machine records.
