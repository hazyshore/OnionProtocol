using System.Diagnostics;
using System.Reflection.PortableExecutable;
using System.Text.Json;
using System.Text.Json.Serialization;
using Mono.Cecil;

namespace OnionProtocol.PluginMetadataHost;

internal sealed class ScanRequest
{
    [JsonPropertyName("version")]
    public int Version { get; set; }

    [JsonPropertyName("bepinexPath")]
    public string BepInExPath { get; set; } = "";

    [JsonPropertyName("files")]
    public string[] Files { get; set; } = Array.Empty<string>();
}

internal static class Program
{
    private static readonly JsonSerializerOptions JsonOptions = new() {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        PropertyNameCaseInsensitive = true,
        DefaultIgnoreCondition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull,
    };

    public static async Task<int> Main(string[] args)
    {
        try
        {
            if (args.Length != 1 || !File.Exists(args[0]))
                throw new ArgumentException("Expected one request JSON file path.");
            var request = JsonSerializer.Deserialize<ScanRequest>(await File.ReadAllTextAsync(args[0]), JsonOptions)
                          ?? throw new ArgumentException("Invalid scan request.");
            if (request.Version != 1)
                throw new ArgumentException("Unsupported request version.");
            var files = request.Files ?? Array.Empty<string>();
            for (var index = 0; index < files.Length; index++)
            {
                var path = Path.GetFullPath(files[index]);
                WriteEvent("progress", new { current = index + 1, total = files.Length, path });
                WriteEvent("file", ReadFile(path, request.BepInExPath));
            }
            WriteEvent("complete", new { total = files.Length });
            return 0;
        }
        catch (Exception exception)
        {
            WriteEvent("error", new { message = exception.Message });
            return 1;
        }
    }

    private static object ReadFile(string path, string bepinexPath)
    {
        var extension = Path.GetExtension(path);
        var enabled = extension.Equals(".dll", StringComparison.OrdinalIgnoreCase);
        if (path.EndsWith(".dll.disabled", StringComparison.OrdinalIgnoreCase)) enabled = false;
        var relative = Path.GetRelativePath(Path.GetFullPath(bepinexPath), path).Replace('\\', '/');
        var baseResult = new Dictionary<string, object?> {
            ["path"] = path,
            ["relativePath"] = relative,
            ["fileName"] = Path.GetFileName(path),
            ["enabled"] = enabled,
            ["declarations"] = Array.Empty<object>(),
            ["assemblyReferences"] = Array.Empty<string>(),
            ["extDataGuids"] = Array.Empty<string>(),
        };
        try
        {
            using var resolver = BuildResolver(path, bepinexPath);
            using var module = ModuleDefinition.ReadModule(path, new ReaderParameters {
                ReadingMode = ReadingMode.Deferred,
                AssemblyResolver = resolver,
            });
            var declarations = new List<object>();
            var extDataGuids = module.Types.SelectMany(type => type.Fields)
                .Where(field => field.IsLiteral && field.IsStatic && field.HasConstant
                                && field.FieldType.FullName == "System.String"
                                && ContainsAny(field.Name, "GUID", "extdata", "extsave", "ExtID", "PluginName"))
                .Select(field => field.Constant?.ToString())
                .Where(value => !string.IsNullOrWhiteSpace(value))
                .Cast<string>()
                .Distinct(StringComparer.OrdinalIgnoreCase)
                .OrderBy(value => value, StringComparer.OrdinalIgnoreCase)
                .ToList();
            var pluginCount = 0;
            var patcherCount = 0;
            foreach (var type in AllTypes(module.Types).Where(item => item.IsClass && item.HasCustomAttributes))
            {
                var plugin = type.CustomAttributes.FirstOrDefault(attribute =>
                    attribute.AttributeType.FullName is "BepInEx.BepInPlugin" or "BepInEx.Preloader.Core.Patching.PatcherPluginInfoAttribute");
                if (plugin is null) continue;
                if (plugin.AttributeType.FullName == "BepInEx.Preloader.Core.Patching.PatcherPluginInfoAttribute") patcherCount++;
                else pluginCount++;
                var dependencies = type.CustomAttributes
                    .Where(attribute => attribute.AttributeType.FullName == "BepInEx.BepInDependency")
                    .Select(attribute => new {
                        guid = Arg(attribute, 0),
                        kind = DependencyKind(attribute),
                        minimumVersion = DependencyMinimumVersion(attribute),
                    }).Where(item => !string.IsNullOrWhiteSpace(item.guid)).ToArray();
                var processes = type.CustomAttributes
                    .Where(attribute => attribute.AttributeType.FullName == "BepInEx.BepInProcess")
                    .Select(attribute => Arg(attribute, 0)).Where(value => !string.IsNullOrWhiteSpace(value)).ToArray();
                var website = type.CustomAttributes
                    .Where(attribute => attribute.AttributeType.FullName == "UnityEngine.HelpURLAttribute")
                    .Select(attribute => Arg(attribute, 0)).FirstOrDefault(value => !string.IsNullOrWhiteSpace(value)) ?? "";
                var guid = Arg(plugin, 0);
                if (!string.IsNullOrWhiteSpace(guid)) extDataGuids.Add(guid);
                declarations.Add(new {
                    typeName = type.FullName,
                    guid,
                    name = Arg(plugin, 1, Path.GetFileNameWithoutExtension(path)),
                    version = Arg(plugin, 2),
                    dependencies,
                    processes,
                    website,
                });
            }
            var info = FileVersionInfo.GetVersionInfo(path);
            var references = module.AssemblyReferences.Select(reference => reference.FullName).ToArray();
            var legacyPatcher = declarations.Count == 0 && module.AssemblyReferences.Any(reference => reference.Name == "Mono.Cecil")
                          && module.Types.Any(type => type.Methods.Any(method => method.IsStatic && method.Name == "Patch"));
            baseResult["kind"] = pluginCount > 0 ? "plugin" : patcherCount > 0 || legacyPatcher ? "patcher" : "managed_unknown";
            baseResult["managed"] = true;
            baseResult["assemblyName"] = module.Assembly?.Name?.Name ?? module.Name;
            baseResult["fileVersion"] = string.IsNullOrWhiteSpace(info.FileVersion) ? info.ProductVersion ?? "" : info.FileVersion;
            baseResult["author"] = info.CompanyName ?? "";
            baseResult["description"] = info.Comments ?? info.FileDescription ?? "";
            baseResult["declarations"] = declarations;
            baseResult["assemblyReferences"] = references;
            baseResult["extDataGuids"] = extDataGuids.Distinct(StringComparer.OrdinalIgnoreCase).OrderBy(value => value, StringComparer.OrdinalIgnoreCase).ToArray();
            return baseResult;
        }
        catch (BadImageFormatException exception)
        {
            var native = IsNativePortableExecutable(path);
            baseResult["kind"] = native ? "native" : "error";
            baseResult["managed"] = false;
            if (!native) baseResult["error"] = exception.Message;
            return baseResult;
        }
        catch (Exception exception)
        {
            baseResult["kind"] = "error";
            baseResult["managed"] = false;
            baseResult["error"] = exception.Message;
            return baseResult;
        }
    }

