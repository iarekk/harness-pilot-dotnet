using Xunit;

namespace HarnessPilotDotnet.Tests;

public class GreetingTests
{
    [Fact]
    public void Format_TrimsPaddedName()
    {
        Assert.Equal("Hello, Ada!", Greeting.Format("  Ada  "));
    }
}
