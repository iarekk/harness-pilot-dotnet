# Handoff

## Changes and evidence

- `.harness/harness.py` reports 0.12.1 and matched upstream commit `362f6bd57dd13e508a410159ecbed644b17b7674` byte for byte with `cmp`.
- Ran the new `docs/UAT.md` scenario on Git 2.98.0.
  With the prior 0.12.0 engine and `diff.context=0`, plain `git apply` at the reported base exited 1: the hunk at `sample.txt:10` did not apply.
  With 0.12.1, the scenario exited 0 for both `diff.context=0` and `10`, verifying three lines of context, exact replay of the working-tree edit and the opted-in new file, the omitted-file report, the ignored patch artifact, and a byte-for-byte unchanged task index.
- `python3 -B -m unittest discover -s tests -p test_engine.py -v -k test_review_patch_` passed all eight tests from the clean upstream checkout at that exact commit.
- Shared `doctor` exited 0 and reported the managed `AGENTS.md` block current and no tracked task state.
- `python3 .harness/harness.py verify --task harness-upgrade-0-12-0` exited 0: restore, Release build (zero warnings or errors), one passing xUnit test, and the smoke assertions all passed.
  MSBuild reported `1.0.0` from `Directory.Build.props`.
- `python3 .github/harness_ci.py --state` exited 0 on the current index.

## Review and disposition

- Independent review found no blockers after the replay guide switched from an unsupported version claim to a check for `git worktree list --porcelain -z`.
- Application code, configuration, CI, and the parked 0.4.0 worktree, branch, and record were left untouched.
  No migration or real cleanup was run.
- Separate upstream follow-up: an inherited `GIT_DIFF_OPTS=--unified=0` still overrides the fixed context in Git.
  The fixture reproduced that failure, which is distinct from the `diff.context` configuration fixed by this release.

## User acceptance

The independent acceptance role passed all five criteria on committed snapshot `76d8579`.

1. The committed engine matched upstream byte for byte and reported 0.12.1.
   The application, CI, configuration, and parked 0.4.0 worktree, branch, and record were unchanged.
2. Both `diff.context=0` and `10` generated three-line-context patches that applied at the reported base with plain `git apply`.
   The fixture reproduced the working-tree edit and kept the real task index unchanged.
3. The opted-in file replayed, the unselected file was reported and absent from the replay, and Git ignored the patch artifact.
   All eight upstream review-patch tests passed.
4. `doctor`, restore, Release build, the single xUnit test, and the smoke assertions passed.
   MSBuild still reported `1.0.0` from `Directory.Build.props`.
5. All eight pilot fixtures passed.
   The tracked-state guard and the version gate against `aaf7c36` passed; only exempt paths changed and no version bump was required.

## Time and usage

- Track: small, 5 acceptance criteria
- Elapsed: 56 minutes
- Tokens: about 5,355,633 (approximate)
- Budget: unlimited
- Overruns: none

Pull request: https://github.com/iarekk/harness-pilot-dotnet/pull/5
