using System.Diagnostics;
using System.IO.Pipes;
using PackageTrace.Desktop;

if (args.Contains("--exit-before-ready")) { Environment.ExitCode = 2; return; }

int checks = 0;
void Check(bool condition, string name)
{
    if (!condition) throw new Exception("FAIL: " + name);
    Console.WriteLine("PASS " + name); checks++;
}
string root = Path.Combine(Path.GetTempPath(), "package-trace-startup-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(root);
try
{
    using (var lease = new FileStream(Path.Combine(root, "worker.lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None))
    {
        try { WorkerStartup.CheckWorkspace(root); throw new Exception("Lock was ignored"); }
        catch (IOException ex) { Check(ex.Message.Contains("另一个包迹窗口"), "busy workspace explains owner and retry"); }
    }
    WorkerStartup.CheckWorkspace(root);
    Check(true, "released workspace can be retried without deleting data");

    var start = new ProcessStartInfo(Environment.ProcessPath!) { UseShellExecute = false, CreateNoWindow = true };
    if (Path.GetFileNameWithoutExtension(Environment.ProcessPath!).Equals("dotnet", StringComparison.OrdinalIgnoreCase))
        start.ArgumentList.Add(typeof(Program).Assembly.Location);
    start.ArgumentList.Add("--exit-before-ready");
    using (var child = Process.Start(start)!)
    using (var pipe = new NamedPipeClientStream(".", "startup-test-" + Guid.NewGuid().ToString("N"), PipeDirection.InOut, PipeOptions.Asynchronous))
    {
        var watch = Stopwatch.StartNew();
        try { await WorkerStartup.ConnectAsync(pipe, child, CancellationToken.None); throw new Exception("Exit was ignored"); }
        catch (IOException ex) { Check(ex.Message.Contains("占用或无法访问") && watch.Elapsed < TimeSpan.FromSeconds(5), "worker exit is reported before pipe timeout"); }
    }

    using var liveProcess = Process.GetCurrentProcess();
    string name = "startup-test-" + Guid.NewGuid().ToString("N");
    using (var server = new NamedPipeServerStream(name, PipeDirection.InOut, 1, PipeTransmissionMode.Byte, PipeOptions.Asynchronous))
    using (var client = new NamedPipeClientStream(".", name, PipeDirection.InOut, PipeOptions.Asynchronous))
    {
        Task serverReady = server.WaitForConnectionAsync();
        await WorkerStartup.ConnectAsync(client, liveProcess, CancellationToken.None);
        await serverReady;
        Check(client.IsConnected, "ready worker connection survives cancellation of startup watcher");
    }
    using (var client = new NamedPipeClientStream(".", "startup-test-" + Guid.NewGuid().ToString("N"), PipeDirection.InOut, PipeOptions.Asynchronous))
    {
        try { await WorkerStartup.ConnectAsync(client, liveProcess, CancellationToken.None, 100); throw new Exception("Timeout was ignored"); }
        catch (IOException ex) { Check(ex.InnerException is TimeoutException, "startup deadline has an actionable error"); }
    }
    using (var cancel = new CancellationTokenSource(100))
    using (var client = new NamedPipeClientStream(".", "startup-test-" + Guid.NewGuid().ToString("N"), PipeDirection.InOut, PipeOptions.Asynchronous))
    {
        try { await WorkerStartup.ConnectAsync(client, liveProcess, cancel.Token); throw new Exception("Cancellation was ignored"); }
        catch (OperationCanceledException) { Check(true, "closing during startup cancels the pending pipe connection"); }
    }
    Console.WriteLine($"{checks} desktop startup checks passed.");
}
finally { Directory.Delete(root, recursive: true); }
