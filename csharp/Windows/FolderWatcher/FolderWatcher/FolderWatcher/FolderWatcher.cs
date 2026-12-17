using Newtonsoft.Json.Linq;

namespace PiXYZDemo
{
    // Watches an input folder and converts each file dropped in it with the Import Optimise Export pipeline.
    // Settings are in config.json; its folders are relative to the config file.
    //
    // Usage: FolderWatcher [config.json]
    class FolderWatcher
    {
        record Config(string InputFolder, string OutputFolder, List<string> Extensions, bool Optimization);

        private static void WatchFolder(Config config)
        {
            bool waiting = false;

            // Poll the folder instead of using FileSystemWatcher events: polling also picks up files that
            // were already there at start-up, and lets us wait until a file has finished copying.
            while (true)
            {
                var inputFile = Directory.GetFiles(config.InputFolder)
                    .Where(f => !string.IsNullOrEmpty(Path.GetExtension(f)) && Path.GetExtension(f).ToLowerInvariant() != ".xml")
                    .OrderBy(f => f)
                    .FirstOrDefault();

                if (inputFile == null)
                {
                    if (!waiting)
                    {
                        Console.WriteLine("\nWaiting for files to process...\n");
                        waiting = true;
                    }
                    Thread.Sleep(1000);
                    continue;
                }
                if (!IsCopyFinished(inputFile))
                {
                    Thread.Sleep(1000);
                    continue;
                }
                waiting = false;

                Console.WriteLine($"Processing file: {inputFile}");
                try
                {
                    ExecutePixyzSDK(inputFile, config);
                    File.Delete(inputFile);  // remove when finished
                }
                catch (Exception e)
                {
                    // Keep the input file, but move it out of the way so the watcher doesn't retry it forever
                    Console.WriteLine($"Failed to convert {inputFile}: {e.Message}");
                    var failedFolder = Path.Combine(config.OutputFolder, "failed");
                    Directory.CreateDirectory(failedFolder);
                    File.Move(inputFile, Path.Combine(failedFolder, Path.GetFileName(inputFile)), true);
                }
            }
        }

        private static Config ReadConfig(string configFile)
        {
            var inputs = JObject.Parse(File.ReadAllText(configFile));
            var configFolder = Path.GetDirectoryName(Path.GetFullPath(configFile))!;

            var config = new Config(
                Path.GetFullPath(Path.Combine(configFolder, (string)inputs["input_folder"]!)),
                Path.GetFullPath(Path.Combine(configFolder, (string)inputs["output_folder"]!)),
                inputs["extensions"]!.Select(x => (string)x!).ToList(),
                AsBool(inputs["optimization"]));

            Directory.CreateDirectory(config.InputFolder);
            Directory.CreateDirectory(config.OutputFolder);

            Console.WriteLine($"\nInput folder: {config.InputFolder}");
            Console.WriteLine($"Output folder: {config.OutputFolder}");
            Console.WriteLine($"Output formats: {string.Join(" ", config.Extensions)}");
            Console.WriteLine($"Optimization: {config.Optimization}");
            return config;
        }

        // Accept JSON booleans and the older "True"/"False" strings
        private static bool AsBool(JToken? value)
        {
            if (value == null) return false;
            if (value.Type == JTokenType.Boolean) return (bool)value;
            return new[] { "true", "1", "yes" }.Contains(value.ToString().Trim().ToLowerInvariant());
        }

        // A file that is still being copied can't be opened for writing
        private static bool IsCopyFinished(string file)
        {
            try
            {
                using var stream = new FileStream(file, FileMode.Open, FileAccess.ReadWrite, FileShare.Read);
                return true;
            }
            catch (IOException)
            {
                return false;
            }
        }

        private static void ExecutePixyzSDK(string inputFile, Config config)
        {
            PixyzInit.GetPixyzLicense();

            if (PixyzInit.api.Core.CheckLicense())
            {
                ImportOptimiseExport.ConvertFile(inputFile, config.OutputFolder, config.Extensions, config.Optimization);
            }
            else
            {
                throw new InvalidOperationException("No License Available");
            }
        }

        static void PrintLogo()
        {
            Console.WriteLine("");
            Console.WriteLine("     #######                %######     ");
            Console.WriteLine("  ##############        &#############& ");
            Console.WriteLine("######      ######    ######      &#####");
            Console.WriteLine("####          &###########          ####");
            Console.WriteLine("####%            ######             ####");
            Console.WriteLine(" #####&       &###### ####        #####%");
            Console.WriteLine("   ######   ######    ######   &######  ");
            Console.WriteLine("     ######& ###        &##########     ");
            Console.WriteLine("       #######             ######       ");
            Console.WriteLine("    &###########&       #### &######    ");
            Console.WriteLine("  ######     ######  &######    ######& ");
            Console.WriteLine(" #####         ##% ######         &####%");
            Console.WriteLine("####%           %#######            ####");
            Console.WriteLine("####%         ############&         ####");
            Console.WriteLine(" #####&    %#####%     ######%    #####%");
            Console.WriteLine("   ############          #############  ");
            Console.WriteLine("     #######                %######     ");
        }

        static void Main(string[] args)
        {
            var configFile = args.Length > 0
                ? args[0]
                : Path.Combine(Path.GetDirectoryName(ImportOptimiseExport.FindUp("FolderWatcher.csproj")) ?? Directory.GetCurrentDirectory(), "config.json");
            if (!File.Exists(configFile))
            {
                Console.WriteLine($"Config file not found: {configFile}");
                return;
            }

            PrintLogo();
            var config = ReadConfig(configFile);
            PixyzInit.InitPixyz();
            WatchFolder(config);
        }
    }
}
