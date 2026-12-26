# Brief

## Goal and scope

- Budget: unlimited

Adopt the exact shared 0.14.0 runner directly, replacing the unpublished 0.13.2 upgrade.
Leave the application, CI, repository settings, and unrelated task records unchanged.

## Acceptance criteria

1. The runner matches upstream `604e709` byte for byte; its version string is the only change outside this task's documents.
2. `doctor`, the four configured checks, the documented acceptance scenarios, and both CI guards pass.
   The application remains at `1.0.0`.

## Risk and approvals

None.
