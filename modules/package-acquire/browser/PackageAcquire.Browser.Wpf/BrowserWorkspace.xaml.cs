using System.Collections.ObjectModel;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.Wpf;

namespace PackageAcquire.Browser;

public sealed record BrowserCandidate(string Url, string DisplayUrl, string Title, string Detail, string Method)
{
    public override string ToString() => $"{Title} · {DisplayUrl} · {Detail}";
}
public sealed record ObservedResponse(string Url, string Method, int Status);

/// <summary>Module-owned, untrusted web surface. Only the host supplies the private engine delegate.</summary>
public partial class BrowserWorkspace : UserControl, IDisposable
{
    const long MaxFile = 512L * 1024 * 1024;
    readonly Dictionary<string, WebView2> views = [];
    readonly List<ObservedResponse> trail = [];
    CoreWebView2Environment? environment;
    WebView2? active;
    CoreWebView2DownloadOperation? download;
    Func<string, object, Task<JsonElement>>? command;
    string root = "", currentProfile = "", lastPage = "", generation = Guid.NewGuid().ToString("N");
    bool switching, disposed;
    public ObservableCollection<BrowserCandidate> Candidates { get; } = [];
    public event Action? WorkspaceRequested;
    public event Action<string>? TaskCreated;
    public BrowserWorkspace() { InitializeComponent(); }
    public void Configure(string dataRoot, Func<string, object, Task<JsonElement>> execute) { root = dataRoot; command = execute; }

