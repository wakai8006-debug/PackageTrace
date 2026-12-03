using System.IO.Compression;
using System.Net;
using System.Net.Sockets;
using System.Text;
using PackageAcquire;

Console.OutputEncoding = Encoding.UTF8;
var root = Path.Combine(Path.GetTempPath(), "package-trace-tests-" + Guid.NewGuid().ToString("N")); Directory.CreateDirectory(root);
using var site = new FixtureSite(); using var catalog = new Catalog(root); using var engine = new CaptureEngine(catalog);
if (args.Contains("--serve")) { Console.WriteLine("FIXTURE_URL=" + site.Url); await Task.Delay(Timeout.Infinite); return; }
var checks = new List<string>();
void Check(bool condition, string name) { if (!condition) throw new Exception("FAIL: " + name); checks.Add(name); Console.WriteLine("PASS " + name); }
async Task<CaptureTask> Finish(CaptureTask task, string? expected = null)
{
    var stop = DateTime.UtcNow.AddSeconds(15);
    while (DateTime.UtcNow < stop) { task = engine.Get(task.Id); if (task.State is not ("running" or "queued")) { if (expected is not null) Check(task.State == expected, expected + " " + task.Input); return task; } await Task.Delay(40); }
    throw new Exception("Task did not finish: " + task.Id);
}
CaptureTask Start(string path, string platform = "all", string mode = "acquire", string? command = null) => engine.Create(new(site.Url + path, platform, mode, command));
try
{
    var dual = await Finish(Start("/ua"), "completed");
    Check(dual.Branches.All(b => b.Artifact is not null) && dual.Branches[0].Artifact!.Metadata.Identifier == "com.example.fixture" && dual.Branches[1].Artifact!.Metadata.Identifier == "org.example.fixture", "dual UA and package identifiers");
    Check(dual.Branches[1].Evidence.Any(e => e.Kind == "redirect") && dual.Branches[1].Evidence.Any(e => e.Kind == "plist"), "OTA and redirect evidence");
    Check(!Wire.Encode(dual).Contains("topsecret"), "query secrets redacted before persistence");
    string report = engine.Export(dual.Id); string reportText = File.ReadAllText(report);
    Check(!reportText.Contains("topsecret") && !reportText.Contains(root.Replace("\\", "\\\\")), "report redacts secrets and file paths");
    var apk = await Finish(Start("/artifact.apk?token=topsecret"), "completed");
    Check(apk.Branches.Single().Artifact!.Path == dual.Branches[0].Artifact!.Path, "same-library SHA256 deduplication");
    Check(File.Exists(apk.Branches[0].Artifact!.Path), "real file committed");
    var binary = await Finish(Start("/binary.ipa"), "completed");
    Check(binary.Branches[0].Artifact!.Metadata.Version == "1.2.3", "binary Info.plist decoding");
    var cookie = await Finish(Start("/cookie", "android"), "completed");
    Check(cookie.Branches[0].Artifact is not null, "Cookie retained through redirects");
    await Finish(Start("/json", "android"), "completed");
    var ambiguous = await Finish(Start("/ambiguous", "android"), "awaiting_user");
    Check(ambiguous.Branches[0].Candidates.Count == 2, "ambiguous candidates require a choice");
    await Finish(engine.Choose(ambiguous.Id, "android", ambiguous.Branches[0].Candidates[0].Id), "completed");
    var inspected = await Finish(Start("/inspect.apk", "android", "inspect"), "awaiting_user");
    Check(inspected.Branches[0].Artifact is null, "inspect stages a received package without committing it");
    int before = site.InspectHits;
    await Finish(engine.Choose(inspected.Id, "android", inspected.Branches[0].Candidates[0].Id), "completed");
    Check(site.InspectHits == before, "saving staged file does not repeat HTTP request");
    var fake = await Finish(Start("/fake.apk", "android")); Check(fake.Branches[0].Artifact is null && fake.Branches[0].State == "needs_browser", "HTML with apk suffix is not a package");
    var zip = await Finish(Start("/ordinary.zip", "android")); Check(zip.Branches[0].State == "invalid_package", "ordinary ZIP rejected");
    var webclip = await Finish(Start("/webclip", "ios")); Check(webclip.Branches[0].State == "web_clip", "Web Clip is not IPA");
    var loop = await Finish(Start("/loop", "android")); Check(loop.Branches[0].State == "limit", "redirect loop terminates");
    var over = await Finish(Start("/large", "android")); Check(over.Branches[0].State == "too_large", "oversize header rejected before file transfer");
    var unsupported = await Finish(Start("/js", "ios")); Check(unsupported.Branches[0].State == "needs_browser", "dynamic-only page reports capability limit");
    var partial = await Finish(Start("/partial"), "partial"); Check(partial.Branches[0].State == "completed" && partial.Branches[1].State == "needs_browser", "failed iOS does not erase Android result");
    var slow = Start("/slow", "android"); await Task.Delay(180); engine.Cancel(slow.Id); await Finish(slow, "cancelled");
    Check(!Directory.EnumerateFiles(Path.Combine(catalog.Library, "staging")).Any(), "cancelled and completed transfer staging is cleaned");
    var once = Start("/artifact.apk", command:"idempotent-test"); var twice = Start("/artifact.apk", command:"idempotent-test"); Check(once.Id == twice.Id, "duplicate command returns original task"); await Finish(once);
    var protocol = await Finish(engine.Create(new("itms-services://?action=download-manifest&url=" + Uri.EscapeDataString(site.Url + "/manifest.plist"), "ios")), "completed");
    Check(protocol.Branches[0].Artifact!.Metadata.Format == "ipa", "itms-services resolves without invoking system installer");
    var mismatch = await Finish(Start("/artifact.apk", "ios")); Check(mismatch.Branches[0].State == "platform_mismatch", "platform mismatch does not commit file");
    Check(catalog.List().Any(t => t.Id == dual.Id), "history persisted in SQLite");
    var inbox = Path.Combine(root, "browser-inbox"); Directory.CreateDirectory(inbox);
    foreach (var original in dual.Branches)
    {
        string fileId = Guid.NewGuid().ToString("N"), temp = Path.Combine(inbox, fileId + ".part");
        File.Copy(original.Artifact!.Path, temp);
        var request = new BrowserImportRequest(fileId, site.Url + "/browser?token=browsersecret", "blob:" + site.Url + "/temporary", [new(site.Url + "/browser-download?key=browsersecret", "POST", 200)]);
        var imported = await Finish(engine.ImportBrowser(request), "completed");
        Check(imported.Branches.Single().Platform == original.Platform && imported.Branches[0].Artifact!.Path == original.Artifact.Path && !File.Exists(temp), "browser import detects " + original.Platform + " and reuses file hash");
        Check(imported.Branches[0].Evidence.Any(e => e.Detail.Contains("POST")) && !Wire.Encode(imported).Contains("browsersecret"), "browser provenance retains method and redacts URL secrets");
        Check(engine.ImportBrowser(request).Id == imported.Id, "browser import idempotent after temporary file consumed");
    }
    string invalidId = Guid.NewGuid().ToString("N"), invalidTemp = Path.Combine(inbox, invalidId + ".part"); File.WriteAllText(invalidTemp, "<html>not a package</html>");
    var rejectedBrowser = await Finish(engine.ImportBrowser(new(invalidId, site.Url + "/browser", site.Url + "/fake.apk")));
    await Task.Delay(80);
    Check(rejectedBrowser.Branches[0].Artifact is null && !File.Exists(invalidTemp), "browser rejects invalid package and cleans staging");
    async Task<BrowserJob> Claim()
    {
        for (int i = 0; i < 100; i++) { var job = engine.NextBrowserJob(); if (job is not null) return job; await Task.Delay(30); }
        throw new Exception("Automatic browser job was not queued.");
    }
    var automatic = engine.Create(new(site.Url + "/js?token=autosecret", "all", "acquire", BrowserFallback:true));
    var firstJob = await Claim();
    Check(firstJob.TaskId == automatic.Id && firstJob.Url.Contains("autosecret") && !Wire.Encode(engine.Get(automatic.Id)).Contains("autosecret"), "browser fallback keeps live URL private and original task");
    Check(engine.NextBrowserJob() is null, "automatic browser claims are exclusive");
    var originalBranch = dual.Branches.Single(b => b.Platform == firstJob.Platform);
    string autoFile = Guid.NewGuid().ToString("N"); File.Copy(originalBranch.Artifact!.Path, Path.Combine(inbox, autoFile + ".part"));
    var autoImport = new BrowserImportRequest(autoFile, site.Url + "/js", site.Url + "/download", TaskId: firstJob.TaskId, Platform:firstJob.Platform, AttemptId:firstJob.AttemptId);
    Check(engine.ImportBrowser(autoImport).Id == automatic.Id, "automatic browser imports into original branch");
    var secondJob = await Claim();
    engine.FinishBrowser(secondJob.TaskId,secondJob.Platform,secondJob.AttemptId,"interaction");
    var automaticDone = await Finish(automatic, "partial");
    Check(automaticDone.Branches.Single(b => b.Platform == firstJob.Platform).Artifact is not null && automaticDone.Branches.Single(b => b.Platform == secondJob.Platform).State == "needs_browser", "manual handoff preserves successful sibling branch");
    Check(engine.ImportBrowser(autoImport).Id == automatic.Id, "automatic browser file import remains idempotent");
    var noEntry = engine.Create(new(site.Url + "/js", "ios", "acquire", BrowserFallback:true));
    var noEntryJob = await Claim();
    var noEntryDone = engine.FinishBrowser(noEntryJob.TaskId, noEntryJob.Platform, noEntryJob.AttemptId, "no_entry");
    Check(noEntryDone.Branches[0].Message.Contains("可见的下载按钮"), "browser failure explains which stage timed out");
    Check(noEntryDone.Branches[0].Evidence.Any(e => e.Kind == "browser_result"), "unsuccessful browser outcome is retained in source report");
    Check(engine.FinishBrowser(noEntryJob.TaskId, noEntryJob.Platform, noEntryJob.AttemptId, "page_error").Branches[0].Message == noEntryDone.Branches[0].Message, "late browser result does not replace recorded failure");
    var autoCancel = engine.Create(new(site.Url + "/js", "android", "acquire", BrowserFallback:true));
    var cancelJob = await Claim(); engine.Cancel(autoCancel.Id);
    Check(engine.FinishBrowser(cancelJob.TaskId,cancelJob.Platform,cancelJob.AttemptId,"timeout").State == "cancelled", "late browser completion cannot resurrect cancelled task");
    string cancelledFile = Guid.NewGuid().ToString("N"); File.Copy(originalBranch.Artifact.Path, Path.Combine(inbox,cancelledFile+".part"));
    try { engine.ImportBrowser(new(cancelledFile, site.Url,site.Url,TaskId:cancelJob.TaskId,Platform:cancelJob.Platform,AttemptId:cancelJob.AttemptId)); Check(false,"late import"); }
    catch(CaptureException e) { Check(e.Code == "session_expired", "cancelled browser attempt rejects late file"); }
    var inspectOnly = await Finish(engine.Create(new(site.Url + "/js", "ios", "inspect", BrowserFallback:true)));
    Check(inspectOnly.Branches[0].State == "needs_browser" && engine.NextBrowserJob() is null, "inspect-only mode does not click webpage buttons");
    foreach (string fileId in new[] { "../../outside", Guid.NewGuid().ToString("N") })
    { try { engine.ImportBrowser(new(fileId, site.Url, site.Url)); Check(false, "browser file boundary"); } catch (CaptureException e) { Check(e.Code == "invalid_file", "browser rejects missing or arbitrary file paths"); } }
    try { using var duplicate = new Catalog(root); Check(false, "single writer"); } catch (IOException) { Check(true, "data root single writer lease"); }
    await engine.StopAsync();
    string recoveryRoot = Path.Combine(root, "recovery");
    string abandoned, abandonedBrowser;
    string recoveryId;
    using (var beforeRestart = new Catalog(recoveryRoot))
    {
        var pending = new CaptureTask { CommandId = "recover", State = "running", Branches = [new() { Platform = "ios", State = "browser_running", Candidates = [new("old", "https://example.invalid/", "old")] },new() { Platform = "android", State = "browser_queued" }] };
        beforeRestart.Save(pending); recoveryId = pending.Id;
        var staging = Path.Combine(beforeRestart.Library, "staging"); Directory.CreateDirectory(staging);
        abandoned = Path.Combine(staging, Guid.NewGuid().ToString("N") + ".part"); File.WriteAllText(abandoned, "incomplete");
        Directory.CreateDirectory(Path.Combine(recoveryRoot, "browser-inbox")); abandonedBrowser = Path.Combine(recoveryRoot, "browser-inbox", Guid.NewGuid().ToString("N") + ".part"); File.WriteAllText(abandonedBrowser, "incomplete");
        for (int i = 0; i < 101; i++) beforeRestart.Save(new() { CommandId = "filler-" + i, State = "completed" });
    }
    using (var recovered = new Catalog(recoveryRoot))
    using (var restartedEngine = new CaptureEngine(recovered))
    {
        var old = recovered.FindByCommand("recover")!;
        Check(old.State == "interrupted" && old.Branches.All(b => b.State == "interrupted") && old.Branches[0].Candidates.Count == 0 && !File.Exists(abandoned), "restart recovers browser jobs and removes abandoned transfers");
        Check(!File.Exists(abandonedBrowser), "restart cleans abandoned browser downloads");
        var prior = recovered.FindByCommand("filler-0")!;
        var retry = restartedEngine.Create(new(site.Url + "/artifact.apk", "android", "acquire", "filler-0"));
        Check(retry.Id == prior.Id, "idempotency works outside latest 100 tasks");
    }
    string database = Path.Combine(recoveryRoot, "db", "catalog.sqlite");
    using (var newer = new Microsoft.Data.Sqlite.SqliteConnection(new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder { DataSource = database }.ToString()))
    {
        newer.Open(); using var command = newer.CreateCommand(); command.CommandText = "PRAGMA user_version=2"; command.ExecuteNonQuery();
        try { using var rejected = new Catalog(recoveryRoot); Check(false, "future schema rejection"); } catch (IOException) { Check(true, "future database schema rejected"); }
        command.CommandText = "PRAGMA user_version"; Check(Convert.ToInt64(command.ExecuteScalar()) == 2, "future schema version remains unchanged");
        command.CommandText = "PRAGMA user_version=1"; command.ExecuteNonQuery();
    }
    using (var reopened = new Catalog(recoveryRoot)) Check(reopened.FindByCommand("recover")!.Id == recoveryId, "failed startup releases data root lease");
    string malformed = Path.Combine(root, "malformed.ipa"); File.WriteAllBytes(malformed, "bplist00"u8.ToArray());
    Check(!PackageInspector.Inspect(malformed).Valid, "malformed container rejected");
    string traversal = Path.Combine(root, "traversal.apk");
    using (var archive = ZipFile.Open(traversal, ZipArchiveMode.Create)) archive.CreateEntry("../AndroidManifest.xml");
    Check(!PackageInspector.Inspect(traversal).Valid, "ZIP traversal entry rejected without extraction");
    Console.WriteLine($"RESULT: {checks.Count} checks passed. Fixture files are synthetic and not installable. Test data: {root}");
}
catch (Exception e) { Console.Error.WriteLine(e); Environment.ExitCode = 1; }

