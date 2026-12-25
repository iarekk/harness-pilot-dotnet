<!-- agent-harness:begin -->
# Agent workflow

- Read `docs/ARCHITECTURE.md` and the relevant `docs/adr/` entries first.
- Each task's `BRIEF.md` and `HANDOFF.md` are committed on its branch under `.harness/tasks/<id>/`.
  They are public: no secrets, local paths, or private data. Status and evidence stay local in the
  primary checkout under `.harness/state/<id>/`, which Git ignores.
- Use one Git worktree per task. Run `python3 .harness/harness.py --help`.
- Lifecycle: planned -> in-progress -> in-review -> in-uat -> ready -> in-pr -> merged, or abandoned.
- Verify with the project's checks. A separate reviewer checks the diff against the brief.
- After a clean review, commit and move to `in-uat`: a separate acceptance role runs the scenarios in
  `docs/UAT.md` against the acceptance criteria on the committed snapshot, without editing product code.
  Record the result in `HANDOFF.md` under `## User acceptance` and with `task uat passed|failed|skipped`
  (failed and skipped need `--reason`); `ready` and `in-pr` need a current passed or skipped result.
- High-risk changes (auth, payments, data-deletion, secrets, migrations, production-config,
  major-version) need the user's explicit agreement, recorded in the brief's "Risk and approvals"
  section with `task approve` before the work. Paths configured under `approvals` in `harness.json`
  block `ready` and `in-pr` until the committed brief records an approval for their category.
- When `harness.json` configures `version`, `ready` and `in-pr` (and CI, via `version check`) require
  exactly one version step for any change outside the exempt paths; a major step also needs a
  `major-version` approval in a task brief changed on the branch. The brief states the planned level.
- Git policy (default; users need not restate it): commit task work only to the task's recorded
  branch, locally and without asking: the brief when the task starts, the work once the independent
  review has no blocking findings, and the handoff once acceptance is recorded. Push it and open or update its pull request when the user asks for a PR or for PR feedback
  to be addressed. Merge only when the user asks: squash merge after required checks and approvals
  pass, never bypassing branch protection. Never force-push or rewrite shared branches.
<!-- agent-harness:end -->
