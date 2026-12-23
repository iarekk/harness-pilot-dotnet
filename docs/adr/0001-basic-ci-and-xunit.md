# ADR 0001: GitHub Actions and a focused xUnit test project

Status: Accepted (user-approved basic-ci design).

## Context

Executable assertions already cover greeting behavior, but do not demonstrate
framework test discovery. The approved scope adds exactly one discoverable
padded-name test without migrating or changing those assertions.

## Decision

Use GitHub Actions on pushes and pull requests with stable .NET SDK `11.0.101`,
retaining `net11.0`. Pin stable `actions/checkout` `v7.0.1` and
`actions/setup-dotnet` `v6.1.0` on a GitHub-hosted Ubuntu runner supporting
their Node 24 runtime (runner 2.327.1 or later).

Use a separate xUnit project referencing the executable, with pinned
`Microsoft.NET.Test.Sdk` `18.13.0`, `xunit` `2.9.3`, and
`xunit.runner.visualstudio` `4.0.2`. Use standard VSTest `dotnet test`;
the adapter supports xUnit v2 and .NET 8 or later. These stable versions were
verified against NuGet package indexes/metadata and official Actions releases
and manifests during implementation.

Grant `HarnessPilotDotnet.Tests` internal access instead of publishing application
types. Exclude nested test sources from application compilation. Preserve every
`Program.cs` assertion as an executable smoke check.

Keep CI and harness commands identical: restore, explicit Release build,
unit test with `--no-build --no-restore`, and executable smoke with those flags.

## Consequences

Test discovery is real and observable: exactly one test must pass. Local and CI
checks now require external NuGet packages and network access on a cold restore.
The application itself gains no test package dependencies. Existing smoke
coverage remains alongside the focused unit test; broader migration, coverage
gates, and deployment are out of scope. Pinned versions need deliberate updates.
