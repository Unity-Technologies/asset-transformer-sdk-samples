namespace PiXYZDemo
{
    using System.Runtime.InteropServices;
    using UnityEngine.Pixyz.API;
    using UnityEngine.Pixyz.Core;

    // Licence settings, read from the environment or a .env file (see .env.example at the repository root):
    //   AT_LICENSE_SERVER_HOST  licence server host name or address (optional if a node-locked licence is installed)
    //   AT_LICENSE_SERVER_PORT  licence server port (FlexLM default: 27000)
    //   AT_LICENSE_SERVER_TYPE  flexlm (default) or unity
    public static class PixyzInit
    {
        public static PiXYZAPI api = null!;

        private static int currentProgress = 0;

        public static void InitPixyz()
        {
            if (api != null) return;  // initialise once per process

            Console.WriteLine("Initializing Asset Transformer SDK");
            api = PiXYZAPI.Initialize();

            // Ask for every token the licence may include. Tokens the licence doesn't have are skipped.
            foreach (var token in api.Core.ListTokens().list)
            {
                try
                {
                    api.Core.AddWantedToken(token);
                }
                catch (Exception e)
                {
                    Console.WriteLine($"Token {token} not added: {e.Message}");
                }
            }

            if (RuntimeInformation.IsOSPlatform(OSPlatform.Windows))
            {
                InitializeDedicatedGraphics();
            }

            api.Core.AddProgressChangedCallback(OnProgressChangedCallback, 0);
            api.Core.AddOnSessionResetCallback(OnSessionResetCallback, 0);
        }

        public static void GetPixyzLicense()
        {
            Console.WriteLine("Getting Asset Transformer license");
            // If no local licence is found, try the floating licence server from the environment.
            if (api.Core.CheckLicense()) return;

            var host = Env.Get("AT_LICENSE_SERVER_HOST");
            if (host == null)
            {
                Console.WriteLine("No licence found and AT_LICENSE_SERVER_HOST is not set. See .env.example.");
                return;
            }
            var port = ushort.Parse(Env.Get("AT_LICENSE_SERVER_PORT", "27000")!);
            var serverType = string.Equals(Env.Get("AT_LICENSE_SERVER_TYPE", "flexlm"), "unity", StringComparison.OrdinalIgnoreCase)
                ? LicenseServerType.UNITY
                : LicenseServerType.FLEXLM;
            api.Core.ConfigureLicenseServer(host, port, serverType);
        }

        private static void InitializeDedicatedGraphics()
        {
            // On laptops with both an integrated and a discrete GPU, loading the NVIDIA API library
            // makes the driver run this process on the discrete GPU. Nothing else is called.
            try
            {
                var dllName = RuntimeInformation.ProcessArchitecture == Architecture.X64 ? "nvapi64.dll" : "nvapi.dll";
                NativeLibrary.Load(dllName);
            }
            catch (Exception)
            {
                // No NVIDIA driver: nothing to do.
            }
        }

        private static void OnProgressChangedCallback(nint userdata, int progress)
        {
            if (progress != -1 && progress % 5 == 0 && progress != currentProgress)
            {
                Console.WriteLine($"Progress: {progress}");
                currentProgress = progress;
            }
        }

        private static void OnSessionResetCallback(nint userdata)
        {
            Console.WriteLine("Session reset");
        }
    }
}
