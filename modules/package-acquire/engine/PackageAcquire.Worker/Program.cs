using System.Diagnostics;
using System.IO.Pipes;
using System.Text;
using System.Text.Json;
using PackageAcquire;

Console.OutputEncoding = new UTF8Encoding(false);
if (args.Length == 2 && args[0] == "--inspect")
{
    Console.WriteLine(Wire.Encode(PackageInspector.Inspect(args[1]))); return;
}
string Arg(string name, string fallback) { int i = Array.IndexOf(args, name); return i >= 0 && i + 1 < args.Length ? args[i + 1] : fallback; }
string dataRoot = Arg("--data", Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "PackageTrace", "workspaces", "default", "modules", "package.acquire"));
try
{
    using var catalog = new Catalog(dataRoot);
    using var engine = new CaptureEngine(catalog, InspectIsolated);
    async Task<string> Handle(string line)
    {
        string? requestId = null;
        try
        {
            if (line.Length > 65536) throw new CaptureException("request_too_large", "命令过大。");
            using var doc = JsonDocument.Parse(line); var request = doc.RootElement;
            requestId = request.TryGetProperty("requestId", out var r) ? r.GetString() : null;
            if (!request.TryGetProperty("apiVersion", out var v) || v.GetInt32() != 1) throw new CaptureException("api_mismatch", "接口版本不兼容。");
            string type = request.GetProperty("type").GetString() ?? "";
            var p = request.TryGetProperty("payload", out var payload) ? payload : default;
            string Text(string name) => p.GetProperty(name).GetString() ?? "";
            object? result = type switch
            {
                "health" => engine.Health(), "tasks.list" => engine.List(), "tasks.get" => engine.Get(Text("taskId")),
                "tasks.create" => engine.Create(p.Deserialize<CreateRequest>(Wire.Json) ?? throw new CaptureException("invalid_request", "输入为空。")),
                "browser.import" => engine.ImportBrowser(p.Deserialize<BrowserImportRequest>(Wire.Json) ?? throw new CaptureException("invalid_request", "浏览器下载信息为空。")),
                "browser.next" => engine.NextBrowserJob(),
                "browser.finish" => engine.FinishBrowser(Text("taskId"), Text("platform"), Text("attemptId"), Text("reason")),
                "tasks.choose" => engine.Choose(Text("taskId"), Text("platform"), Text("candidateId")),
                "reports.export" => new { path = engine.Export(Text("taskId")) },
                "artifacts.locate" => new { path = engine.ArtifactPath(Text("taskId"), Text("platform")) },
                "tasks.cancel" => Cancel(Text("taskId")),
                _ => throw new CaptureException("unknown_command", "不支持的模块命令。")
            };
            await Task.CompletedTask;
            return Wire.Encode(new { requestId, ok = true, result });
        }
        catch (CaptureException e) { return Wire.Encode(new { requestId, ok = false, error = new { code = e.Code, message = e.Message } }); }
        catch (Exception e) when (e is JsonException or KeyNotFoundException or InvalidOperationException or FormatException or ArgumentException)
        { return Wire.Encode(new { requestId, ok = false, error = new { code = "invalid_request", message = "命令字段格式不正确。" } }); }
        catch (Exception) { return Wire.Encode(new { requestId, ok = false, error = new { code = "engine_error", message = "模块处理失败；请检查数据目录是否可写。" } }); }
        object Cancel(string id) { engine.Cancel(id); return engine.Get(id); }
    }
    if (args.Contains("--stdio"))
    {
        while (await Console.In.ReadLineAsync() is { } line) Console.WriteLine(await Handle(line));
    }
    else
    {
        string name = Arg("--pipe", ""); if (string.IsNullOrWhiteSpace(name)) throw new ArgumentException("Specify --stdio or --pipe NAME.");
        using var pipe = new NamedPipeServerStream(name, PipeDirection.InOut, 1, PipeTransmissionMode.Byte, PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
        using var connectTimeout = new CancellationTokenSource(TimeSpan.FromSeconds(30));
        await pipe.WaitForConnectionAsync(connectTimeout.Token);
        using var reader = new StreamReader(pipe, new UTF8Encoding(false), false, 8192, true);
        using var writer = new StreamWriter(pipe, new UTF8Encoding(false), 8192, true) { AutoFlush = true };
        while (pipe.IsConnected && await reader.ReadLineAsync() is { } line) await writer.WriteLineAsync(await Handle(line));
    }
    await engine.StopAsync();
}
catch (Exception e) when (e is IOException or UnauthorizedAccessException or Microsoft.Data.Sqlite.SqliteException)
{ Console.Error.WriteLine("模块无法启动：数据目录正被另一实例占用，或无法访问。" ); Environment.ExitCode = 2; }

static async Task<InspectorResult> InspectIsolated(string file, CancellationToken cancellationToken)
{
    var start = new ProcessStartInfo(Environment.ProcessPath!) { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true, StandardOutputEncoding = Encoding.UTF8 };
    if (string.Equals(Path.GetFileNameWithoutExtension(Environment.ProcessPath), "dotnet", StringComparison.OrdinalIgnoreCase)) start.ArgumentList.Add(typeof(Program).Assembly.Location);
    start.ArgumentList.Add("--inspect"); start.ArgumentList.Add(file);
    using var process = Process.Start(start) ?? throw new IOException("检查进程未启动");
    using var deadline = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken); deadline.CancelAfter(TimeSpan.FromSeconds(20));
    try
    {
        var output = process.StandardOutput.ReadToEndAsync(deadline.Token);
        var error = process.StandardError.ReadToEndAsync(deadline.Token);
        await process.WaitForExitAsync(deadline.Token); string result = await output; await error;
        if (process.ExitCode != 0 || result.Length > 512000) throw new InvalidDataException("检查进程返回异常");
        return Wire.Decode<InspectorResult>(result);
    }
    catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
    { throw new CaptureException("inspection_timeout", "包结构检查超时，未提交文件库。"); }
    finally { if (!process.HasExited) process.Kill(entireProcessTree: true); }
}
