# Architecture

`Greeting.cs` owns name formatting. `Program.cs` exercises it with executable
assertions and exits nonzero on failure. `harness.json` runs that executable
through the SDK without requiring any external test packages.