    public async Task OpenAsync(string? url, string platform)
    {
        if (disposed) throw new ObjectDisposedException(nameof(BrowserWorkspace));
        if (command is null) throw new InvalidOperationException("浏览器尚未连接模块。");
        if (switching) return;
        switching = true; Platform.IsEnabled = false; GoButton.IsEnabled = false;
        try
        {
            if (string.IsNullOrEmpty(platform)) platform = currentProfile;
            platform = platform is "ios" or "desktop" ? platform : "android";
            Platform.SelectedIndex = platform == "ios" ? 1 : platform == "desktop" ? 2 : 0;
            if (!views.TryGetValue(platform, out var view))
            {
                environment ??= await CoreWebView2Environment.CreateAsync(null, Path.Combine(root, "browser-profile"));
                var options = environment.CreateCoreWebView2ControllerOptions(); options.ProfileName = "capture-" + generation + "-" + platform; options.IsInPrivateModeEnabled = true;
                view = new WebView2 { DefaultBackgroundColor = System.Drawing.Color.White };
                WebSurface.Children.Add(view);
                try { await view.EnsureCoreWebView2Async(environment, options); ConfigureView(view, platform); await ConfigureViewportAsync(view, platform); views.Add(platform, view); }
                catch { WebSurface.Children.Remove(view); view.Dispose(); throw; }
            }
            foreach (var item in views.Values) item.Visibility = item == view ? Visibility.Visible : Visibility.Collapsed;
            if (active != view) { Candidates.Clear(); CandidateCount.Text = "0"; trail.Clear(); }
            active = view; currentProfile = platform;
            if (!string.IsNullOrWhiteSpace(url)) Navigate(url);
            else if (view.Source?.Scheme is "http" or "https") { Address.Text = view.Source.AbsoluteUri; EmptyPanel.Visibility = Visibility.Collapsed; }
            else { Address.Text = ""; view.Visibility = Visibility.Collapsed; EmptyPanel.Visibility = Visibility.Visible; }
            UpdateHistory();
        }
        finally { switching = false; Platform.IsEnabled = true; GoButton.IsEnabled = true; }
    }
    void ConfigureView(WebView2 view, string platform)
    {
        var core = view.CoreWebView2;
        core.Settings.AreHostObjectsAllowed = false; core.Settings.IsWebMessageEnabled = false;
        core.Settings.AreDevToolsEnabled = false; core.Settings.AreDefaultContextMenusEnabled = false;
        core.Settings.IsPasswordAutosaveEnabled = false; core.Settings.IsGeneralAutofillEnabled = false;
        if (platform == "ios") core.Settings.UserAgent = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 Version/17.5 Mobile/15E148 Safari/604.1";
        if (platform == "android") core.Settings.UserAgent = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/124.0.0.0 Mobile Safari/537.36";
        core.PermissionRequested += (_, e) => e.State = CoreWebView2PermissionState.Deny;
        core.NavigationStarting += (_, e) =>
        {
            if (!HttpUrl(e.Uri, out var target)) { e.Cancel = true; CaptureScheme(e.Uri); return; }
            if (AutomaticRunning && ++automaticNavigations > 12) { e.Cancel = true; CompleteAutomatic("page_error"); return; }
            if (view != active) return;
            PageStatus.Text = "正在打开网页…"; EmptyPanel.Visibility = Visibility.Collapsed;
        };
        core.FrameNavigationStarting += (_, e) => { if (Uri.TryCreate(e.Uri, UriKind.Absolute, out var u) && u.Scheme is not ("http" or "https" or "about" or "data" or "blob")) e.Cancel = true; };
        core.LaunchingExternalUriScheme += (_, e) => { e.Cancel = true; CaptureScheme(e.Uri); };
        core.NewWindowRequested += (_, e) =>
        {
            e.Handled = true;
            if (HttpUrl(e.Uri, out var target) && view == active)
            { string uri = e.Uri; AddCandidate(uri, "网页弹出入口", "点击候选可在当前页打开", "GET"); if (e.IsUserInitiated || AutomaticRunning) Dispatcher.BeginInvoke(() => Navigate(uri)); }
            else CaptureScheme(e.Uri);
        };
        core.SourceChanged += (_, _) =>
        { if (view == active && HttpUrl(core.Source, out _)) { lastPage = core.Source; Address.Text = core.Source; UpdateHistory(); } };
        core.HistoryChanged += (_, _) => { if (view == active) UpdateHistory(); };
        core.NavigationCompleted += (_, e) =>
        {
            if (view != active || disposed) return;
            PageStatus.Text = e.IsSuccess ? "网页已载入 · " + SafeDisplay(core.Source) : "页面未完成加载：" + e.WebErrorStatus + "。下载响应可能已转入下方处理。";
            UpdateHistory();
        };
        core.WebResourceResponseReceived += (_, e) =>
        {
            if (view != active || disposed) return;
            try
            {
                string url = e.Request.Uri, method = e.Request.Method; int status = e.Response.StatusCode;
                if (!HttpUrl(url, out var target)) return;
                string type = Header(e.Response.Headers, "Content-Type"), disposition = Header(e.Response.Headers, "Content-Disposition");
                if (PackageHint(url) || type.Contains("plist", StringComparison.OrdinalIgnoreCase) || type.Contains("android.package", StringComparison.OrdinalIgnoreCase) || PackageHint(disposition))
                    AddCandidate(url, url.Contains(".plist", StringComparison.OrdinalIgnoreCase) ? "OTA 安装清单" : "安装包候选", $"{method} · HTTP {status}", method);
                if (trail.Count >= 80) trail.RemoveAt(0);
                trail.Add(new(url, method, status));
                if (status is >= 300 and < 400 && Header(e.Response.Headers, "Location") is { Length: > 0 } location && Uri.TryCreate(new Uri(url), location, out var next) && PackageHint(next.AbsoluteUri))
                    AddCandidate(next.AbsoluteUri, "重定向下载入口", "尚未确认文件格式", "GET");
            }
            catch (Exception ex) when (ex is ArgumentException or InvalidOperationException or System.Runtime.InteropServices.COMException) { }
        };
        core.WebResourceResponseReceived += async (_, e) => { if (view == active && !disposed) await InspectManifestResponse(e); };
        core.DownloadStarting += (_, e) => StartDownload(view, e);
    }
    static string Header(CoreWebView2HttpResponseHeaders headers, string name) => headers.Contains(name) ? headers.GetHeader(name) : "";
    static bool HttpUrl(string value, out Uri? url)
    {
        if (value.Length <= 16384 && Uri.TryCreate(value, UriKind.Absolute, out url) && url.Scheme is "http" or "https" && url.UserInfo.Length == 0 && url.Host != "package-trace.local") return true;
        url = null; return false;
    }
    static bool PackageHint(string value) => new[] { ".apk", ".ipa", ".plist" }.Any(s => value.Contains(s, StringComparison.OrdinalIgnoreCase));
    static string SafeDisplay(string value)
    {
        if (!HttpUrl(value, out var url)) return "临时下载地址";
        return url!.GetLeftPart(UriPartial.Path) + (url.Query.Length > 0 ? "?[参数已隐藏]" : "");
    }
    void Navigate(string value)
    {
        if (active is null) return;
        value = value.Trim();
        if (!HttpUrl(value, out var url)) { if (!CaptureScheme(value)) PageStatus.Text = "请输入完整的 HTTP(S) 网页地址。"; return; }
        lastPage = url!.AbsoluteUri; Address.Text = lastPage; active.Visibility = Visibility.Visible; EmptyPanel.Visibility = Visibility.Collapsed; active.CoreWebView2.Navigate(lastPage);
    }
    bool CaptureScheme(string value)
    {
        if (value.StartsWith("itms-services:", StringComparison.OrdinalIgnoreCase) && value.Length <= 16384)
        {
            try
            {
                var part = new Uri(value).Query.TrimStart('?').Split('&').FirstOrDefault(s => s.StartsWith("url=", StringComparison.OrdinalIgnoreCase));
                if (part is not null && HttpUrl(Uri.UnescapeDataString(part[4..]), out var manifest))
                { AddCandidate(manifest!.AbsoluteUri, "iOS 安装清单", "已拦截安装协议；不会调用系统安装器", "GET"); PageStatus.Text = "发现 iOS 清单，请在右侧选择并获取。"; if (automaticJob is not null) FollowManifest(manifest.AbsoluteUri); return true; }
            }
            catch (UriFormatException) { }
        }
        return false;
    }
    void AddCandidate(string url, string title, string detail, string method)
    {
        if (!HttpUrl(url, out _) || Candidates.Any(c => c.Url == url && c.Method == method)) return;
        if (Candidates.Count >= 100) Candidates.RemoveAt(0);
        Candidates.Add(new(url, SafeDisplay(url), title, detail, method)); CandidateCount.Text = Candidates.Count.ToString();
    }
    void StartDownload(WebView2 view, CoreWebView2DownloadStartingEventArgs e)
    {
        e.Handled = true;
        if (disposed || download is not null || e.DownloadOperation.TotalBytesToReceive > MaxFile)
        { e.Cancel = true; DownloadStatus.Text = "下载未开始：已有下载正在处理，或文件超过 512 MB。"; return; }
        var job = automaticJob; bool manifestDownload = job is not null && expectedManifest is not null;
        string id = Guid.NewGuid().ToString("N"), path = Path.Combine(root, "browser-inbox", id + ".part");
        try { Directory.CreateDirectory(Path.GetDirectoryName(path)!); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { e.Cancel = true; DownloadStatus.Text = "下载目录不可写。"; return; }
        string source = e.DownloadOperation.Uri, page = HttpUrl(view.CoreWebView2.Source, out _) ? view.CoreWebView2.Source : lastPage;
        if (!HttpUrl(page, out _) && HttpUrl(source, out _)) page = source;
        if (!HttpUrl(page, out _)) { e.Cancel = true; DownloadStatus.Text = "下载缺少可记录的网页来源。"; return; }
        // Keep provenance inside the worker's 64 KiB command envelope, even for long URLs.
        int budget = 12000;
        var observations = trail.AsEnumerable().Reverse().Where(h => { budget -= JsonSerializer.Serialize(h).Length; return budget >= 0; }).Reverse().ToArray();
        var operation = e.DownloadOperation; bool finished = false;
        e.ResultFilePath = path; download = operation; ResetButton.IsEnabled = false; CancelDownloadButton.Visibility = Visibility.Visible;
        DownloadStatus.Text = "正在接收网页下载，保留当前会话…";
        EventHandler<object>? bytes = null, state = null;
        bytes = (_, _) =>
        {
            if (disposed) return;
            if (operation.BytesReceived > MaxFile) { operation.Cancel(); DownloadStatus.Text = "文件超过 512 MB，已取消。"; }
            else DownloadStatus.Text = $"网页下载：{operation.BytesReceived / 1048576d:F1} MB · 接收完成后检查并归档";
        };
        state = async (_, _) =>
        {
            if (finished || operation.State == CoreWebView2DownloadState.InProgress) return;
            finished = true; operation.BytesReceivedChanged -= bytes; operation.StateChanged -= state;
            try
            {
                if (disposed || operation.State != CoreWebView2DownloadState.Completed) { DownloadStatus.Text = "下载已取消或中断：" + operation.InterruptReason; if (job == automaticJob) CompleteAutomatic("download_failed"); return; }
                if (job is not null && (job != automaticJob || automaticResult?.Task.IsCompleted == true)) return;
                if (manifestDownload)
                {
                    byte[] prefix = new byte[2]; using (var input = File.OpenRead(path)) input.ReadExactly(prefix);
                    if (prefix[0] != 0x50 || prefix[1] != 0x4b)
                    {
                        if (new FileInfo(path).Length > 2 * 1024 * 1024) { CompleteAutomatic("manifest_error"); return; }
                        byte[] bytes = await File.ReadAllBytesAsync(path);
                        // Release this operation before following the package URL.
                        download = null; HandleManifest(bytes, source, job!); return;
                    }
                }
                DownloadStatus.Text = "文件接收完成，正在交给获取引擎…";
                var task = await command!("browser.import", new { fileId = id, pageUrl = page, downloadUrl = source, trail = observations, taskId = job?.TaskId, platform = job?.Platform, attemptId = job?.AttemptId });
                // The worker owns the temporary file after accepting the task.
                path = ""; DownloadStatus.Text = "已交给工作台检查格式、包信息与文件哈希。";
                if (job is not null) { if (job == automaticJob) CompleteAutomatic("imported"); }
                else if (!disposed) TaskCreated?.Invoke(task.GetProperty("id").GetString()!);
            }
            catch (Exception) { DownloadStatus.Text = "文件无法交给引擎。请检查工作区连接后重新下载。"; if (job == automaticJob) CompleteAutomatic("download_failed"); }
            finally
            {
                if (download == operation) download = null; ResetButton.IsEnabled = !AutomaticRunning; CancelDownloadButton.Visibility = download is null ? Visibility.Collapsed : Visibility.Visible;
                if (path.Length > 0) DeletePartial(path);
            }
        };
        operation.BytesReceivedChanged += bytes; operation.StateChanged += state;
        if (operation.State != CoreWebView2DownloadState.InProgress) state(operation, EventArgs.Empty);
    }
    static void DeletePartial(string path) { try { File.Delete(path); } catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { } }
    void UpdateHistory() { BackButton.IsEnabled = !AutomaticRunning && active?.CoreWebView2?.CanGoBack == true; ForwardButton.IsEnabled = !AutomaticRunning && active?.CoreWebView2?.CanGoForward == true; }
    void BackToWorkspace(object sender, RoutedEventArgs e) => WorkspaceRequested?.Invoke();
    void GoBack(object sender, RoutedEventArgs e) { if (active?.CoreWebView2?.CanGoBack == true) active.CoreWebView2.GoBack(); }
    void GoForward(object sender, RoutedEventArgs e) { if (active?.CoreWebView2?.CanGoForward == true) active.CoreWebView2.GoForward(); }
    void ReloadPage(object sender, RoutedEventArgs e) { if (!AutomaticRunning && active?.Source is not null) active.Reload(); }
    void GoAddress(object sender, RoutedEventArgs e) => Navigate(Address.Text);
    void AddressKeyDown(object sender, KeyEventArgs e) { if (e.Key == Key.Enter) { e.Handled = true; Navigate(Address.Text); } }
    async void PlatformChanged(object sender, SelectionChangedEventArgs e)
    {
        if (switching || active is null) return;
        try { await OpenAsync(Address.Text, Platform.SelectedIndex == 1 ? "ios" : Platform.SelectedIndex == 2 ? "desktop" : "android"); }
        catch (Exception) { PageStatus.Text = "无法切换网页会话，请重新打开软件。"; }
    }
    void CandidateChanged(object sender, SelectionChangedEventArgs e)
    { bool get = CandidateList.SelectedItem is BrowserCandidate c && c.Method == "GET"; OpenCandidateButton.IsEnabled = get; SendCandidateButton.IsEnabled = get; }
    void OpenCandidate(object sender, RoutedEventArgs e) { if (CandidateList.SelectedItem is BrowserCandidate c && c.Method == "GET") Navigate(c.Url); }
    async Task SendToEngine(string url, string? platform = null)
    {
        if (!HttpUrl(url, out _)) { PageStatus.Text = "请先打开有效的网页地址。"; return; }
        try
        {
            var task = await command!("tasks.create", new { url, platform = platform ?? (currentProfile == "desktop" ? "all" : currentProfile), mode = "acquire", commandId = Guid.NewGuid().ToString("N") });
            TaskCreated?.Invoke(task.GetProperty("id").GetString()!);
        }
        catch (Exception) { PageStatus.Text = "任务未创建，请检查引擎连接。"; }
    }
    async void SendCandidate(object sender, RoutedEventArgs e)
    {
        if (CandidateList.SelectedItem is not BrowserCandidate c || c.Method != "GET") return;
        string path = new Uri(c.Url).AbsolutePath;
        string? platform = c.Title.Contains("清单") || path.EndsWith(".ipa", StringComparison.OrdinalIgnoreCase) ? "ios" : path.EndsWith(".apk", StringComparison.OrdinalIgnoreCase) ? "android" : null;
        await SendToEngine(c.Url, platform);
    }
    async void SendCurrentPage(object sender, RoutedEventArgs e) => await SendToEngine(active?.Source?.AbsoluteUri ?? "");
    void CancelDownload(object sender, RoutedEventArgs e) => download?.Cancel();
    async void ResetSession(object sender, RoutedEventArgs e)
    {
        if (download is not null || switching) return;
        string profile = currentProfile;
        foreach (var view in views.Values) view.Dispose(); views.Clear(); WebSurface.Children.Clear(); active = null;
        Candidates.Clear(); trail.Clear(); CandidateCount.Text = "0"; lastPage = ""; generation = Guid.NewGuid().ToString("N");
        try { await OpenAsync(null, profile); PageStatus.Text = "已创建新的空白浏览会话。"; }
        catch (Exception) { PageStatus.Text = "新会话无法启动，请重新打开软件。"; }
    }
    public void Dispose()
    {
        disposed = true; StopAutomatic(); download?.Cancel(); foreach (var view in views.Values) view.Dispose(); views.Clear(); active = null;
    }
}
