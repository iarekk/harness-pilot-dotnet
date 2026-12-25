# Architecture

`Greeting.cs` owns name formatting. `Program.cs` exercises it with executable
assertions and exits nonzero on failure; these remain the smoke check.

`tests/HarnessPilotDotnet.Tests` references the `net11.0` application and uses
xUnit with the VSTest runner. Its single discoverable test checks a padded name.
The application grants only that test assembly internal access and excludes
`tests/**/*.cs` from its recursive compile glob; greeting visibility and behavior
are unchanged. Test dependencies are confined to the test project.

GitHub Actions runs on pushes and pull requests using stable SDK `11.0.101`.
CI and `harness.json` run the same ordered .NET commands: restore the test project,
explicitly build it and its application reference in Release, run unit tests
without rebuilding/restoring, then run the executable smoke assertions without
rebuilding/restoring. Run `python3 .harness/harness.py verify --task <task-id>`
to execute these checks locally and record task evidence. On pull requests,
the same `build-and-test` job also checks committed changes against the PR base
SHA. `.github/harness_ci.py` requires an enabled version policy and checks it
against the established base policy before running the harness version gate.
Non-exempt changes need a SemVer step in `Directory.Build.props`, the shared
MSBuild version source. The job also rejects all tracked `.harness/state`
paths on pushes and PRs.

Version-source, exemption, or enforcement changes need separate review.
The PR workflow, its guard, and the vendored engine come from the candidate
checkout, so this check does not protect against a PR that rewrites the
enforcement itself.

See [the acceptance guide](UAT.md) for local checks against committed snapshots.

See [ADR 0001](adr/0001-basic-ci-and-xunit.md) for the approved testing decision.
