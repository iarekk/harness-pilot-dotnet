AssertGreeting("Ada", "Hello, Ada!");
AssertGreeting("  Ada  ", "Hello, Ada!");
AssertGreeting(" \t ", "Hello, stranger!");

static void AssertGreeting(string input, string expected)
{
    var actual = Greeting.Format(input);
    if (actual != expected)
        throw new InvalidOperationException($"Expected '{expected}', got '{actual}'.");
}
