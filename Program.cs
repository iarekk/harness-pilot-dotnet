AssertGreeting("Ada", "Hello, Ada!");

static void AssertGreeting(string input, string expected)
{
    var actual = Greeting.Format(input);
    if (actual != expected)
        throw new InvalidOperationException($"Expected '{expected}', got '{actual}'.");
}
