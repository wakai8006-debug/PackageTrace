# 网络取证模块 · 0.3.6-alpha.1

独立本地模块 `network.forensics`，采用 Python 采集服务、Go/Goja 规则核心和 PackageTrace 界面，通过 `local-http-stdio-v1` 接入桌面宿主。

## 采集方式

- HTTPS 代理：请求 / 响应 / WebSocket、本机代理恢复、CA 准备、范围筛选与脚本、HAR 和原始 Flow。
- iOS 数据流：配对设备、进程范围、原始包与 PCAPNG；HTTPS 数据包可能仍是密文。
- 数据流采集：通过 Frida 选择设备和进程，对已适配导出函数采集数据；静态链接、自定义加密和不支持的 ABI 不保证可用。
- HTTP 诊断：依赖 Apple 对应诊断配置、配对和开发者通道；按状态指导操作者，手机确认与官方文件取得不能静默跳过。
- WebKit：iOS / Android 目标发现及常用网络、DOM / CSS、控制台、源码和断点面板。完整 iOS WebKit 面板由公开上游固定提交重建，见 `tools/fetch-webkit.py`，不是从参考程序提取的资源。

提供设备辅助操作、历史任务、重命名 / 删除、打开目录、记录检索和导出。写入手机、删除、证书和代理等操作会影响目标环境，应核对设备和界面提示。

## 构建与数据

在项目根目录运行 `tools/bootstrap.ps1`，再执行 `tools/build-network-module.ps1`。Go 依赖在 `engine-go/go.mod` / `go.sum`，Python 依赖在根目录 `tools/network-requirements.lock`。完整 WebKit 资源锁定在 `tools/webkit-sources.lock.json`，生成目录不提交 Git。

默认数据位于 `%LOCALAPPDATA%/PackageTrace/workspaces/default/modules/network.forensics`，任务目录保存原件、索引、导出与操作信息。CA 私钥按当前 Windows 用户 DPAPI 保护，不随源码分发。

## 来源与验证边界

SniffMaster 曾用于功能结构和流程核对。本模块不是 SniffMaster 完整源码的恢复版；不包含其 EXE、登录 / 广告界面或提取的前端包。兼容入口及差异见源码和历史核对文档。

本地代理、Go 规则、合成设备协议和受保护服务边界有回归测试；完整 WebKit 的浏览器回归使用合成手机协议端点。实际系统、应用、TLS 库与手机写操作仍需各自验收，不能以构建成功或按钮存在代替。当前验证结果以根目录 `VALIDATION.md` 为准。