    private static string Arg(CustomAttribute attribute, int index, string fallback = "")
        => index < attribute.ConstructorArguments.Count ? attribute.ConstructorArguments[index].Value?.ToString() ?? fallback : fallback;

    private static string DependencyKind(CustomAttribute attribute)
    {
        foreach (var argument in attribute.ConstructorArguments.Skip(1))
        {
            if (argument.Type.FullName == "System.String") continue;
            var value = argument.Value?.ToString() ?? "";
            if (value.Contains("Soft", StringComparison.OrdinalIgnoreCase) || value == "2") return "soft";
        }
        return "hard";
    }

    private static string DependencyMinimumVersion(CustomAttribute attribute)
    {
        return attribute.ConstructorArguments
            .Skip(1)
            .FirstOrDefault(argument => argument.Type.FullName == "System.String")
            .Value?.ToString() ?? "";
    }

    private static bool ContainsAny(string value, params string[] candidates)
        => candidates.Any(candidate => value.Contains(candidate, StringComparison.OrdinalIgnoreCase));

    private static IEnumerable<TypeDefinition> AllTypes(IEnumerable<TypeDefinition> roots)
    {
        foreach (var type in roots)
        {
            yield return type;
            foreach (var nested in AllTypes(type.NestedTypes)) yield return nested;
        }
    }

    private static bool IsNativePortableExecutable(string path)
    {
        try
        {
            using var stream = File.OpenRead(path);
            using var reader = new PEReader(stream);
            return reader.PEHeaders.PEHeader is not null && reader.PEHeaders.CorHeader is null;
        }
        catch
        {
            return false;
        }
    }

    private static DefaultAssemblyResolver BuildResolver(string path, string bepinexPath)
    {
        var resolver = new DefaultAssemblyResolver();
        var candidates = new List<string?> {
            Path.GetDirectoryName(path),
            bepinexPath,
            Path.Combine(bepinexPath, "core"),
            Path.Combine(bepinexPath, "plugins"),
            Path.Combine(bepinexPath, "patchers"),
        };
        var gameRoot = Directory.GetParent(Path.GetFullPath(bepinexPath))?.FullName;
        if (!string.IsNullOrWhiteSpace(gameRoot))
        {
            candidates.AddRange(Directory.EnumerateDirectories(gameRoot, "*_Data", SearchOption.TopDirectoryOnly)
                .Select(directory => Path.Combine(directory, "Managed")));
        }
        foreach (var directory in candidates.Where(value => !string.IsNullOrWhiteSpace(value) && Directory.Exists(value)).Distinct(StringComparer.OrdinalIgnoreCase))
            resolver.AddSearchDirectory(directory!);
        return resolver;
    }

    private static void WriteEvent(string type, object? payload = null)
    {
        var data = new Dictionary<string, object?> { ["event"] = type, ["version"] = 1 };
        if (payload is Dictionary<string, object?> dictionary)
        {
            foreach (var pair in dictionary) data[pair.Key] = pair.Value;
        }
        else if (payload is not null)
        {
            foreach (var property in payload.GetType().GetProperties()) data[property.Name] = property.GetValue(payload);
        }
        Console.Out.WriteLine(JsonSerializer.Serialize(data, JsonOptions));
        Console.Out.Flush();
    }
}
