# WebKit 检查器的公开来源

公开版不使用从 SniffMaster 提取的 WebKit 前端。`tools/fetch-webkit.py` 从以下固定公开提交生成 `modules/network-forensics/ui/webkit/`：

- WebKit：<https://github.com/WebKit/WebKit/tree/e9cce05f5f21694f3c7f2d384199abb595056150/Source/WebInspectorUI/UserInterface>
- Chromium 兼容补丁：<https://github.com/HimbeersaftLP/ios-safari-remote-debug-kit/tree/5c44158446ecafbbeff1cfd6d06ad27ff1a37cc5>，保留 GPL-3.0 LICENSE。

PackageTrace 自有适配代码在 `modules/network-forensics/inspector-adapter/`，负责受保护的消息传输、协议选择、导出与宿主状态。WebKit 和 External 依赖的文件级通知随资源保留，不将它们改标为 PackageTrace 版权。

```powershell
.tools/network-runtime/Scripts/python.exe -X utf8 tools/fetch-webkit.py
```

脚本需要 Git 和网络。它验证提交号，拒绝覆盖不受它管理的目录，并在生成目录中记录来源和逐文件 SHA-256。该目录是可重建依赖，不提交到 Git。

`--webkit-checkout` 与 `--compat-checkout` 可复用已经检出的相同固定提交；脚本只读取所指定的干净 checkout，不修改这些目录。上游入口或初始化结构变化时会停止构建，必须核对适配器后才更新锁定提交。

协议选择以所连接设备版本匹配已有 iOS 定义。使用较早定义时显示提示；这不保证所有新命令或所有 iOS 版本都已验证。浏览器回归使用合成协议端点，不能替代 iPhone 真机验收。

公开资源不包含可选的 WebKitAdditions 私有端口扩展。原生函数自动补全参数按上游生成器支持的 overrides 回退方式生成，没有执行完整 WebCore IDL 构建；这部分补全列表可能少于 Safari 原生开发工具。
