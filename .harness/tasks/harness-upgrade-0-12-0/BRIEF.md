# Brief

## Goal and scope

- Budget: unlimited

Adopt the reviewed shared harness 0.12.0 release. Keep application code,
configuration, CI, and the parked 0.4.0 worktree and record unchanged.

## Acceptance criteria

1. The vendored engine exactly matches upstream `b3e2372`; `doctor` and the
   four existing .NET checks pass.
2. `review patch` captures the agreed base-relative changes and explicitly
   included new files, reports unselected files, and does not change the
   real index. Its artifact stays in ignored task state.
3. The committed adoption passes the existing project acceptance checks
   without changing the app's `1.0.0` version baseline.

## Risk and approvals

None.
