using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Media;
using System.Windows.Controls;
using System.Text.RegularExpressions;
using Microsoft.Web.WebView2.Core;
using PackageAcquire.Browser;

namespace PackageTrace.Desktop;

public partial class MainWindow : Window
{
    const string Origin = "https://package-trace.local";
    readonly SemaphoreSlim requestGate = new(1);
    NamedPipeClientStream? pipe; StreamReader? reader; StreamWriter? writer; Process? worker;
    readonly JsonSerializerOptions json = new(JsonSerializerDefaults.Web);
    bool closed;
    bool starting, acquireReady, browserConfigured;
    bool manualBrowser;
    string selectedModule = "package-acquire";
    readonly Dictionary<string, LocalModuleView> moduleViews = new();
    string workspaceRoot = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "PackageTrace", "workspaces", "default");
    readonly CancellationTokenSource lifetime = new();
    public MainWindow()
    {
        InitializeComponent(); Loaded += Ready; Closed += Shutdown; StateChanged += WindowStateChanged;
        WebWorkspace.WorkspaceRequested += ShowWorkspace;
        WebWorkspace.TaskCreated += id =>
        {
            if (closed) return;
            ShowWorkspace();
            Browser.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(new { @event = "browser.taskCreated", taskId = id }, json));
        };
        var args = Environment.GetCommandLineArgs(); int workspaceArg = Array.IndexOf(args, "--workspace"), dataArg = Array.IndexOf(args, "--data");
        if (workspaceArg >= 0 && workspaceArg + 1 < args.Length) workspaceRoot = Path.GetFullPath(args[workspaceArg + 1]);
        else if (dataArg >= 0 && dataArg + 1 < args.Length) workspaceRoot = Path.Combine(Path.GetFullPath(args[dataArg + 1]), "toolkit");
        string modules = Path.Combine(AppContext.BaseDirectory, "modules");
        if (Directory.Exists(modules)) foreach (string folder in Directory.EnumerateDirectories(modules))
        {
            string key = Path.GetFileName(folder);
            if (key is "package-acquire" or "mobile-forensics" or "telegram-forensics") continue;
            try
            {
                using var extra = JsonDocument.Parse(File.ReadAllText(Path.Combine(folder, "module.json")));
                if (extra.RootElement.GetProperty("hostApi").GetInt32() != 1 || extra.RootElement.GetProperty("transport").GetString() != "local-http-stdio-v1") continue;
                var nav = new ModuleNavigationItem { Content = extra.RootElement.GetProperty("displayName").GetString(), Tag = key };
                nav.Checked += SelectModule; ModuleNavigation.Children.Add(nav);
            }
            catch (Exception) { /* An incomplete additional module must not block the toolkit. */ }
        }
    }
    async void SelectModule(object sender, RoutedEventArgs e)
    {
        if (!IsInitialized) return;
        selectedModule = (string)((ModuleNavigationItem)sender).Tag;
        bool acquire = selectedModule == "package-acquire";
        PackagePanel.Visibility = acquire ? Visibility.Visible : Visibility.Hidden;
        ModulePanels.Visibility = acquire ? Visibility.Collapsed : Visibility.Visible;
        ModuleCaption.Text = acquire ? "安装包获取" : selectedModule == "mobile-forensics" ? "手机取证" : "TG 云取证 · 本地运行";
        if (acquire) return;
        foreach (var view in moduleViews.Values) view.Visibility = Visibility.Collapsed;
        if (!moduleViews.TryGetValue(selectedModule, out var current))
        { current = new LocalModuleView(); moduleViews.Add(selectedModule, current); ModulePanels.Children.Add(current); }
        current.Visibility = Visibility.Visible;
        try
        {
            string folder = Path.Combine(AppContext.BaseDirectory, "modules", selectedModule);
            using var manifest = JsonDocument.Parse(File.ReadAllText(Path.Combine(folder, "module.json")));
            string id = manifest.RootElement.GetProperty("moduleId").GetString()!;
            if (!Regex.IsMatch(id, "^[a-z][a-z0-9.]{1,80}$")) throw new InvalidDataException("模块标识无效");
            ModuleCaption.Text = manifest.RootElement.GetProperty("displayName").GetString() + " · 本地运行";
            await current.OpenAsync(folder, Path.Combine(workspaceRoot, "modules", id));
        }
        catch (Exception ex) { MessageBox.Show(this, "无法读取模块：" + ex.Message, "包迹"); }
    }
    void MinimizeWindow(object sender, RoutedEventArgs e) => SystemCommands.MinimizeWindow(this);
    void ToggleMaximize(object sender, RoutedEventArgs e)
    { if (WindowState == WindowState.Maximized) SystemCommands.RestoreWindow(this); else SystemCommands.MaximizeWindow(this); }
    void CloseWindow(object sender, RoutedEventArgs e) => SystemCommands.CloseWindow(this);
    void WindowStateChanged(object? sender, EventArgs e)
    {
        bool maximized = WindowState == WindowState.Maximized;
        MaximizeGlyph.Data = Geometry.Parse(maximized ? "M3,0.5 H10 V7 M0.5,3 H7.5 V10 H0.5 Z" : "M0.5,0.5 H9.5 V9.5 H0.5 Z");
        MaximizeButton.ToolTip = maximized ? "还原" : "最大化";
        AutomationProperties.SetName(MaximizeButton, maximized ? "还原窗口" : "最大化");
    }
    async void Ready(object sender, RoutedEventArgs e) => await StartAcquireAsync();
    async void RetryReady(object sender, RoutedEventArgs e)
    {
        if (acquireReady)
        {
            RetryStartup.Visibility = Visibility.Collapsed;
            StartupStatus.Text = "正在重新加载界面…";
            Browser.CoreWebView2.Reload();
        }
        else await StartAcquireAsync();
    }
    async Task StartAcquireAsync()
    {
        if (starting || acquireReady || closed) return;
        starting = true;
        StartupPanel.Visibility = Visibility.Visible;
        StartupStatus.Text = "正在准备你的工作空间…";
        RetryStartup.Visibility = Visibility.Collapsed;
        try
        {
            var root = AppContext.BaseDirectory;
            string module = Path.Combine(root, "modules", "package-acquire");
            using var manifest = JsonDocument.Parse(File.ReadAllText(Path.Combine(module, "module.json")));
            if (manifest.RootElement.GetProperty("moduleId").GetString() != "package.acquire" || manifest.RootElement.GetProperty("hostApi").GetInt32() != 1) throw new InvalidOperationException("模块清单不兼容。");
            string executable = Path.Combine(module, "runtime", "PackageAcquire.Worker.exe");
            string data = Path.Combine(workspaceRoot, "modules", "package.acquire");
            // A separate data root lets development checks leave the user's workspace untouched.
            var args = Environment.GetCommandLineArgs(); int dataArg = Array.IndexOf(args, "--data");
            if (dataArg >= 0 && dataArg + 1 < args.Length) data = Path.GetFullPath(args[dataArg + 1]);
            WorkerStartup.CheckWorkspace(data);
            string pipeName = "package-acquire-" + Guid.NewGuid().ToString("N");
            var start = new ProcessStartInfo(executable) { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = module };
            start.ArgumentList.Add("--pipe"); start.ArgumentList.Add(pipeName); start.ArgumentList.Add("--data"); start.ArgumentList.Add(data);
            worker = Process.Start(start) ?? throw new IOException("无法启动模块进程。");
            pipe = new NamedPipeClientStream(".", pipeName, PipeDirection.InOut, PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
            await WorkerStartup.ConnectAsync(pipe, worker, lifetime.Token);
            reader = new StreamReader(pipe, new UTF8Encoding(false)); writer = new StreamWriter(pipe, new UTF8Encoding(false)) { AutoFlush = true };
            WebWorkspace.Configure(data, EngineCommand);
            if (!browserConfigured)
            {
                var environment = await CoreWebView2Environment.CreateAsync(null, Path.Combine(data, "ui-profile"));
                if (closed) return;
                await Browser.EnsureCoreWebView2Async(environment);
                if (closed) return;
                Browser.CoreWebView2.SetVirtualHostNameToFolderMapping("package-trace.local", Path.Combine(module, "ui"), CoreWebView2HostResourceAccessKind.DenyCors);
                Browser.CoreWebView2.Settings.AreHostObjectsAllowed = false;
                Browser.CoreWebView2.Settings.AreDevToolsEnabled = false;
                Browser.CoreWebView2.Settings.AreDefaultContextMenusEnabled = false;
                Browser.CoreWebView2.NavigationStarting += (_, ev) => { if (!Trusted(ev.Uri)) ev.Cancel = true; };
                Browser.CoreWebView2.NewWindowRequested += (_, ev) => ev.Handled = true;
                Browser.CoreWebView2.PermissionRequested += (_, ev) => ev.State = CoreWebView2PermissionState.Deny;
                Browser.CoreWebView2.DownloadStarting += (_, ev) => ev.Cancel = true;
                Browser.CoreWebView2.WebMessageReceived += Message;
                Browser.CoreWebView2.NavigationCompleted += (_, ev) =>
                {
                    if (closed) return;
                    StartupPanel.Visibility = ev.IsSuccess ? Visibility.Collapsed : Visibility.Visible;
                    if (!ev.IsSuccess) { StartupStatus.Text = "界面加载失败，请检查发行包文件后重试。"; RetryStartup.Visibility = Visibility.Visible; }
                };
                    browserConfigured = true;
            }
            Browser.CoreWebView2.Navigate(Origin + "/index.html?desktop=1&embed=1");
            acquireReady = true;
            _ = AutomaticLoop();
        }
        catch (Exception error)
        {
            await StopAcquireWorkerAsync();
            if (!closed)
            {
                StartupStatus.Text = "模块启动失败：" + (error is UnauthorizedAccessException ? "无法写入安装包工作空间，请检查目录权限后重试。" : error.Message);
                RetryStartup.Visibility = Visibility.Visible;
            }
        }
        finally { starting = false; }
    }
    static bool Trusted(string url) => Uri.TryCreate(url, UriKind.Absolute, out var u) && u.Scheme == "https" && u.Host == "package-trace.local" && u.IsDefaultPort;
    void ShowWorkspace() { manualBrowser = false; WebWorkspace.Visibility = Visibility.Collapsed; Browser.Visibility = Visibility.Visible; }
    async Task AutomaticLoop()
    {
        while (!closed)
        {
            try
            {
                await Task.Delay(700, lifetime.Token);
                if (manualBrowser || WebWorkspace.DownloadRunning) continue;
                var next = await EngineCommand("browser.next", new { });
                if (next.ValueKind == JsonValueKind.Null) continue;
                var job = next.Deserialize<AutomaticJob>(json)!;
                Browser.Visibility = Visibility.Collapsed; WebWorkspace.Visibility = Visibility.Visible;
                var run = WebWorkspace.RunAutomaticAsync(job, lifetime.Token);
                while (!run.IsCompleted && !closed)
                {
                    await Task.WhenAny(run, Task.Delay(700, lifetime.Token));
                    if (run.IsCompleted || closed) break;
                    var task = await EngineCommand("tasks.get", new { taskId = job.TaskId });
                    var branch = task.GetProperty("branches").EnumerateArray().First(b => b.GetProperty("platform").GetString() == job.Platform);
                    if (branch.GetProperty("state").GetString() == "cancelled") WebWorkspace.StopAutomatic(job.TaskId);
                }
                if (closed) return;
                var outcome = await run;
                if (outcome.Reason == "stopped") await EngineCommand("tasks.cancel", new { taskId = job.TaskId });
                else await EngineCommand("browser.finish", new { taskId = job.TaskId, platform = job.Platform, attemptId = job.AttemptId, reason = outcome.Reason });
                ShowWorkspace();
                Browser.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(new { @event = "browser.taskCreated", taskId = job.TaskId }, json));
            }
            catch (OperationCanceledException) { return; }
            catch (Exception)
            {
                if (closed) return;
                WebWorkspace.StopAutomatic(); ShowWorkspace();
                // A failed bridge is not permission to repeat a webpage action.
                Browser.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(new { @event = "browser.error", message = "自动浏览连接中断，请重新打开软件后重试。" }, json));
                return;
            }
        }
    }
    async Task<string> SendWorker(string text, string? requestId)
    {
        await requestGate.WaitAsync();
        try
        {
            if (closed || writer is null || reader is null) throw new IOException("引擎尚未连接。");
            await writer.WriteLineAsync(text);
            string result = await reader.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(30)) ?? throw new IOException("引擎连接已结束。");
            using var response = JsonDocument.Parse(result);
            if (response.RootElement.GetProperty("requestId").GetString() != requestId) throw new IOException("引擎响应标识不一致。");
            return result;
        }
        finally { requestGate.Release(); }
    }
    async Task<JsonElement> EngineCommand(string type, object payload)
    {
        string requestId = Guid.NewGuid().ToString("N");
        using var result = JsonDocument.Parse(await SendWorker(JsonSerializer.Serialize(new { apiVersion = 1, requestId, type, payload }, json), requestId));
        if (!result.RootElement.GetProperty("ok").GetBoolean()) throw new IOException(result.RootElement.GetProperty("error").GetProperty("message").GetString());
        return result.RootElement.GetProperty("result").Clone();
    }
    async void Message(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (!Trusted(e.Source) || closed) return;
        string? requestId = null;
        try
        {
            string text = e.WebMessageAsJson;
            if (text.Length > 65536) throw new InvalidDataException("命令过大。");
            using var doc = JsonDocument.Parse(text); requestId = doc.RootElement.GetProperty("requestId").GetString();
            var type = doc.RootElement.GetProperty("type").GetString();
            if (type == "browser.open")
            {
                if (WebWorkspace.AutomaticRunning) throw new InvalidOperationException("正在自动获取，请先停止自动操作后再手动浏览。");
                manualBrowser = true;
                var payload = doc.RootElement.GetProperty("payload");
                string? url = payload.TryGetProperty("url", out var u) ? u.GetString() : null;
                string platform = payload.TryGetProperty("platform", out var p) ? p.GetString() ?? "android" : "android";
                Browser.Visibility = Visibility.Collapsed; WebWorkspace.Visibility = Visibility.Visible;
                try { await WebWorkspace.OpenAsync(url, platform); }
                catch { ShowWorkspace(); throw; }
                if (!closed) Browser.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(new { requestId, ok = true, result = new { opened = true } }, json));
                return;
            }
            if (type == "tasks.cancel") WebWorkspace.StopAutomatic(doc.RootElement.GetProperty("payload").GetProperty("taskId").GetString());
            if (type is not ("health" or "tasks.list" or "tasks.get" or "tasks.create" or "tasks.choose" or "tasks.cancel" or "reports.export" or "artifacts.locate")) throw new InvalidOperationException("不支持的命令。");
            string result = await SendWorker(text, requestId);
            using var response = JsonDocument.Parse(result);
            if (response.RootElement.GetProperty("requestId").GetString() != requestId) throw new IOException("引擎响应标识不一致。");
            if (response.RootElement.GetProperty("ok").GetBoolean() && type is "artifacts.locate" or "reports.export")
            {
                string path = response.RootElement.GetProperty("result").GetProperty("path").GetString()!;
                if (File.Exists(path)) { var explorer = new ProcessStartInfo("explorer.exe") { UseShellExecute = true }; explorer.Arguments = "/select,\"" + path + "\""; Process.Start(explorer); }
            }
            if (!closed) Browser.CoreWebView2.PostWebMessageAsJson(result);
        }
        catch (Exception ex) { if (!closed) Browser.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(new { requestId, ok = false, error = new { code = "bridge_error", message = ex is InvalidOperationException ? ex.Message : "引擎或浏览器连接失败，请关闭程序后重新打开。" } }, json)); }
    }
    void Shutdown(object? sender, EventArgs e)
    {
        foreach (var module in moduleViews.Values) module.Dispose();
        closed = true; lifetime.Cancel(); WebWorkspace.Dispose(); Browser.Dispose();
        _ = StopAcquireWorkerAsync();
    }
    async Task StopAcquireWorkerAsync()
    {
        var child = worker; worker = null;
        pipe?.Dispose(); pipe = null; reader = null; writer = null;
        // Closing the pipe requests a graceful worker shutdown. Force only after a bounded drain.
        if (child is null) return;
        await Task.Run(() => { try { if (!child.WaitForExit(10000)) { child.Kill(true); child.WaitForExit(5000); } } catch (InvalidOperationException) { } finally { child.Dispose(); } });
    }
}
