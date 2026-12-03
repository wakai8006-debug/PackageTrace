using System.Text.Json;

namespace PackageAcquire;

public static class Wire
{
    public static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web) { WriteIndented = false };
    public static string Encode<T>(T value) => JsonSerializer.Serialize(value, Json);
    public static T Decode<T>(string value) => JsonSerializer.Deserialize<T>(value, Json)!;
}
public sealed record CreateRequest(string Url, string Platform = "all", string Mode = "acquire", string? CommandId = null, bool BrowserFallback = false);
public sealed record BrowserJob(string TaskId, string Platform, string Url, string AttemptId);
public sealed record BrowserTrace(string Url, string Method, int Status);
public sealed record BrowserImportRequest(string FileId, string PageUrl, string DownloadUrl, List<BrowserTrace>? Trail = null, string? TaskId = null, string? Platform = null, string? AttemptId = null);
public sealed record Evidence(string Kind, string Url, string Detail, DateTimeOffset Time);
public sealed record Candidate(string Id, string Url, string Label);
public sealed record PackageInfo(string Format, string? Identifier, string? Version, string? Name, string Status);
public sealed record Artifact(string Sha256, long Bytes, string Path, PackageInfo Metadata);
public sealed class Branch
{
    public string Platform { get; set; } = "";
    public string State { get; set; } = "queued";
    public string Message { get; set; } = "排队等待";
    public long Bytes { get; set; }
    public long? Total { get; set; }
    public List<Evidence> Evidence { get; set; } = [];
    public List<Candidate> Candidates { get; set; } = [];
    public Artifact? Artifact { get; set; }
    public string? BrowserAttemptId { get; set; }
    public string? BrowserFileId { get; set; }
}
public sealed class CaptureTask
{
    public string Id { get; set; } = Guid.NewGuid().ToString("N");
    public string CommandId { get; set; } = "";
    public string Input { get; set; } = "";
    public string Mode { get; set; } = "acquire";
    public bool BrowserFallback { get; set; }
    public string State { get; set; } = "queued";
    public DateTimeOffset Created { get; set; } = DateTimeOffset.UtcNow;
    public DateTimeOffset Updated { get; set; } = DateTimeOffset.UtcNow;
    public string Library { get; set; } = "";
    public List<Branch> Branches { get; set; } = [];
}
public sealed record InspectorResult(bool Valid, PackageInfo? Metadata, string Reason);
public sealed class CaptureException(string code, string message) : Exception(message)
{
    public string Code { get; } = code;
}
public static class Urls
{
    public static Uri Parse(string input)
    {
        if (string.IsNullOrWhiteSpace(input) || input.Length > 16384 || !Uri.TryCreate(input.Trim(), UriKind.Absolute, out var uri))
            throw new CaptureException("invalid_url", "请输入完整的 http、https 或 itms-services 地址。");
        if (uri.Scheme == "itms-services")
        {
            var query = uri.Query.TrimStart('?').Split('&');
            var part = query.FirstOrDefault(x => x.StartsWith("url=", StringComparison.OrdinalIgnoreCase));
            if (part is null) throw new CaptureException("invalid_manifest", "安装协议缺少清单地址。");
            uri = new Uri(Uri.UnescapeDataString(part[4..]));
        }
        if (uri.Scheme is not ("https" or "http") || !string.IsNullOrEmpty(uri.UserInfo))
            throw new CaptureException("unsupported_scheme", "仅支持不含用户名密码的 HTTP(S) 地址。");
        return new UriBuilder(uri) { Fragment = "" }.Uri;
    }
    public static string Display(Uri uri)
    {
        var builder = new UriBuilder(uri) { UserName = "", Password = "", Fragment = "", Query = "" };
        return builder.Uri.AbsoluteUri + (uri.Query.Length > 0 ? "?[参数已隐藏]" : "");
    }
}
