namespace PiXYZDemo
{
    /// <summary>
    /// Reads settings from environment variables, with an optional .env file.
    ///
    /// Secrets and machine-specific settings (the licence server) are never stored in the samples.
    /// Set them as environment variables, or copy .env.example at the repository root to .env and
    /// fill it in. This is the same file the Python samples read. Variables that are already set in
    /// the environment take precedence over the .env file.
    /// </summary>
    public static class Env
    {
        private static bool loaded = false;

        private static void LoadDotEnv()
        {
            if (loaded) return;
            loaded = true;

            // Look for .env walking up from the executable's folder, then from the current folder.
            foreach (var start in new[] { AppContext.BaseDirectory, Directory.GetCurrentDirectory() })
            {
                for (var folder = new DirectoryInfo(start); folder != null; folder = folder.Parent)
                {
                    var envFile = Path.Combine(folder.FullName, ".env");
                    if (!File.Exists(envFile)) continue;

                    foreach (var rawLine in File.ReadAllLines(envFile))
                    {
                        var line = rawLine.Trim();
                        if (line.Length == 0 || line.StartsWith("#") || !line.Contains('=')) continue;
                        var key = line[..line.IndexOf('=')].Trim();
                        var value = line[(line.IndexOf('=') + 1)..].Trim().Trim('"', '\'');
                        if (string.IsNullOrEmpty(Environment.GetEnvironmentVariable(key)))
                            Environment.SetEnvironmentVariable(key, value);
                    }
                    return;
                }
            }
        }

        public static string? Get(string name, string? defaultValue = null)
        {
            LoadDotEnv();
            var value = Environment.GetEnvironmentVariable(name)?.Trim();
            return string.IsNullOrEmpty(value) ? defaultValue : value;
        }
    }
}
