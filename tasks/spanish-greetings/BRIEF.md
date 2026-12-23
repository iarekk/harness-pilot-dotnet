# Brief

## Goal and scope

Add explicit Spanish selection to `Greeting.Format` while keeping English as
the default and preserving the existing whitespace handling.

Limit implementation to the greeting API, its language enum, and focused
assertions in the existing `Program.cs` executable. Do not add dependencies,
CLI flags, culture auto-detection, resource infrastructure, other languages,
or changes to null handling.

## Acceptance criteria

1. Provide `Format(string name, GreetingLanguage language = GreetingLanguage.English)`
   with `GreetingLanguage.English` and `GreetingLanguage.Spanish` values.
2. Preserve all three existing assertions. For every example below, assert
   both omitted-language and explicit-English calls against the English
   output, and explicit-Spanish calls against the Spanish output.

   | Input (C# string literal) | English output | Spanish output |
   | --- | --- | --- |
   | `"Ada"` | `"Hello, Ada!"` | `"¡Hola, Ada!"` |
   | `"  Ada  "` | `"Hello, Ada!"` | `"¡Hola, Ada!"` |
   | `""` | `"Hello, stranger!"` | `"¡Hola, desconocido!"` |
   | `" \t "` | `"Hello, stranger!"` | `"¡Hola, desconocido!"` |
   | `"\tAda\r\n"` | `"Hello, Ada!"` | `"¡Hola, Ada!"` |
   | `"Ana  María"` | `"Hello, Ana  María!"` | `"¡Hola, Ana  María!"` |

3. Keep `name.Trim()` semantics: trim surrounding whitespace, use the
   language-specific fallback when the result is empty, and preserve
   interior whitespace.
4. Unsupported enum values throw `ArgumentOutOfRangeException`, rather
   than falling back to English. Add focused assertions for an unsupported
   value with both a named and a blank input.
5. Verify using the existing configured check:
   `dotnet run --project HarnessPilotDotnet.csproj`. The assertion executable
   must exit zero; do not introduce a new test runner or framework upgrade.

## Design and rollout

- Approved API: an optional `GreetingLanguage` enum parameter defaulting to
  `GreetingLanguage.English`, not a new overload, string code, or boolean.
  Existing source calls continue to select English; preserving the old
  one-argument method signature is not required.
- Approved Spanish wording: `¡Hola, {trimmedName}!` for named greetings and
  `¡Hola, desconocido!` for blank greetings, including inverted punctuation.
- Approved unsupported-value policy: throw `ArgumentOutOfRangeException`.
- Keep formatting in `Greeting.cs`; the enum may live alongside `Greeting`.
  Extend only the existing assertion executable in `Program.cs` for tests.
- No migration or configuration changes are required. Spanish is opt-in;
  English callers retain their existing behavior. Use the existing
  `net11.0` target and dependency-free validation.
- Base branch: `harness/greeting`. Implementation and independent review
  follow this task-opening step; do not commit, push, or open a pull request
  without permission.
