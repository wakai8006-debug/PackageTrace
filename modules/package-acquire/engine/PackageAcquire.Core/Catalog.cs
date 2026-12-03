using Microsoft.Data.Sqlite;

namespace PackageAcquire;

public sealed class Catalog : IDisposable
{
    private readonly SqliteConnection db;
    private readonly FileStream lease;
    private readonly object gate = new();
    public string Root { get; }
    public string Library { get; }
    public Catalog(string root)
    {
        Root = Path.GetFullPath(root);
        Directory.CreateDirectory(Root);
        lease = new FileStream(Path.Combine(Root, "worker.lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
        Library = Path.Combine(Root, "library");
        Directory.CreateDirectory(Library);
        Directory.CreateDirectory(Path.Combine(Root, "db"));
        db = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = Path.Combine(Root, "db", "catalog.sqlite") }.ToString());
        try
        {
        db.Open();
        using var cmd = db.CreateCommand();
        cmd.CommandText = "PRAGMA user_version";
        if (Convert.ToInt64(cmd.ExecuteScalar()) > 1) throw new IOException("数据目录由更新版本创建，请使用对应版本打开。");
        cmd.CommandText = "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000; CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, command_id TEXT NOT NULL UNIQUE, updated TEXT NOT NULL, snapshot TEXT NOT NULL CHECK(json_valid(snapshot))); PRAGMA user_version=1;";
        cmd.ExecuteNonQuery();
        foreach (var task in List(recovering: true))
        {
            if (task.State is "running" or "queued" or "awaiting_user")
            {
                task.State = "interrupted";
                foreach (var branch in task.Branches.Where(b => b.State is "running" or "queued" or "awaiting_user" or "browser_running" or "browser_queued"))
                { branch.State = "interrupted"; branch.Message = "运行会话已结束，请重新输入入口开始；临时鉴权未写入历史。"; branch.Candidates.Clear(); }
                Save(task);
            }
        }
        foreach (var staging in new[] { Path.Combine(Library, "staging"), Path.Combine(Root, "browser-inbox") })
            if (Directory.Exists(staging) && (File.GetAttributes(staging) & FileAttributes.ReparsePoint) == 0)
                foreach (var file in Directory.EnumerateFiles(staging, "*.part"))
                    if (Guid.TryParseExact(Path.GetFileNameWithoutExtension(file), "N", out _) && (File.GetAttributes(file) & FileAttributes.ReparsePoint) == 0) File.Delete(file);
        }
        catch { db.Dispose(); lease.Dispose(); throw; }
    }
    public void Save(CaptureTask task)
    {
        lock (gate)
        {
            task.Updated = DateTimeOffset.UtcNow;
            using var cmd = db.CreateCommand();
            cmd.CommandText = "INSERT INTO tasks VALUES($id,$command,$updated,$snapshot) ON CONFLICT(id) DO UPDATE SET updated=excluded.updated,snapshot=excluded.snapshot";
            cmd.Parameters.AddWithValue("$id", task.Id); cmd.Parameters.AddWithValue("$command", task.CommandId);
            cmd.Parameters.AddWithValue("$updated", task.Updated.ToString("O")); cmd.Parameters.AddWithValue("$snapshot", Wire.Encode(task)); cmd.ExecuteNonQuery();
        }
    }
    public CaptureTask? FindByCommand(string command)
    {
        lock (gate)
        {
            using var cmd = db.CreateCommand(); cmd.CommandText = "SELECT snapshot FROM tasks WHERE command_id=$command";
            cmd.Parameters.AddWithValue("$command", command);
            return cmd.ExecuteScalar() is string snapshot ? Wire.Decode<CaptureTask>(snapshot) : null;
        }
    }
    public List<CaptureTask> List(bool recovering = false)
    {
        lock (gate)
        {
            using var cmd = db.CreateCommand(); cmd.CommandText = recovering
                ? "SELECT snapshot FROM tasks WHERE json_extract(snapshot,'$.state') IN ('running','queued','awaiting_user')"
                : "SELECT snapshot FROM tasks ORDER BY updated DESC LIMIT 100";
            using var reader = cmd.ExecuteReader(); var list = new List<CaptureTask>();
            while (reader.Read()) list.Add(Wire.Decode<CaptureTask>(reader.GetString(0))); return list;
        }
    }
    public void Dispose() { db.Dispose(); lease.Dispose(); }
}
