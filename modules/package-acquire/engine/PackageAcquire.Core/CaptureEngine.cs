using System.Collections.Concurrent;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using AngleSharp.Html.Parser;

namespace PackageAcquire;

public sealed class CaptureEngine : IDisposable
{
    public const long MaxFile = 512L * 1024 * 1024;
    readonly Catalog catalog;
    readonly object gate = new();
    readonly Dictionary<string, CaptureTask> tasks;
    readonly ConcurrentDictionary<string, Session> sessions = new();
    readonly Dictionary<string, Uri> browserEntries = [];
    readonly ConcurrentDictionary<string, Task> work = new();
    readonly SemaphoreSlim slots = new(2);
    readonly Func<string, CancellationToken, Task<InspectorResult>> inspect;
    bool disposed;
    sealed record Pending(Uri Url, string? File = null);
    sealed class Session : IDisposable
    {
        public readonly CancellationTokenSource Cancel = new();
        public readonly Dictionary<string, Pending> Choices = [];
        public readonly HttpClient Client;
        public bool Active;
        public bool AwaitingChoice;
        public int Requests;
        public Uri? BrowserEntry;
        public readonly HashSet<string> Visited = [];
        public Session(string platform)
        {
            Client = new(new HttpClientHandler { AllowAutoRedirect = false, CookieContainer = new CookieContainer(), AutomaticDecompression = DecompressionMethods.All });
            Client.Timeout = TimeSpan.FromMinutes(5);
            Client.DefaultRequestHeaders.UserAgent.ParseAdd(platform == "ios" ? "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 Version/17.5 Mobile/15E148 Safari/604.1" : "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/124.0.0.0 Mobile Safari/537.36");
        }
        public void Dispose() { Client.Dispose(); Cancel.Dispose(); }
    }
    public CaptureEngine(Catalog catalog, Func<string, CancellationToken, Task<InspectorResult>>? inspector = null)
    {
        this.catalog = catalog; tasks = catalog.List().ToDictionary(x => x.Id);
        inspect = inspector ?? ((path, ct) => Task.Run(() => PackageInspector.Inspect(path), ct));
    }
    public object Health() => new { moduleId = "package.acquire", version = "0.3.1-alpha.1", apiVersion = 1, engine = "static-http + automatic-browser", library = catalog.Library, dataRoot = catalog.Root, maxFileBytes = MaxFile, capabilities = new[] { "http-get", "redirects", "html-links", "json-links", "ota-plist", "binary-plist", "apk-axml", "ipa-metadata", "history", "cancel", "report", "browser-import", "automatic-browser-queue" }, limitations = new[] { "桌面端默认自动接手动态网页；多个入口、登录、验证或超时需要人工继续", "浏览器每次接收一个文件；UA 切换不等同于真实手机", "仅检查容器与元数据，不认证签名、安全性或可安装性", "当前为单用户技术验证版，未提供完整 OS 沙箱" } };
    public List<CaptureTask> List() { lock (gate) return tasks.Values.OrderByDescending(x => x.Updated).Take(100).Select(Clone).ToList(); }
    static CaptureTask Clone(CaptureTask task) => Wire.Decode<CaptureTask>(Wire.Encode(task));
    public CaptureTask Get(string id) { lock (gate) return tasks.TryGetValue(id, out var task) ? Clone(task) : throw new CaptureException("not_found", "任务不存在。"); }
    void Change(CaptureTask task, Action change)
    {
        lock (gate)
        {
            change();
            var states = task.Branches.Select(b => b.State).ToList();
            task.State = states.Any(s => s is "running" or "queued" or "browser_queued" or "browser_running") ? "running" : states.Contains("awaiting_user") ? "awaiting_user" : states.All(s => s == "completed") ? "completed" : states.Contains("completed") ? "partial" : states.All(s => s == "cancelled") ? "cancelled" : "failed";
            catalog.Save(task);
        }
    }
    void Evidence(CaptureTask task, Branch branch, string kind, Uri url, string detail) => Change(task, () => branch.Evidence.Add(new(kind, Urls.Display(url), detail, DateTimeOffset.UtcNow)));
    public CaptureTask Create(CreateRequest request)
    {
        var uri = Urls.Parse(request.Url);
        if (request.Platform is not ("all" or "android" or "ios") || request.Mode is not ("acquire" or "inspect")) throw new CaptureException("invalid_request", "平台或模式无效。");
        lock (gate)
        {
            if (disposed) throw new CaptureException("stopping", "引擎正在停止。");
            string command = string.IsNullOrWhiteSpace(request.CommandId) ? Guid.NewGuid().ToString("N") : request.CommandId;
            if (command.Length > 128) throw new CaptureException("invalid_request", "命令标识过长。");
            var existing = tasks.Values.FirstOrDefault(x => x.CommandId == command) ?? catalog.FindByCommand(command);
            if (existing is not null) { tasks[existing.Id] = existing; return Clone(existing); }
            if (sessions.Count + browserEntries.Count >= 32) throw new CaptureException("busy", "待完成的会话过多，请完成选择或取消任务。");
            string platform = request.Platform;
            if (platform == "all" && uri.AbsolutePath.EndsWith(".apk", StringComparison.OrdinalIgnoreCase)) platform = "android";
            if (platform == "all" && (uri.AbsolutePath.EndsWith(".ipa", StringComparison.OrdinalIgnoreCase) || request.Url.StartsWith("itms-services:", StringComparison.OrdinalIgnoreCase))) platform = "ios";
            var task = new CaptureTask { Input = Urls.Display(uri), Mode = request.Mode, BrowserFallback = request.BrowserFallback && request.Mode == "acquire", CommandId = command, Library = catalog.Library,
                Branches = (platform == "all" ? new[] { "android", "ios" } : [platform]).Select(p => new Branch { Platform = p }).ToList() };
            tasks.Add(task.Id, task); catalog.Save(task);
            foreach (var branch in task.Branches)
            { var session = new Session(branch.Platform); sessions[task.Id + branch.Platform] = session; Launch(task, branch, session, new(uri), request.Mode == "acquire"); }
            return Clone(task);
        }
    }
    public CaptureTask Choose(string id, string platform, string candidateId)
    {
        lock (gate)
        {
            if (!tasks.TryGetValue(id, out var task)) throw new CaptureException("not_found", "任务不存在。");
            var branch = task.Branches.FirstOrDefault(b => b.Platform == platform) ?? throw new CaptureException("not_found", "分支不存在。");
            if (!sessions.TryGetValue(id + platform, out var session) || session.Active || branch.State != "awaiting_user" || !session.Choices.TryGetValue(candidateId, out var pending)) throw new CaptureException("session_expired", "候选会话不可用，请重新获取入口。");
            Launch(task, branch, session, pending, true); return Clone(task);
        }
    }
    public CaptureTask ImportBrowser(BrowserImportRequest request)
    {
        if (!Guid.TryParseExact(request.FileId, "N", out _)) throw new CaptureException("invalid_file", "浏览器文件标识无效。");
        var page = Urls.Parse(request.PageUrl);
        string inbox = Path.Combine(catalog.Root, "browser-inbox"), file = Path.Combine(inbox, request.FileId + ".part");
        lock (gate)
        {
            if (disposed) throw new CaptureException("stopping", "引擎正在停止。");
            CaptureTask? parent = null; Branch? target = null;
            if (request.TaskId is not null)
            {
                if (!tasks.TryGetValue(request.TaskId, out parent) || (target = parent.Branches.FirstOrDefault(b => b.Platform == request.Platform)) is null)
                    throw new CaptureException("not_found", "原任务分支不存在。");
                if (target.BrowserFileId == request.FileId) return Clone(parent);
                if (target.State != "browser_running" || target.BrowserAttemptId != request.AttemptId || request.AttemptId is null)
                    throw new CaptureException("session_expired", "自动获取任务已取消或结束。");
            }
            string command = "browser:" + request.FileId;
            var old = tasks.Values.FirstOrDefault(t => t.CommandId == command) ?? catalog.FindByCommand(command);
            if (old is not null) { tasks[old.Id] = old; return Clone(old); }
            if (!File.Exists(file) || (File.GetAttributes(file) & FileAttributes.ReparsePoint) != 0 || (File.GetAttributes(inbox) & FileAttributes.ReparsePoint) != 0)
                throw new CaptureException("invalid_file", "浏览器临时文件不存在或路径不安全。");
            if (new FileInfo(file).Length > MaxFile) throw new CaptureException("too_large", "浏览器文件超过 512 MB 限额。");
            if (sessions.Count >= 32) throw new CaptureException("busy", "请先完成其他获取会话。");
            var branch = target ?? new Branch { Platform = "browser" };
            var task = parent ?? new CaptureTask { CommandId = command, Input = Urls.Display(page), Mode = "browser", Library = catalog.Library, Branches = [branch] };
            branch.BrowserFileId = request.FileId; branch.Bytes = new FileInfo(file).Length; branch.Total = branch.Bytes;
            branch.Evidence.Add(new("browser_page", Urls.Display(page), "在内置浏览器原会话中触发下载；以下仅为已观察的相关响应，不保证完整因果链。", DateTimeOffset.UtcNow));
            foreach (var hop in (request.Trail ?? []).TakeLast(80))
            {
                if (hop is null) continue;
                try
                {
                    var uri = Urls.Parse(hop.Url);
                    string method = hop.Method is "GET" or "POST" or "HEAD" or "PUT" ? hop.Method : "HTTP";
                    if (hop.Status is >= 100 and <= 599) branch.Evidence.Add(new("browser_response", Urls.Display(uri), $"{method} · HTTP {hop.Status}", DateTimeOffset.UtcNow));
                }
                catch (Exception ex) when (ex is CaptureException or UriFormatException) { }
            }
            string download = "浏览器临时下载地址";
            try { download = Urls.Display(Urls.Parse(request.DownloadUrl)); } catch (Exception ex) when (ex is CaptureException or UriFormatException) { }
            branch.Evidence.Add(new("browser_download", download, "接收浏览器已下载字节；不重放 POST，不导出 Cookie。", DateTimeOffset.UtcNow));
            if (parent is null) tasks.Add(task.Id, task);
            browserEntries.Remove(task.Id + branch.Platform); catalog.Save(task);
            var session = new Session("android"); var pending = new Pending(page, file);
            session.Choices["browser-file"] = pending;
            sessions[task.Id + branch.Platform] = session; Launch(task, branch, session, pending, true);
            return Clone(task);
        }
    }
    public BrowserJob? NextBrowserJob()
    {
        lock (gate)
        {
            if (disposed || tasks.Values.Any(t => t.Branches.Any(b => b.State == "browser_running"))) return null;
            foreach (var task in tasks.Values.OrderBy(t => t.Created))
            foreach (var branch in task.Branches.Where(b => b.State == "browser_queued"))
            {
                string key = task.Id + branch.Platform;
                // Static worker cleanup must finish before this branch can reuse its session key.
                if (sessions.ContainsKey(key) || !browserEntries.TryGetValue(key, out var url)) continue;
                string attempt = Guid.NewGuid().ToString("N");
                Change(task, () => { branch.State = "browser_running"; branch.BrowserAttemptId = attempt; branch.Message = "正在自动打开网页并识别下载入口…"; });
                return new(task.Id, branch.Platform, url.AbsoluteUri, attempt);
            }
            return null;
        }
    }
    public CaptureTask FinishBrowser(string taskId, string platform, string attemptId, string reason)
    {
        lock (gate)
        {
            if (!tasks.TryGetValue(taskId, out var task)) throw new CaptureException("not_found", "任务不存在。");
            var branch = task.Branches.FirstOrDefault(b => b.Platform == platform) ?? throw new CaptureException("not_found", "分支不存在。");
            if (branch.State == "browser_running" && branch.BrowserAttemptId == attemptId)
            {
                browserEntries.Remove(taskId + platform);
                string message = reason switch
                {
                    "ambiguous" => "检测到多个下载入口，请在浏览器中选择。",
                    "interaction" => "页面需要登录或验证，请在浏览器中接手。",
                    "stopped" => "自动操作已停止，可以在浏览器中继续。",
                    "download_failed" => "浏览器下载中断，可在浏览器中重试。",
                    "no_entry" => "等待 50 秒仍未识别到可见的下载按钮；请检查页面是否载入，或手动选择入口。",
                    "no_download" => "已点击下载入口，但未收到文件或安装清单；页面可能还有下一步操作。",
                    "manifest_timeout" => "已发现安装清单，但读取超时；请检查清单地址是否仍有效。",
                    "manifest_error" => "安装清单无法读取，或没有唯一可用的 software-package 下载地址。",
                    "download_timeout" => "浏览器下载超过 5 分钟，已停止本次接收，请重新获取。",
                    "page_error" => "网页加载或自动操作发生错误，请在浏览器中检查页面。",
                    "viewport_error" => "手机视口设置失败，请重新打开浏览会话。",
                    "timeout" => "自动浏览等待超时，请在浏览器中检查入口。",
                    _ => "自动浏览未取得安装包，请在浏览器中检查页面或重试。"
                };
                Change(task, () =>
                {
                    branch.State = "needs_browser"; branch.Message = message;
                    branch.Evidence.Add(new("browser_result", task.Input, message, DateTimeOffset.UtcNow));
                });
            }
            return Clone(task);
        }
    }
    public void Cancel(string id)
    {
        lock (gate)
        {
            if (!tasks.TryGetValue(id, out var task)) return;
            foreach (var branch in task.Branches)
            {
                if (branch.State is "browser_running" or "browser_queued")
                { browserEntries.Remove(id + branch.Platform); branch.State = "cancelled"; branch.Message = "已取消自动浏览获取。"; }
                if (!sessions.TryGetValue(id + branch.Platform, out var s)) continue;
                s.Cancel.Cancel();
                if (!s.Active) { branch.State = "cancelled"; branch.Message = "已取消"; Cleanup(id + branch.Platform, s); }
            }
            Change(task, () => { });
        }
    }
    void Launch(CaptureTask task, Branch branch, Session session, Pending pending, bool acquire)
    {
        session.Active = true;
        session.AwaitingChoice = false;
        Change(task, () => { branch.State = "queued"; branch.Message = "等待获取"; branch.Candidates.Clear(); });
        var key = task.Id + branch.Platform;
        work[key] = Task.Run(async () =>
        {
            bool entered = false;
            try
            {
                await slots.WaitAsync(session.Cancel.Token); entered = true;
                Change(task, () => { branch.State = "running"; branch.Message = "连接入口"; });
                if (pending.File is not null) await Accept(task, branch, pending.File, pending.Url, session, true);
                else await Resolve(task, branch, pending.Url, session, acquire, 0, null);
            }
            catch (OperationCanceledException) { Change(task, () => { branch.State = session.Cancel.IsCancellationRequested ? "cancelled" : "failed"; branch.Message = session.Cancel.IsCancellationRequested ? "已取消；已完成的其他分支保留" : "连接或读取超时，请重试"; }); }
            catch (CaptureException e)
            {
                Change(task, () =>
                {
                    if (e.Code == "needs_browser" && task.BrowserFallback && pending.File is null && !session.Cancel.IsCancellationRequested)
                    { browserEntries[key] = session.BrowserEntry ?? pending.Url; branch.State = "browser_queued"; branch.Message = "静态解析未找到入口，已排队自动浏览获取。"; }
                    else { branch.State = e.Code; branch.Message = e.Message; }
                });
            }
            catch (Exception e) when (e is IOException or HttpRequestException or InvalidDataException or JsonException or System.Xml.XmlException or ArgumentException or OverflowException)
            { Change(task, () => { branch.State = "failed"; branch.Message = e is HttpRequestException ? "连接失败，请检查网络、地址和站点证书；本工具不会跳过证书校验。" : "响应或文件无法处理，请查看来源记录；可能是非安装包或不受支持的页面。"; }); }
            catch (Exception) { Change(task, () => { branch.State = "failed"; branch.Message = "引擎遇到意外错误；任务已记录，请重新获取。"; }); }
            finally
            {
                if (entered) slots.Release();
                lock (gate)
                {
                    session.Active = false;
                    if (session.AwaitingChoice && !session.Cancel.IsCancellationRequested)
                        Change(task, () => branch.State = "awaiting_user");
                    else Cleanup(key, session);
                }
            }
        });
    }
    void Cleanup(string key, Session session)
    {
        foreach (var p in session.Choices.Values) if (p.File is not null) TryDelete(p.File);
        session.Choices.Clear(); sessions.TryRemove(key, out _); session.Dispose();
    }
    static void TryDelete(string path) { try { File.Delete(path); } catch (IOException) { } }
    async Task Resolve(CaptureTask task, Branch branch, Uri url, Session session, bool acquire, int depth, Uri? referer)
    {
        var ct = session.Cancel.Token; ct.ThrowIfCancellationRequested();
        url = Urls.Parse(url.AbsoluteUri);
        if (depth > 12 || ++session.Requests > 32 || !session.Visited.Add(url.AbsoluteUri)) throw new CaptureException("limit", "检测到循环或超过来源链请求上限。");
        Evidence(task, branch, "request", url, "GET · " + branch.Platform + " 网页 UA（不是真实设备）");
        using var request = new HttpRequestMessage(HttpMethod.Get, url);
        if (referer is not null && !(referer.Scheme == "https" && url.Scheme == "http")) request.Headers.Referrer = new Uri(referer.GetLeftPart(UriPartial.Authority));
        using var response = await session.Client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, ct);
        int status = (int)response.StatusCode;
        if (status is 301 or 302 or 303 or 307 or 308)
        {
            var location = response.Headers.Location ?? throw new CaptureException("redirect_invalid", "重定向未提供目标。");
            var next = location.IsAbsoluteUri ? location : new Uri(url, location);
            Evidence(task, branch, "redirect", url, $"HTTP {status} → {Urls.Display(next)}");
            await Resolve(task, branch, next, session, acquire, depth + 1, url); return;
        }
        Evidence(task, branch, "response", url, $"HTTP {status} · {response.Content.Headers.ContentType?.MediaType ?? "未知类型"}");
        if (!response.IsSuccessStatusCode) throw new CaptureException("http_error", $"服务器返回 HTTP {status}。链接可能已过期，或需要登录/人工操作。");
        long? total = response.Content.Headers.ContentLength;
        if (total > MaxFile) throw new CaptureException("too_large", "文件超过首版 512 MB 限额。");
        var staging = Path.Combine(catalog.Library, "staging"); Directory.CreateDirectory(staging);
        string temp = Path.Combine(staging, Guid.NewGuid().ToString("N") + ".part"); bool retained = false;
        try
        {
            using (var source = await response.Content.ReadAsStreamAsync(ct))
            await using (var dest = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None, 81920, true))
            {
                byte[] buffer = new byte[81920], prefix = new byte[4]; int prefixLength = 0;
                long length = 0; DateTime nextProgress = DateTime.MinValue; bool? zip = null;
                while (true)
                {
                    int n = await source.ReadAsync(buffer, ct); if (n == 0) break;
                    if (prefixLength < 4)
                    {
                        int take = Math.Min(4 - prefixLength, n); buffer.AsSpan(0, take).CopyTo(prefix.AsSpan(prefixLength)); prefixLength += take;
                        if (prefixLength == 4) zip = prefix[0] == 0x50 && prefix[1] == 0x4b;
                    }
                    length += n;
                    if (length > MaxFile || (zip == false && length > 8 * 1024 * 1024)) throw new CaptureException("too_large", "响应超过文件或页面读取上限。");
                    await dest.WriteAsync(buffer.AsMemory(0, n), ct);
                    if (DateTime.UtcNow >= nextProgress)
                    { Change(task, () => { branch.Bytes = length; branch.Total = total; branch.Message = "正在接收响应"; }); nextProgress = DateTime.UtcNow.AddMilliseconds(350); }
                }
                if (total.HasValue && total.Value != length) throw new CaptureException("truncated", "实际字节数与响应长度不一致。");
                await dest.FlushAsync(ct); dest.Flush(true);
                Change(task, () => { branch.Bytes = length; branch.Total = total; });
            }
            using (var magicStream = File.OpenRead(temp))
            {
                byte[] magic = new byte[4]; int n = await magicStream.ReadAsync(magic, ct);
                if (n == 4 && magic[0] == 0x50 && magic[1] == 0x4b)
                { magicStream.Close(); retained = await Accept(task, branch, temp, url, session, acquire); return; }
            }
            if (new FileInfo(temp).Length > 8 * 1024 * 1024) throw new CaptureException("too_large", "页面响应过大。");
            byte[] data = await File.ReadAllBytesAsync(temp, ct); string text = Encoding.UTF8.GetString(data);
            var found = new List<(Uri Url, string Label)>();
            void Add(string raw, string label)
            {
                if (found.Count >= 25 || raw.Length > 16384) return;
                try { Uri next = raw.StartsWith("itms-services:", StringComparison.OrdinalIgnoreCase) ? Urls.Parse(raw) : Urls.Parse(new Uri(url, WebUtility.HtmlDecode(raw)).AbsoluteUri); if (!found.Any(x => x.Url == next)) found.Add((next, label)); } catch (Exception e) when (e is ArgumentException or CaptureException) { }
            }
            if (data.AsSpan().StartsWith("bplist00"u8) || text.Contains("<plist", StringComparison.OrdinalIgnoreCase))
            {
                var plist = Plists.Read(data);
                void Walk(object? node)
                {
                    if (node is Dictionary<string, object?> d)
                    {
                        if (Plists.Text(d, "kind") == "software-package" && Plists.Text(d, "url") is { } package) Add(package, "OTA software-package 资产");
                        if (Plists.Text(d, "bundle-identifier") is { } claimed) Evidence(task, branch, "manifest_metadata", url, "清单声明标识（不代替包内读取）：" + claimed[..Math.Min(claimed.Length, 256)]);
                        if (Plists.Text(d, "PayloadType") is { } profile) throw new CaptureException(profile == "com.apple.webClip.managed" ? "web_clip" : "profile", profile == "com.apple.webClip.managed" ? "这是网页快捷方式，本次未发现 IPA。" : "这是设备描述文件，首版不处理注册/安装流程。");
                        foreach (var child in d.Values) Walk(child);
                    }
                    else if (node is List<object?> list) foreach (var child in list) Walk(child);
                }
                Walk(plist); Evidence(task, branch, "plist", url, "从清单的 software-package 项读取候选");
            }
            else if (text.TrimStart().StartsWith('{') || text.TrimStart().StartsWith('['))
            {
                using var json = JsonDocument.Parse(data, new JsonDocumentOptions { MaxDepth = 64 });
                void Walk(JsonElement node)
                {
                    if (node.ValueKind == JsonValueKind.Object) foreach (var p in node.EnumerateObject()) Walk(p.Value);
                    else if (node.ValueKind == JsonValueKind.Array) foreach (var item in node.EnumerateArray()) Walk(item);
                    else if (node.ValueKind == JsonValueKind.String && node.GetString() is { } value && Regex.IsMatch(value, @"^(https?://|itms-services:)|\.(apk|ipa|plist)(\?|$)", RegexOptions.IgnoreCase)) Add(value, "JSON 字符串候选");
                }
                Walk(json.RootElement);
            }
            else
            {
                var doc = await new HtmlParser().ParseDocumentAsync(text, ct);
                foreach (var a in doc.QuerySelectorAll("a[href], [data-url], [data-download]"))
                {
                    string raw = a.GetAttribute("href") ?? a.GetAttribute("data-url") ?? a.GetAttribute("data-download") ?? "";
                    if (Regex.IsMatch(raw, @"\.(apk|ipa|plist)(\?|$)|^itms-services:", RegexOptions.IgnoreCase) || Regex.IsMatch(a.TextContent, "下载|安装|download|install", RegexOptions.IgnoreCase)) Add(raw, "静态页面入口（未执行 JavaScript）");
                }
                foreach (var meta in doc.QuerySelectorAll("meta[http-equiv]"))
                {
                    if (meta.GetAttribute("http-equiv")?.Equals("refresh", StringComparison.OrdinalIgnoreCase) != true) continue;
                    var match = Regex.Match(meta.GetAttribute("content") ?? "", @"url\s*=\s*['"" ]?(.+?)[ '""]*$", RegexOptions.IgnoreCase);
                    if (match.Success) Add(match.Groups[1].Value, "HTML refresh 候选");
                }
            }
            found = found.Where(x => !(branch.Platform == "ios" && x.Url.AbsolutePath.EndsWith(".apk", StringComparison.OrdinalIgnoreCase)) && !(branch.Platform == "android" && x.Url.AbsolutePath.EndsWith(".ipa", StringComparison.OrdinalIgnoreCase))).ToList();
            if (found.Count == 0) { session.BrowserEntry = url; throw new CaptureException("needs_browser", "静态解析未找到下载入口，可使用浏览器继续获取。"); }
            foreach (var item in found) Evidence(task, branch, "candidate", item.Url, item.Label);
            if (found.Count == 1 && acquire) { await Resolve(task, branch, found[0].Url, session, true, depth + 1, url); return; }
            Change(task, () =>
            {
                session.AwaitingChoice = true; branch.Message = "请选择要获取的候选；地址来自页面/清单，尚未确认为安装包。";
                foreach (var item in found) { string id = Guid.NewGuid().ToString("N"); session.Choices[id] = new(item.Url); branch.Candidates.Add(new(id, Urls.Display(item.Url), item.Label)); }
            });
        }
        finally { if (!retained) TryDelete(temp); }
    }
    async Task<bool> Accept(CaptureTask task, Branch branch, string temp, Uri url, Session session, bool acquire)
    {
        var ct = session.Cancel.Token; Change(task, () => branch.Message = "检查容器并读取包内元数据");
        var result = await inspect(temp, ct);
        if (!result.Valid || result.Metadata is null) throw new CaptureException("invalid_package", result.Reason);
        if (branch.Platform != "browser" && (branch.Platform == "ios") != (result.Metadata.Format == "ipa")) throw new CaptureException("platform_mismatch", "响应的实际包格式与目标平台不一致，未存入文件库。");
        if (!acquire)
        {
            string id = Guid.NewGuid().ToString("N"); session.Choices[id] = new(url, temp);
            Change(task, () => { session.AwaitingChoice = true; branch.Message = "已接收并检查临时文件，尚未提交文件库；可以保存或取消。"; branch.Candidates.Add(new(id, Urls.Display(url), "保存已接收的 " + result.Metadata.Format.ToUpperInvariant())); }); return true;
        }
        string sha; await using (var input = File.OpenRead(temp)) sha = Convert.ToHexString(await SHA256.HashDataAsync(input, ct)).ToLowerInvariant();
        string directory = Path.Combine(catalog.Library, "objects", "sha256", sha[..2], sha);
        string final = Path.Combine(directory, "package." + result.Metadata.Format);
        ct.ThrowIfCancellationRequested(); Directory.CreateDirectory(directory);
        // Serialize the file+DB commit across concurrent branches. An orphan after a crash is safe,
        // and the next identical download revalidates it instead of treating existence as validity.
        lock (gate)
        {
            ct.ThrowIfCancellationRequested();
            if (File.Exists(final))
            { using var existing = File.OpenRead(final); if (Convert.ToHexString(SHA256.HashData(existing)).ToLowerInvariant() != sha) throw new CaptureException("integrity_error", "文件库中的同哈希对象内容已改变，请保留现场并检查存储。"); }
            else File.Move(temp, final);
            branch.Artifact = new(sha, new FileInfo(final).Length, final, result.Metadata);
            if (branch.Platform == "browser") branch.Platform = result.Metadata.Format == "ipa" ? "ios" : "android";
            branch.State = "completed"; branch.Message = "文件已保存，容器与包内信息可读（未进行安全/签名认证）";
            branch.Candidates.Clear(); branch.Evidence.Add(new("artifact", Urls.Display(url), "SHA-256 " + sha, DateTimeOffset.UtcNow));
            Change(task, () => { });
        }
        return false;
    }
    public string Export(string id)
    {
        var task = Get(id); var directory = Path.Combine(catalog.Root, "reports"); Directory.CreateDirectory(directory);
        var path = Path.Combine(directory, task.Id + ".json");
        var report = new { reportVersion = 1, moduleId = "package.acquire", generated = DateTimeOffset.UtcNow, task.Id, task.Input, task.State, task.Created,
            branches = task.Branches.Select(b => new { b.Platform, b.State, b.Message, b.Evidence, artifact = b.Artifact is null ? null : new { b.Artifact.Sha256, b.Artifact.Bytes, b.Artifact.Metadata } }), note = "查询参数已隐藏；不含 Cookie、Authorization 或本机文件路径。结构检查不是安全认证。" };
        File.WriteAllText(path + ".tmp", Wire.Encode(report), new UTF8Encoding(false)); File.Move(path + ".tmp", path, true); return path;
    }
    public string ArtifactPath(string taskId, string platform)
    {
        var artifact = Get(taskId).Branches.FirstOrDefault(b => b.Platform == platform)?.Artifact ?? throw new CaptureException("not_found", "文件不存在。");
        if (!File.Exists(artifact.Path)) throw new CaptureException("missing_file", "文件库对象已丢失。"); return artifact.Path;
    }
    public async Task StopAsync()
    {
        lock (gate) { disposed = true; foreach (var s in sessions.Values) s.Cancel.Cancel(); }
        await Task.WhenAll(work.Values.ToArray());
        lock (gate) foreach (var item in sessions.ToArray()) Cleanup(item.Key, item.Value);
    }
    public void Dispose() { StopAsync().GetAwaiter().GetResult(); slots.Dispose(); }
}
