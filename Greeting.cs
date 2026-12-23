internal static class Greeting
{
    public static string Format(string name)
    {
        var trimmed = name.Trim();
        return trimmed.Length == 0 ? "Hello, stranger!" : $"Hello, {trimmed}!";
    }
}
