using System.Text.Json;
using System.Windows;
using Microsoft.Web.WebView2.Wpf;

namespace PackageAcquire.Browser;

public partial class BrowserWorkspace
{
    async Task ConfigureViewportAsync(WebView2 view, string platform)
    {
        if (platform == "desktop") return; // Desktop has its own unmodified WebView/profile.
        int width = platform == "ios" ? 390 : 412;
        view.MaxWidth = width;
        view.HorizontalAlignment = HorizontalAlignment.Center;
        view.UpdateLayout();
        var resizeGate = new SemaphoreSlim(1);
        async Task Apply()
        {
            await resizeGate.WaitAsync();
            try
            {
                if (disposed || view.CoreWebView2 is null) return;
                int height = view.ActualHeight >= 100 ? (int)view.ActualHeight : 844;
                // UA alone leaves desktop media queries and screen.width intact.
                await view.CoreWebView2.CallDevToolsProtocolMethodAsync("Emulation.setDeviceMetricsOverride",
                    JsonSerializer.Serialize(new { width, height, deviceScaleFactor = 1, mobile = true, screenWidth = width, screenHeight = height }));
            }
            finally { resizeGate.Release(); }
        }
        await Apply();
        await view.CoreWebView2.CallDevToolsProtocolMethodAsync("Emulation.setTouchEmulationEnabled", "{\"enabled\":true,\"maxTouchPoints\":5}");
        view.SizeChanged += async (_, _) =>
        {
            if (view.Visibility != Visibility.Visible || view.ActualHeight < 100) return;
            try { await Apply(); }
            catch (Exception ex) when (ex is InvalidOperationException or System.Runtime.InteropServices.COMException or ObjectDisposedException)
            { if (!disposed && view == active) { PageStatus.Text = "手机视口设置失败，请重新打开浏览会话。"; CompleteAutomatic("viewport_error"); } }
        };
    }
}
