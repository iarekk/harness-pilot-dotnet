# Architecture

`Greeting.cs` owns name formatting. `Program.cs` exercises it with executable
assertions and exits nonzero on failure; these remain the smoke check.

`tests/HarnessPilotDotnet.Tests` references the `net11.0` application and uses
xUnit with the VSTest runner. Its single discoverable test checks a padded name.
The application grants only that test assembly internal access and excludes
`tests/**/*.cs` from its recursive compile glob; greeting visibility and behavior
are unchanged. Test dependencies are confined to the test project.

GitHub Actions runs on pushes and pull requests using stable SDK `11.0.101`.
CI and `harness.json` run the same ordered commands: restore the test project,
explicitly build it and its application reference in Release, run unit tests
without rebuilding/restoring, then run the executable smoke assertions without
rebuilding/restoring. Run `python3 .harness/harness.py verify --task basic-ci`
to execute these checks locally and record task evidence.

See [ADR 0001](adr/0001-basic-ci-and-xunit.md) for the approved testing decision.
