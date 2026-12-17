namespace PiXYZDemo
{
    using UnityEngine.Pixyz.Algo;
    using UnityEngine.Pixyz.Scene;

    class ImportOptimiseExport
    {
        // SDK functions take a list of occurrences. Note that new OccurrenceList(n) makes an empty
        // list of size n: to pass one occurrence, build the list from an array.
        public static OccurrenceList Occurrences(uint occurrence) => new OccurrenceList(new uint[] { occurrence });

        static void OptimiseModel(uint root, string fileName)
        {
            var (t0, nTriangles, nVertices, nParts) = PixyzUtils.GetStats(root);
            var occurrences = Occurrences(root);

            // Removes through holes up to 10 mm in diameter
            Console.WriteLine("Removing Holes...");
            double diameter = 10;
            PixyzInit.api.Algo.RemoveHoles(occurrences, true, false, false, diameter, 0);

            // Removes the CAD patches (one per BRep face), keeping one per material
            Console.WriteLine("Delete Patches...");
            PixyzInit.api.Algo.DeletePatches(occurrences, true);

            // Reduces the triangle count just enough to keep the visual quality of CAD models
            Console.WriteLine("Decimating...");
            PixyzInit.api.Algo.Decimate(occurrences, 1, 0.1, 3, -1, false);

            // Removes the polygons that can't be seen from outside the model
            Console.WriteLine("Removing Hidden Geometries...");
            PixyzInit.api.Algo.RemoveOccludedGeometries(occurrences, SelectionLevel.Polygons, 1024, 16, 90, false, 1);

            var (t1, newTriangles, newVertices, newParts) = PixyzUtils.GetStats(root);
            PixyzUtils.PrintStats(fileName, t1 - t0, nTriangles, newTriangles, nVertices, newVertices, nParts, newParts);
        }

        /// <summary>Imports one file, prepares and optionally optimises it, and exports it once per extension.</summary>
        public static List<string> ConvertFile(string inputFile, string outputFolder, List<string> extensions, bool optimization)
        {
            var modelFiles = new List<string>();
            var fileName = Path.GetFileNameWithoutExtension(inputFile);
            Directory.CreateDirectory(outputFolder);

            // One log file per input file, so the next file doesn't overwrite it
            PixyzInit.api.Core.SetLogFile(Path.Combine(outputFolder, fileName + ".log"));

            var root = ImportModel(inputFile);
            PrepareModel(root);

            if (optimization)
            {
                OptimiseModel(root, fileName);
            }

            foreach (var extension in extensions)
            {
                var outputFile = Path.Combine(outputFolder, fileName + extension);
                Console.WriteLine($"Exporting {outputFile}...");
                PixyzInit.api.IO.ExportScene(outputFile, root);
                modelFiles.Add(outputFile);
            }

            // Remove the model, so the next file starts from an empty scene
            PixyzInit.api.Scene.DeleteOccurrences(Occurrences(root));
            return modelFiles;
        }

        static uint ImportModel(string filepath)
        {
            Console.WriteLine($"Importing {filepath}...");
            return PixyzInit.api.IO.ImportScene(filepath);
        }

        static void PrepareModel(uint root)
        {
            var occurrences = Occurrences(root);

            // Scale the tolerance to the model: 1/1000 of the bounding box diagonal, at most 0.1 mm
            Console.WriteLine("Calculating Tolerances... ");
            double tolerance = Math.Min(MathUtils.AabbDiagLength(PixyzInit.api.Scene.GetAABB(occurrences)) / 1000, 0.1);

            Console.WriteLine("Repairing CAD... ");
            PixyzInit.api.Algo.RepairCAD(occurrences, tolerance, false);

            Console.WriteLine("Repairing Meshes... ");
            PixyzInit.api.Algo.RepairMesh(occurrences, tolerance, true, false);

            Console.WriteLine("Tessellating Meshes... ");
            PixyzInit.api.Algo.Tessellate(occurrences, tolerance, -1, -1);
        }

        static void ExportModel(string outputFile, uint root)
        {
            Console.WriteLine($"Exporting {outputFile}...");
            PixyzInit.api.IO.ExportScene(outputFile, root);
        }

        /// <summary>Walks up from the executable's folder until it finds the given relative path.</summary>
        public static string? FindUp(string relativePath)
        {
            foreach (var start in new[] { AppContext.BaseDirectory, Directory.GetCurrentDirectory() })
            {
                for (var folder = new DirectoryInfo(start); folder != null; folder = folder.Parent)
                {
                    var candidate = Path.Combine(folder.FullName, relativePath);
                    if (File.Exists(candidate) || Directory.Exists(candidate)) return candidate;
                }
            }
            return null;
        }

        // Usage: ImportOptimiseExport [input file] [output folder]
        // Without arguments it converts the SkidLoader sample model and writes to the _output folder next to this project.
        static void Main(string[] args)
        {
            var modelFilePath = args.Length > 0
                ? Path.GetFullPath(args[0])
                : FindUp(Path.Combine("python", "Windows", "shared", "shared_models", "SkidLoaderSolidworks", "Skid Loader ASSM 11-4-21.SLDASM"));
            if (modelFilePath == null || !File.Exists(modelFilePath))
            {
                Console.WriteLine("Input model not found. Pass a CAD file as the first argument, or fetch the sample model with git lfs pull.");
                return;
            }

            var outputFolder = args.Length > 1
                ? Path.GetFullPath(args[1])
                : Path.Combine(Path.GetDirectoryName(FindUp("ImportOptimiseExport.csproj")) ?? Directory.GetCurrentDirectory(), "_output");
            Directory.CreateDirectory(outputFolder);
            var name = Path.GetFileNameWithoutExtension(modelFilePath);

            PixyzInit.InitPixyz();
            PixyzInit.GetPixyzLicense();

            if (!PixyzInit.api.Core.CheckLicense())
            {
                Console.WriteLine("No License Available");
                return;
            }

            var root = ImportModel(modelFilePath);
            PixyzUtils.SaveScreenshot(root, Path.Combine(outputFolder, "before.png"), Orientation.LEFT);
            PrepareModel(root);
            PixyzUtils.SaveScreenshot(root, Path.Combine(outputFolder, "after.png"), Orientation.FRONT);
            PixyzUtils.ExtractHierarchyToJson(root, Path.Combine(outputFolder, $"{name}.json"));
            ExportModel(Path.Combine(outputFolder, $"{name}.glb"), root);
        }
    }
}