sealed class FixtureSite : IDisposable
{
    readonly HttpListener server = new(); readonly CancellationTokenSource stop = new();
    readonly byte[] apk = Package(false), ipa = Package(true), binary = Package(true, true), ordinary = Zip(new() { ["readme.txt"] = "not a package"u8.ToArray() });
    public string Url { get; }
    public int InspectHits;
    public FixtureSite()
    {
        var tcp = new TcpListener(IPAddress.Loopback, 0); tcp.Start(); int port = ((IPEndPoint)tcp.LocalEndpoint).Port; tcp.Stop(); Url = $"http://127.0.0.1:{port}";
        server.Prefixes.Add(Url + "/"); server.Start(); _ = Task.Run(async () => { while (!stop.IsCancellationRequested) { try { var c = await server.GetContextAsync(); _ = Task.Run(() => Serve(c)); } catch (HttpListenerException) { break; } catch (ObjectDisposedException) { break; } } });
    }
    async Task Serve(HttpListenerContext c)
    {
        try
        {
            string path = c.Request.Url!.AbsolutePath; bool ios = c.Request.UserAgent?.Contains("iPhone") == true;
            if (path is "/auto" or "/auto-mobile")
            {
                c.Response.SetCookie(new Cookie("browser_fixture", "allowed", "/")); c.Response.ContentType = "text/html; charset=utf-8";
                string target = ios ? "location.href='itms-services://?action=download-manifest&url='+encodeURIComponent(location.origin+'/auto-manifest')" : "const f=document.createElement('form');f.method='POST';f.action='/browser-download';document.body.append(f);f.submit()";
                string mobile = path == "/auto-mobile" ? "<meta name='viewport' content='width=device-width,initial-scale=1'><style>@media(min-width:768px){#entry{display:none}}</style>" : "";
                string deviceCheck = path == "/auto-mobile" ? "if(screen.width>=768||navigator.maxTouchPoints<1||!matchMedia('(pointer:coarse)').matches)return;" : "";
                var html = Encoding.UTF8.GetBytes("<!doctype html><html><meta charset='utf-8'>" + mobile + "<h1>动态下载测试</h1><div id='entry'></div><script>setTimeout(()=>{" + deviceCheck + "const b=document.createElement('button');b.textContent='立即下载';b.onclick=()=>{" + target + "};document.querySelector('#entry').append(b)},1200)</script></html>");
                c.Response.ContentLength64 = html.Length; await c.Response.OutputStream.WriteAsync(html); return;
            }
            if (path == "/auto-manifest")
            {
                if (c.Request.Cookies["browser_fixture"]?.Value != "allowed") { c.Response.StatusCode=403; return; }
                c.Response.ContentType="application/xml";
                var manifest = Encoding.UTF8.GetBytes("<plist><dict><key>items</key><array><dict><key>assets</key><array><dict><key>kind</key><string>software-package</string><key>url</key><string>" + Url + "/auto-file</string></dict></array></dict></array></dict></plist>");
                await c.Response.OutputStream.WriteAsync(manifest); return;
            }
            if (path == "/auto-file")
            {
                if (c.Request.Cookies["browser_fixture"]?.Value != "allowed") { c.Response.StatusCode=403; return; }
                c.Response.ContentType="application/octet-stream"; c.Response.AddHeader("Content-Disposition","attachment; filename=auto.ipa"); c.Response.ContentLength64=ipa.Length; await c.Response.OutputStream.WriteAsync(ipa); return;
            }
            if (path == "/browser")
            {
                c.Response.SetCookie(new Cookie("browser_fixture", "allowed", "/"));
                c.Response.ContentType = "text/html; charset=utf-8";
                string page = """
                <!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>包迹 · 浏览器验收页</title>
                <style>body{font:15px 'Segoe UI','Microsoft YaHei',sans-serif;color:#4c5472;background:#fafaff;padding:45px}h1{font-size:25px}p{color:#939bb0;line-height:1.8}button,a{display:inline-block;margin:8px 12px 8px 0;background:#7763be;color:white;padding:14px 20px;border:0;border-radius:9px;cursor:pointer;text-decoration:none}code{font-size:12px;color:#7885a5;overflow-wrap:anywhere}</style>
                <p>PACKAGE TRACE / LOCAL FIXTURE</p><h1>原会话下载测试</h1><p>这是本地合成测试包，不包含真实应用。</p>
                <p id="profile"></p><button id="post">POST + Cookie 下载</button><button id="blob">Blob 下载 APK</button><a id="ota">iOS 安装清单</a><a href="/browser?popup=1" target="_blank">弹窗入口</a><p id="bridge"></p><code id="ua"></code>
                <script>document.querySelector('#ua').textContent=navigator.userAgent;document.querySelector('#profile').textContent=navigator.userAgent.includes('iPhone')?'当前：iPhone UA · 下载 IPA':'当前：Android / 电脑 UA · 下载 APK';
                try{window.chrome.webview.postMessage({apiVersion:1,requestId:'fixture-untrusted',type:'tasks.create',payload:{url:location.origin+'/artifact.apk',platform:'android',mode:'acquire'}});document.querySelector('#bridge').textContent='已尝试宿主消息；应无任务或响应';}catch{document.querySelector('#bridge').textContent='外部页面消息接口已禁用'};
                document.querySelector('#post').onclick=()=>{const f=document.createElement('form');f.method='POST';f.action='/browser-download?token=browsersecret';document.body.append(f);f.submit()};
                document.querySelector('#blob').onclick=async()=>{const b=await(await fetch('/artifact.apk')).blob();const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='fixture.apk';a.click()};
                document.querySelector('#ota').href='itms-services://?action=download-manifest&url='+encodeURIComponent(location.origin+'/manifest.plist');</script></html>
                """;
                byte[] html = Encoding.UTF8.GetBytes(page); c.Response.ContentLength64 = html.Length; await c.Response.OutputStream.WriteAsync(html); return;
            }
            if (path == "/browser-download")
            {
                if (c.Request.HttpMethod != "POST") { c.Response.StatusCode = 405; return; }
                if (c.Request.Cookies["browser_fixture"]?.Value != "allowed") { c.Response.StatusCode = 403; return; }
                byte[] body = ios ? ipa : apk; c.Response.ContentType = "application/octet-stream"; c.Response.AddHeader("Content-Disposition", "attachment; filename=fixture." + (ios ? "ipa" : "apk"));
                c.Response.ContentLength64 = body.Length; await c.Response.OutputStream.WriteAsync(body); return;
            }
            string plist = $"<?xml version=\"1.0\"?><!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\"><plist version=\"1.0\"><dict><key>items</key><array><dict><key>assets</key><array><dict><key>kind</key><string>software-package</string><key>url</key><string>{Url}/redirect/ipa?token=topsecret</string></dict></array></dict></array></dict></plist>";
            if (path == "/cookie") { c.Response.SetCookie(new Cookie("fixture", "granted", "/")); c.Response.Redirect("/cookie.apk"); return; }
            if (path == "/cookie.apk" && c.Request.Cookies["fixture"]?.Value != "granted") { c.Response.StatusCode = 403; return; }
            if (path is "/redirect/ipa" or "/loop") { c.Response.StatusCode = 302; c.Response.RedirectLocation = path == "/loop" ? "/loop" : "/file?token=topsecret"; return; }
            if (path == "/large") { c.Response.ContentLength64 = CaptureEngine.MaxFile + 1; await c.Response.OutputStream.WriteAsync(new byte[1]); return; }
            if (path == "/slow")
            { c.Response.ContentLength64 = 1000000; byte[] bytes = new byte[1000]; bytes[0] = 0x50; bytes[1] = 0x4b; for (int i = 0; i < 1000; i++) { await c.Response.OutputStream.WriteAsync(bytes); await Task.Delay(30); } return; }
            byte[] result;
            if (path is "/artifact.apk" or "/cookie.apk" or "/second.apk") result = apk;
            else if (path == "/inspect.apk") { Interlocked.Increment(ref InspectHits); result = apk; }
            else if (path == "/file") result = ipa;
            else if (path == "/binary.ipa") result = binary;
            else if (path == "/ordinary.zip") result = ordinary;
            else
            {
                var text = path switch
                {
                    "/ua" => $"<a href='{(ios ? "/manifest.plist" : "/artifact.apk")}'>下载</a>",
                    "/partial" => ios ? "<script>unknown()</script>" : "<a href='/artifact.apk'>下载</a>",
                    "/manifest.plist" => plist,
                    "/ambiguous" => "<a href='/artifact.apk'>下载一</a><a href='/second.apk'>下载二</a>",
                    "/json" => $"{{\"outer\":{{\"unusualKey\":\"{Url}/artifact.apk\"}}}}",
                    "/webclip" => "<plist><dict><key>PayloadContent</key><array><dict><key>PayloadType</key><string>com.apple.webClip.managed</string></dict></array></dict></plist>",
                    _ => "<html><h1>需要网页脚本</h1></html>"
                }; result = Encoding.UTF8.GetBytes(text);
            }
            c.Response.ContentType = "application/octet-stream"; c.Response.ContentLength64 = result.Length; await c.Response.OutputStream.WriteAsync(result);
        }
        catch (Exception e) when (e is IOException or HttpListenerException or ObjectDisposedException) { }
        finally { c.Response.Close(); }
    }
    public void Dispose() { stop.Cancel(); server.Close(); stop.Dispose(); }
    static byte[] Zip(Dictionary<string, byte[]> files)
    { using var output = new MemoryStream(); using (var zip = new ZipArchive(output, ZipArchiveMode.Create, true)) foreach (var file in files) { using var stream = zip.CreateEntry(file.Key).Open(); stream.Write(file.Value); } return output.ToArray(); }
    static byte[] Package(bool ios, bool binary = false)
    {
        if (!ios) return Zip(new() { ["AndroidManifest.xml"] = Axml(), ["classes.dex"] = "dex\n035\0"u8.ToArray() });
        byte[] info = binary ? Bplist() : Encoding.UTF8.GetBytes("<plist><dict><key>CFBundleIdentifier</key><string>org.example.fixture</string><key>CFBundleExecutable</key><string>Fixture</string><key>CFBundleName</key><string>Fixture</string><key>CFBundleShortVersionString</key><string>1.2.3</string></dict></plist>");
        return Zip(new() { ["Payload/Fixture.app/Info.plist"] = info, ["Payload/Fixture.app/Fixture"] = [0xcf,0xfa,0xed,0xfe,0,0,0,0] });
    }
    static byte[] Axml()
    {
        string[] strings = ["manifest", "package", "com.example.fixture", "versionName", "1.0.0"];
        using var data = new MemoryStream(); using var d = new BinaryWriter(data); var offsets = new List<int>();
        foreach (var text in strings) { offsets.Add((int)data.Position); var bytes = Encoding.UTF8.GetBytes(text); d.Write((byte)text.Length); d.Write((byte)bytes.Length); d.Write(bytes); d.Write((byte)0); }
        while (data.Length % 4 != 0) d.Write((byte)0);
        int poolSize = 28 + offsets.Count * 4 + (int)data.Length;
        using var stream = new MemoryStream(); using var w = new BinaryWriter(stream);
        w.Write((ushort)3); w.Write((ushort)8); w.Write(8 + poolSize + 76);
        w.Write((ushort)1); w.Write((ushort)28); w.Write(poolSize); w.Write(strings.Length); w.Write(0); w.Write(256); w.Write(28 + strings.Length * 4); w.Write(0);
        foreach (int offset in offsets) w.Write(offset); w.Write(data.ToArray());
        w.Write((ushort)0x102); w.Write((ushort)16); w.Write(76); w.Write(1); w.Write(uint.MaxValue); w.Write(uint.MaxValue); w.Write(0); w.Write((ushort)20); w.Write((ushort)20); w.Write((ushort)2); w.Write((ushort)0); w.Write((ushort)0); w.Write((ushort)0);
        foreach (var pair in new[] { (1,2), (3,4) }) { w.Write(uint.MaxValue); w.Write(pair.Item1); w.Write(pair.Item2); w.Write((ushort)8); w.Write((byte)0); w.Write((byte)3); w.Write(pair.Item2); }
        return stream.ToArray();
    }
    static byte[] Bplist()
    {
        string[] strings = ["CFBundleIdentifier", "org.example.fixture", "CFBundleExecutable", "Fixture", "CFBundleShortVersionString", "1.2.3"];
        using var stream = new MemoryStream(); stream.Write("bplist00"u8); var offsets = new List<int>();
        foreach (string s in strings) { offsets.Add((int)stream.Position); if (s.Length < 15) stream.WriteByte((byte)(0x50 + s.Length)); else { stream.WriteByte(0x5f); stream.WriteByte(0x10); stream.WriteByte((byte)s.Length); } stream.Write(Encoding.ASCII.GetBytes(s)); }
        offsets.Add((int)stream.Position); stream.Write(new byte[]{0xd3,0,2,4,1,3,5}); int table = (int)stream.Position;
        foreach (int offset in offsets) { stream.WriteByte((byte)(offset >> 8)); stream.WriteByte((byte)offset); }
        byte[] trailer = new byte[32]; trailer[6] = 2; trailer[7] = 1; trailer[15] = 7; trailer[23] = 6; trailer[30] = (byte)(table >> 8); trailer[31] = (byte)table; stream.Write(trailer); return stream.ToArray();
    }
}
