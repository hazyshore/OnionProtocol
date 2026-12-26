using System.Net;
using System.Text.Json;
using MonoTorrent;
using MonoTorrent.Client;

namespace OnionProtocol.MonoTorrentHost;

internal sealed record TransferRequest(
    string TorrentPath,
    string Destination,
    string CacheDirectory,
    string[] SelectedPaths,
    int ListenPort,
    bool PortForward,
    int DownloadLimit,
    int UploadLimit,
    bool SeedAfterComplete,
    string CompletionPath);

internal static class Program
{
    private static readonly JsonSerializerOptions JsonOptions = new() { PropertyNamingPolicy = JsonNamingPolicy.CamelCase };

    public static async Task<int> Main(string[] args)
    {
        try
        {
            if (args.Length != 1 || !File.Exists(args[0]))
                throw new ArgumentException("Expected one request JSON file path.");

            var request = JsonSerializer.Deserialize<TransferRequest>(await File.ReadAllTextAsync(args[0]), JsonOptions)
                          ?? throw new ArgumentException("Invalid transfer request.");
            return await TransferAsync(request);
        }
        catch (OperationCanceledException)
        {
            WriteEvent("cancelled");
            return 2;
        }
        catch (Exception exception)
        {
            WriteEvent("error", new { message = exception.Message });
            return 1;
        }
    }

    private static async Task<int> TransferAsync(TransferRequest request)
    {
        var torrentPath = Path.GetFullPath(request.TorrentPath);
        var destination = Path.GetFullPath(request.Destination);
        var cacheDirectory = Path.GetFullPath(request.CacheDirectory);
        var completionPath = Path.GetFullPath(request.CompletionPath);
        Directory.CreateDirectory(destination);
        Directory.CreateDirectory(cacheDirectory);
        Directory.CreateDirectory(Path.GetDirectoryName(completionPath)!);
        File.Delete(completionPath);

        var torrent = await Torrent.LoadAsync(torrentPath);
        var engineSettings = new EngineSettingsBuilder {
            DhtEndPoint = null,
            CacheDirectory = cacheDirectory,
            AllowPortForwarding = request.PortForward,
            AllowLocalPeerDiscovery = false,
            ListenEndPoints = new Dictionary<string, IPEndPoint> {
                { "ipv4", new IPEndPoint(IPAddress.Any, request.ListenPort == 0 ? 0 : Math.Clamp(request.ListenPort, 1024, 65535)) }
            },
            MaximumHalfOpenConnections = 15,
            MaximumConnections = 200,
        }.ToSettings();

        using var engine = new ClientEngine(engineSettings);
        var torrentSettings = new TorrentSettingsBuilder {
            AllowInitialSeeding = true,
            AllowDht = false,
            AllowPeerExchange = true,
            MaximumConnections = 120,
            UploadSlots = 20,
            MaximumDownloadRate = Math.Max(0, request.DownloadLimit),
            MaximumUploadRate = Math.Max(0, request.UploadLimit),
        }.ToSettings();
        var manager = await engine.AddAsync(torrent, destination, torrentSettings);
        var selected = new HashSet<string>(request.SelectedPaths ?? Array.Empty<string>(), StringComparer.OrdinalIgnoreCase);
        if (manager.Files.Any(file => !IsSafeRelativePath(file.Path)))
            throw new ArgumentException("Torrent metadata contains an unsafe file path.");
        var selectedFiles = manager.Files.Where(file => selected.Count == 0 || selected.Contains(NormalizePath(file.Path))).ToArray();
        if (selected.Count > 0 && selectedFiles.Length != selected.Count)
            throw new ArgumentException("Requested Torrent file is missing from metadata.");
        if (selectedFiles.Length == 0)
            throw new ArgumentException("Torrent selection is empty.");

        foreach (var file in manager.Files)
            await manager.SetFilePriorityAsync(file, selectedFiles.Contains(file) ? Priority.High : Priority.DoNotDownload);

        using var cancellation = new CancellationTokenSource();
        Console.CancelKeyPress += (_, eventArgs) => {
            eventArgs.Cancel = true;
            cancellation.Cancel();
        };
        await manager.StartAsync();
        WriteEvent("started", new { files = selectedFiles.Length });
        try
        {
            while (!selectedFiles.All(file => file.BitField.PercentComplete >= 100d))
            {
                cancellation.Token.ThrowIfCancellationRequested();
                WriteEvent("progress", new {
                    completed = selectedFiles.Sum(file => (long)(file.Length * (file.BitField.PercentComplete / 100d))),
                    total = selectedFiles.Sum(file => file.Length),
                    downloadRate = manager.Monitor.DownloadRate,
                    uploadRate = manager.Monitor.UploadRate,
                    peers = manager.OpenConnections,
                });
                await Task.Delay(500, cancellation.Token);
            }
            WriteEvent("complete", new { uploadRate = manager.Monitor.UploadRate, peers = manager.OpenConnections });
            await File.WriteAllTextAsync(completionPath, "complete", cancellation.Token);
            while (request.SeedAfterComplete)
            {
                cancellation.Token.ThrowIfCancellationRequested();
                await Task.Delay(TimeSpan.FromSeconds(5), cancellation.Token);
            }
            return 0;
        }
        finally
        {
            await manager.StopAsync();
        }
    }

    private static string NormalizePath(string path) => path.Replace('\\', '/').TrimStart('/');

    private static bool IsSafeRelativePath(string path)
    {
        var normalized = NormalizePath(path);
        return normalized.Length > 0
               && !Path.IsPathRooted(path)
               && normalized.Split('/').All(part => part is not "" and not "." and not "..");
    }

    private static void WriteEvent(string type, object? payload = null)
    {
        var data = new Dictionary<string, object?> { ["event"] = type };
        if (payload is not null)
        {
            foreach (var property in payload.GetType().GetProperties())
                data[property.Name] = property.GetValue(payload);
        }
        Console.Out.WriteLine(JsonSerializer.Serialize(data, JsonOptions));
        Console.Out.Flush();
    }
}
