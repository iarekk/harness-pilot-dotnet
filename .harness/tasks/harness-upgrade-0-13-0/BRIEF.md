# Brief

## Goal and scope

- Budget: unlimited

Adopt shared harness 0.13.0 on a dedicated maintenance branch.
Keep application code, CI, repository settings, and existing task records unchanged.

## Acceptance criteria

1. The vendored engine matches upstream `594c523` byte for byte; only the engine and task documents change.
2. `doctor` and the four configured .NET checks pass.
   The committed candidate also passes the existing disposable lifecycle and patch replay scenarios and the CI guards against `main`, with no application version bump.

## Risk and approvals

None.
