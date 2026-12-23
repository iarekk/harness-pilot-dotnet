<!-- agent-harness:begin -->
# Agent workflow

- Read `docs/ARCHITECTURE.md` and the relevant `docs/adr/` entries first.
- Keep approved scope, acceptance criteria, and handoff in `tasks/<id>/`.
- Use one Git worktree per concurrent task. Run `python3 .harness/harness.py --help`.
- Verify with the project's checks. A separate reviewer checks the diff against the brief.
- Do not push or open a pull request without permission. Leave merging to a human.
<!-- agent-harness:end -->
