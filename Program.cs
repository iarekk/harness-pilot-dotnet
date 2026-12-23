AssertGreeting("Ada", "Hello, Ada!");
AssertGreeting("  Ada  ", "Hello, Ada!");
AssertGreeting(" \t ", "Hello, stranger!");

var examples = new (string Input, string English, string Spanish)[]
{
    ("Ada", "Hello, Ada!", "¡Hola, Ada!"),
    ("  Ada  ", "Hello, Ada!", "¡Hola, Ada!"),
    ("", "Hello, stranger!", "¡Hola, desconocido!"),
    (" \t ", "Hello, stranger!", "¡Hola, desconocido!"),
    ("\tAda\r\n", "Hello, Ada!", "¡Hola, Ada!"),
    ("Ana  María", "Hello, Ana  María!", "¡Hola, Ana  María!")
};

foreach (var example in examples)
{
    AssertGreeting(example.Input, example.English);
    AssertGreetingInLanguage(example.Input, GreetingLanguage.English, example.English);
    AssertGreetingInLanguage(example.Input, GreetingLanguage.Spanish, example.Spanish);
}

AssertUnsupportedLanguage("Ada");
AssertUnsupportedLanguage(" \t ");

static void AssertGreeting(string input, string expected)
{
    var actual = Greeting.Format(input);
    if (actual != expected)
        throw new InvalidOperationException($"Expected '{expected}', got '{actual}'.");
}

static void AssertGreetingInLanguage(string input, GreetingLanguage language, string expected)
{
    var actual = Greeting.Format(input, language);
    if (actual != expected)
        throw new InvalidOperationException($"For {language}, expected '{expected}', got '{actual}'.");
}

static void AssertUnsupportedLanguage(string input)
{
    try
    {
        Greeting.Format(input, (GreetingLanguage)999);
    }
    catch (ArgumentOutOfRangeException)
    {
        return;
    }

    throw new InvalidOperationException("Expected ArgumentOutOfRangeException for an unsupported language.");
}
