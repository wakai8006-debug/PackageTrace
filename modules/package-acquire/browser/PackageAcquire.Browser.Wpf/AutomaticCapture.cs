using System.IO;
using System.Text.Json;
using System.Xml;
using System.Xml.Linq;
using System.Windows;
using Microsoft.Web.WebView2.Core;

namespace PackageAcquire.Browser;

public sealed record AutomaticJob(string TaskId, string Platform, string Url, string AttemptId);
public sealed record AutomaticResult(string Reason);

public partial class BrowserWorkspace
{
    AutomaticJob? automaticJob;
    TaskCompletionSource<AutomaticResult>? automaticResult;
    string? expectedManifest;
    readonly HashSet<string> parsedManifests = [];
    bool readingManifest;
    int automaticNavigations;
    static readonly string AutoScript = LoadAutoScript();
    public bool AutomaticRunning => automaticJob is not null;
    public bool DownloadRunning => download is not null;
    static string LoadAutoScript()
    {
        using var stream = typeof(BrowserWorkspace).Assembly.GetManifestResourceStream("PackageAcquire.Browser.AutoPage.js")!;
        using var reader = new StreamReader(stream); return reader.ReadToEnd();
    }
    public async Task<AutomaticResult> RunAutomaticAsync(AutomaticJob job, CancellationToken cancellationToken)
    {
        if (AutomaticRunning || download is not null) return new("busy");
        automaticJob = job; automaticResult = new(TaskCreationOptions.RunContinuationsAsynchronously);
        expectedManifest = null; parsedManifests.Clear(); readingManifest = false; automaticNavigations = 0;
        Candidates.Clear(); trail.Clear(); CandidateCount.Text = "0";
        StopAutomaticButton.Visibility = Visibility.Visible;
        SetAutomaticControls(false);
        var result = automaticResult;
        using var registration = cancellationToken.Register(() => Dispatcher.BeginInvoke(() => CompleteAutomatic("stopped")));
        try
        {
            await OpenAsync(job.Url, job.Platform);
            SetAutomaticControls(false);
            PageStatus.Text = "自动获取中 · " + (job.Platform == "ios" ? "iPhone" : "Android") + " · 正在等待页面入口";
            var used = new List<string>();
            var started = DateTime.UtcNow; DateTime lastClick = DateTime.MinValue;
            while (!result.Task.IsCompleted)
            {
                await Task.WhenAny(result.Task, Task.Delay(800, cancellationToken));
                if (result.Task.IsCompleted) break;
                cancellationToken.ThrowIfCancellationRequested();
                var elapsed = DateTime.UtcNow - started;
                if (elapsed > TimeSpan.FromMinutes(5) || (download is null && elapsed > TimeSpan.FromSeconds(50)))
                {
                    CompleteAutomatic(download is not null ? "download_timeout" : expectedManifest is not null || readingManifest ? "manifest_timeout" : used.Count == 0 ? "no_entry" : "no_download");
                    break;
                }
                if (download is not null || readingManifest || expectedManifest is not null || active?.CoreWebView2 is null || elapsed.TotalSeconds < 2 || (DateTime.UtcNow-lastClick).TotalSeconds < 3) continue;
                if (used.Count >= 4) continue;
                string script = AutoScript + "(" + JsonSerializer.Serialize(job.Platform) + "," + JsonSerializer.Serialize(used) + ")";
                string raw;
                try { raw = await active.CoreWebView2.ExecuteScriptAsync(script).WaitAsync(TimeSpan.FromSeconds(5), cancellationToken); }
                catch (Exception ex) when (ex is TimeoutException or InvalidOperationException or System.Runtime.InteropServices.COMException) { CompleteAutomatic("page_error"); break; }
                if (raw is "null" or "undefined") continue;
                using var doc = JsonDocument.Parse(raw);
                if (!doc.RootElement.TryGetProperty("state", out var state)) continue;
                string? value = state.GetString();
                if (value is "interaction" or "ambiguous") { CompleteAutomatic(value); break; }
                if (value == "clicked") { used.Add(doc.RootElement.GetProperty("key").GetString()!); lastClick = DateTime.UtcNow; PageStatus.Text = "已自动点击下载入口，正在等待文件或安装清单…"; }
            }
            return await result.Task;
        }
        catch (OperationCanceledException) { return new("stopped"); }
        catch (Exception) { return new("page_error"); }
        finally
        {
            // Cancel only this run's pending transfer. Late callbacks retain the old attempt ID.
            if (download is not null) download.Cancel();
            automaticJob = null; automaticResult = null; expectedManifest = null;
            StopAutomaticButton.Visibility = Visibility.Collapsed; SetAutomaticControls(true);
        }
    }
    void SetAutomaticControls(bool enabled)
    {
        Platform.IsEnabled = enabled; GoButton.IsEnabled = enabled; Address.IsEnabled = enabled;
        ResetButton.IsEnabled = enabled && download is null; CandidateList.IsEnabled = enabled;
        StaticPageButton.IsEnabled = enabled; OpenCandidateButton.IsEnabled = enabled && CandidateList.SelectedItem is BrowserCandidate { Method: "GET" };
        SendCandidateButton.IsEnabled = OpenCandidateButton.IsEnabled;
        BackButton.IsEnabled = enabled && active?.CoreWebView2?.CanGoBack == true;
        ForwardButton.IsEnabled = enabled && active?.CoreWebView2?.CanGoForward == true;
    }
    public void StopAutomatic(string? taskId = null)
    { if (taskId is null || automaticJob?.TaskId == taskId) CompleteAutomatic("stopped"); }
    void StopAutomaticClick(object sender, RoutedEventArgs e) => StopAutomatic();
    void CompleteAutomatic(string reason) => automaticResult?.TrySetResult(new(reason));
    void FollowManifest(string uri)
    {
        if (automaticJob is null || !HttpUrl(uri, out _) || parsedManifests.Count >= 6 || parsedManifests.Contains(uri) || expectedManifest == uri) return;
        expectedManifest = uri; PageStatus.Text = "已发现安装清单，自动读取包地址…";
        Dispatcher.BeginInvoke(() => { if (automaticJob is not null) Navigate(uri); });
    }
    static List<string> ManifestPackages(byte[] bytes, string baseUrl)
    {
        if (bytes.Length > 2 * 1024 * 1024) return [];
        try
        {
            using var input = new MemoryStream(bytes);
            using var reader = XmlReader.Create(input, new XmlReaderSettings { DtdProcessing = DtdProcessing.Ignore, XmlResolver = null, MaxCharactersInDocument = 2 * 1024 * 1024 });
            var doc = XDocument.Load(reader); var urls = new List<string>();
            foreach (var dict in doc.Descendants("dict"))
            {
                var elements = dict.Elements().ToArray(); string? kind = null, url = null;
                for (int i = 0; i + 1 < elements.Length; i++)
                    if (elements[i].Name.LocalName == "key") { if (elements[i].Value == "kind") kind = elements[i+1].Value; if (elements[i].Value == "url") url = elements[i+1].Value; }
                if (kind == "software-package" && url is not null && Uri.TryCreate(new Uri(baseUrl), url, out var parsed) && HttpUrl(parsed.AbsoluteUri, out _)) urls.Add(parsed.AbsoluteUri);
            }
            return urls.Distinct().Take(3).ToList();
        }
        catch (Exception e) when (e is XmlException or UriFormatException or ArgumentException) { return []; }
    }
    void HandleManifest(byte[] bytes, string uri, AutomaticJob job)
    {
        if (automaticJob != job) return;
        var urls = ManifestPackages(bytes, uri); parsedManifests.Add(uri); expectedManifest = null;
        if (urls.Count == 1) { AddCandidate(urls[0], "清单中的安装包", "自动跟进下载", "GET"); Navigate(urls[0]); }
        else CompleteAutomatic(urls.Count > 1 ? "ambiguous" : "manifest_error");
    }
    async Task InspectManifestResponse(CoreWebView2WebResourceResponseReceivedEventArgs e)
    {
        var job = automaticJob;
        if (job is null || readingManifest || expectedManifest is null || e.Response.StatusCode != 200 || parsedManifests.Contains(e.Request.Uri)) return;
        string type = Header(e.Response.Headers, "Content-Type");
        if (!e.Request.Uri.Equals(expectedManifest, StringComparison.Ordinal) && !type.Contains("plist", StringComparison.OrdinalIgnoreCase) && !type.Contains("xml", StringComparison.OrdinalIgnoreCase)) return;
        if (Header(e.Response.Headers, "Content-Disposition").Contains("attachment", StringComparison.OrdinalIgnoreCase) || type.Contains("octet-stream", StringComparison.OrdinalIgnoreCase)) return;
        readingManifest = true;
        try
        {
            using var stream = await e.Response.GetContentAsync().WaitAsync(TimeSpan.FromSeconds(5));
            if (stream is null) return;
            using var output = new MemoryStream(); byte[] block = new byte[8192]; int count;
            while ((count = await stream.ReadAsync(block).AsTask().WaitAsync(TimeSpan.FromSeconds(5))) > 0) { if (output.Length + count > 2 * 1024 * 1024) { CompleteAutomatic("manifest_error"); return; } output.Write(block,0,count); }
            HandleManifest(output.ToArray(), e.Request.Uri, job);
        }
        catch (Exception ex) when (ex is IOException or TimeoutException or InvalidOperationException or System.Runtime.InteropServices.COMException) { if (automaticJob == job) CompleteAutomatic("manifest_error"); }
        finally { readingManifest = false; }
    }
}
