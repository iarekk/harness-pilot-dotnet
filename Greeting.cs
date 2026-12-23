internal enum GreetingLanguage
{
    English,
    Spanish
}

internal static class Greeting
{
    public static string Format(string name, GreetingLanguage language = GreetingLanguage.English)
    {
        var trimmed = name.Trim();
        return language switch
        {
            GreetingLanguage.English => trimmed.Length == 0 ? "Hello, stranger!" : $"Hello, {trimmed}!",
            GreetingLanguage.Spanish => trimmed.Length == 0 ? "¡Hola, desconocido!" : $"¡Hola, {trimmed}!",
            _ => throw new ArgumentOutOfRangeException(nameof(language), language, "Unsupported greeting language.")
        };
    }
}
