using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.Wpf;
using Microsoft.Win32;

namespace PackageTrace.Desktop;

/// <summary>Generic host for independently packaged local-http-stdio-v1 modules.</summary>
public sealed class LocalModuleView : Grid, IDisposable
{
    readonly WebView2 browser = new() { DefaultBackgroundColor = System.Drawing.Color.FromArgb(247, 248, 252) };
    readonly TextBlock status = new() { Text = "正在启动本地模块…", TextWrapping = TextWrapping.Wrap, Margin = new Thickness(50), VerticalAlignment = VerticalAlignment.Center, HorizontalAlignment = HorizontalAlignment.Center, Foreground = new SolidColorBrush(Color.FromRgb(113, 105, 153)) };
    Process? process;
    string? origin;
    string token = Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
    bool started, disposed;
    readonly HttpClient http = new(new HttpClientHandler { AllowAutoRedirect = false });
    public LocalModuleView() { Children.Add(browser); Children.Add(status); }

    public async Task OpenAsync(string moduleDirectory, string dataRoot)
    {
        if (started) return;
        started = true;
        try
        {
            using var manifest = JsonDocument.Parse(File.ReadAllText(Path.Combine(moduleDirectory, "module.json")));
            var m = manifest.RootElement;
            if (m.GetProperty("hostApi").GetInt32() != 1 || m.GetProperty("transport").GetString() != "local-http-stdio-v1") throw new InvalidDataException("模块协议不兼容。");
            string id = m.GetProperty("moduleId").GetString()!;
            string executable = Path.GetFullPath(Path.Combine(moduleDirectory, m.GetProperty("entry").GetString()!));
            if (!executable.StartsWith(Path.GetFullPath(moduleDirectory) + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException("模块入口越界。");
            Directory.CreateDirectory(dataRoot);
            var start = new ProcessStartInfo(executable) { WorkingDirectory = moduleDirectory, UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true, StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8 };
            start.Environment["PYTHONUTF8"] = "1";
            process = Process.Start(start) ?? throw new IOException("无法启动模块服务。");
            // Keep stderr drained without copying possibly sensitive request details to a global log.
            _ = Task.Run(async () => { while (await process.StandardError.ReadLineAsync() is not null) { } });
            await process.StandardInput.WriteLineAsync(JsonSerializer.Serialize(new { token, dataRoot }));
            await process.StandardInput.FlushAsync();
            string line = await process.StandardOutput.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(45)) ?? throw new IOException("模块服务未能启动，请检查目录是否被另一个窗口使用。");
            using var ready = JsonDocument.Parse(line);
            if (ready.RootElement.GetProperty("type").GetString() != "ready" || ready.RootElement.GetProperty("moduleId").GetString() != id) throw new InvalidDataException("模块握手不匹配。");
            origin = ready.RootElement.GetProperty("origin").GetString();
            if (!Uri.TryCreate(origin, UriKind.Absolute, out var address) || address.Scheme != "http" || address.Host != "127.0.0.1" || address.AbsolutePath != "/") throw new InvalidDataException("模块未提供本地地址。");
            if (disposed) return;
            var environment = await CoreWebView2Environment.CreateAsync(null, Path.Combine(dataRoot, "ui-profile"));
            await browser.EnsureCoreWebView2Async(environment);
            var web = browser.CoreWebView2;
            web.Settings.AreHostObjectsAllowed = false;
            web.Settings.AreDevToolsEnabled = false;
            web.Settings.AreDefaultContextMenusEnabled = false;
            web.PermissionRequested += (_, e) => e.State = CoreWebView2PermissionState.Deny;
            web.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
            web.WebResourceRequested += (_, e) =>
            {
                if (OwnOrigin(e.Request.Uri)) e.Request.Headers.SetHeader("X-PackageTrace-Token", token);
                else if (!e.Request.Uri.StartsWith("data:", StringComparison.Ordinal) && !e.Request.Uri.StartsWith("blob:", StringComparison.Ordinal))
                    e.Response = environment.CreateWebResourceResponse(Stream.Null, 403, "External resources disabled", "");
            };
            web.NavigationStarting += (_, e) => { if (!OwnUi(e.Uri)) e.Cancel = true; };
            web.NewWindowRequested += (_, e) => e.Handled = true;
            web.DownloadStarting += (_, e) => e.Cancel = true;
            web.WebMessageReceived += async (_, e) =>
            {
                if (!OwnUi(e.Source)) return;
                try
                {
                    using var doc = JsonDocument.Parse(e.WebMessageAsJson);
                    string? type = doc.RootElement.GetProperty("type").GetString();
                    if (type == "module.download") await SaveExport(doc.RootElement.GetProperty("url").GetString()!);
                }
                catch (Exception ex) { MessageBox.Show(Window.GetWindow(this), "操作失败：" + ex.Message, "包迹", MessageBoxButton.OK, MessageBoxImage.Information); }
            };
            web.NavigationCompleted += (_, e) => { status.Visibility = e.IsSuccess ? Visibility.Collapsed : Visibility.Visible; if (!e.IsSuccess) status.Text = "界面加载失败，请关闭后重新打开软件。"; };
            process.EnableRaisingEvents = true;
            process.Exited += (_, _) => Dispatcher.BeginInvoke(() => { if (!disposed) { status.Text = "本地模块服务已停止。已保存的数据仍在原目录，请重新打开软件。"; status.Visibility = Visibility.Visible; } });
            web.Navigate(origin + "/index.html");
        }
        catch (Exception ex) { status.Text = "本地模块启动失败：" + ex.Message; }
    }
    bool OwnOrigin(string url) => Uri.TryCreate(url, UriKind.Absolute, out var value) && value.GetLeftPart(UriPartial.Authority) == origin;
    bool OwnUi(string url) => OwnOrigin(url) && new Uri(url).AbsolutePath is "/" or "/index.html";
    async Task SaveExport(string url)
    {
        if (!OwnOrigin(url) || !new Uri(url).AbsolutePath.StartsWith("/api/", StringComparison.Ordinal)) throw new InvalidDataException("导出地址不属于当前模块。");
        using var request = new HttpRequestMessage(HttpMethod.Get, url);
        request.Headers.Add("X-PackageTrace-Token", token);
        using var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead);
        response.EnsureSuccessStatusCode();
        string name = response.Content.Headers.ContentDisposition?.FileNameStar ?? response.Content.Headers.ContentDisposition?.FileName?.Trim('"') ?? "evidence.bin";
        name = Path.GetFileName(name);
        foreach (char c in Path.GetInvalidFileNameChars()) name = name.Replace(c, '_');
        var dialog = new SaveFileDialog { Title = "保存本地取证导出文件", FileName = name, Filter = "导出文件|*.*", OverwritePrompt = true };
        if (dialog.ShowDialog(Window.GetWindow(this)) != true) return;
        // Write a sibling temporary file, then replace only the file chosen by the user.
        string temp = dialog.FileName + "." + Guid.NewGuid().ToString("N") + ".partial";
        try
        {
            await using (var output = new FileStream(temp, FileMode.CreateNew, FileAccess.Write)) await response.Content.CopyToAsync(output);
            File.Move(temp, dialog.FileName, true);
        }
        finally { if (File.Exists(temp)) File.Delete(temp); }
    }
    public void Dispose()
    {
        disposed = true; browser.Dispose(); http.Dispose();
        if (process is null) return;
        try { process.StandardInput.Close(); } catch (InvalidOperationException) { }
        var child = process;
        _ = Task.Run(() => { try { if (!child.WaitForExit(18000)) child.Kill(true); } catch (InvalidOperationException) { } finally { child.Dispose(); } });
    }
}
