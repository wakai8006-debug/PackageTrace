using System.Diagnostics;
using System.IO;
using System.IO.Pipes;

namespace PackageTrace.Desktop;

internal static class WorkerStartup
{
    public static void CheckWorkspace(string data)
    {
        Directory.CreateDirectory(data);
        try
        {
            using var lease = new FileStream(Path.Combine(data, "worker.lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
        }
        catch (IOException ex) when ((ex.HResult & 0xffff) is 32 or 33)
        {
            throw new IOException("安装包工作空间正在被另一个包迹窗口使用。请先在那个窗口完成任务并关闭，再点击“重新连接”。", ex);
        }
        // The worker takes the authoritative lease; this preflight only improves diagnostics.
    }

    public static async Task ConnectAsync(NamedPipeClientStream pipe, Process worker, CancellationToken cancellationToken, int timeoutMs = 15000)
    {
        using var waiting = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        Task connect = pipe.ConnectAsync(timeoutMs, waiting.Token);
        Task exit = worker.WaitForExitAsync(waiting.Token);
        try
        {
            await Task.WhenAny(connect, exit);
            cancellationToken.ThrowIfCancellationRequested();
            if (worker.HasExited)
                throw new IOException(worker.ExitCode == 2
                    ? "安装包工作空间被占用或无法访问。关闭使用此目录的其他包迹窗口，并检查目录权限后重试。"
                    : "安装包引擎在连接前退出，请检查发行包文件是否完整后重试。");
            await connect;
        }
        catch (TimeoutException ex)
        {
            throw new IOException("安装包引擎未在 15 秒内就绪，请点击“重新连接”重试。", ex);
        }
        finally
        {
            waiting.Cancel();
            // Observe both operations so closing or retrying leaves no pending pipe connection.
            try { await Task.WhenAll(connect, exit); } catch (Exception) { }
        }
    }
}
