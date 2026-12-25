# Brief

## Goal and scope

- Budget: unlimited

Adopt the reviewed shared harness 0.12.1 release, which fixes the patch replay failure found in the 0.12.0 pilot.
Keep application code, configuration, CI, and the parked 0.4.0 worktree, branch, and record unchanged.
Limit changes to the vendored engine, a focused review-patch scenario in `docs/UAT.md`, and this task's documents.

## Acceptance criteria

1. The vendored engine exactly matches upstream `362f6bd57dd13e508a410159ecbed644b17b7674`.
   The app, CI, configuration, and parked work remain unchanged.
2. The documented scenario checks that Git supports `worktree list --porcelain -z` and proves that `review patch` generated with command-scoped `diff.context=0` or `10` replays with ordinary `git apply` at the reported base.
   The fixture verifies the resulting content without touching the real index.
3. `review patch` includes opted-in new files, reports unselected files, and writes to ignored task state.
   All eight upstream review-patch tests pass.
4. `doctor` and fresh task verification pass, including the Release build, one xUnit test, and the smoke assertions.
   MSBuild still reports `1.0.0`.
5. After independent review, formal acceptance on the committed candidate passes the project scenarios, including patch replay.
   The tracked-state guard and exact-base CI version gate pass without requiring an application version bump.

## Risk and approvals

None.
