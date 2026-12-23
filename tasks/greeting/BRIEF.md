# Brief

## Goal and scope

Improve `Greeting.Format` for input entered with surrounding whitespace.
Keep the current result for names that don't need trimming.

## Acceptance criteria

- `"Ada"` and `"  Ada  "` both produce `"Hello, Ada!"`.
- Whitespace-only input produces `"Hello, stranger!"`.
- The existing executable assertions cover both new cases.
