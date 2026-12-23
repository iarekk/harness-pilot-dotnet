<!-- agent-harness:begin -->
# Agent workflow

- Read `docs/ARCHITECTURE.md` and the relevant `docs/adr/` entries first.
- Task records (brief, handoff, evidence) live in the primary checkout under `.harness/tasks/<id>/`
  and are never committed. Pull request descriptions carry what reviewers need.
- Use one Git worktree per task. Run `python3 .harness/harness.py --help`.
- Lifecycle: planned -> in-progress -> in-review -> ready -> in-pr -> merged, or abandoned.
- Verify with the project's checks. A separate reviewer checks the diff against the brief.
- Git policy (default; users need not restate it): commit task work only to the task's recorded
  branch, locally and without asking once the independent review has no blocking findings. Push it and open or update its pull request when the user asks for a PR or for PR feedback
  to be addressed. Merge only when the user asks: squash merge after required checks and approvals
  pass, never bypassing branch protection. Never force-push or rewrite shared branches.
<!-- agent-harness:end -->
