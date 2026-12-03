# 包迹 · PackageTrace

面向 Windows 的模块化本地取证工作台。安装包获取、手机画面采集、Telegram 资料检索和网络采集各自作为独立模块运行，通过本地协议接入宿主。

这是开发中的 **alpha 源码版本**。构建成功和模拟测试不代表所有手机、系统版本或采集方式均已通过真机验证。具体检查记录见 [VALIDATION.md](VALIDATION.md)。

## 功能与边界

| 模块 | 主要功能 | 使用条件 |
| --- | --- | --- |
| 安装包获取 | 解析下载页面、APK / IPA / 安装清单、内置浏览器辅助获取、来源记录与本地归档 | 目标站点允许访问；登录、动态页面及下载限制因站点而异 |
| 手机取证 | 实时画面、电脑控制、截图、录像、聊天页标记、自动翻页、会话管理与导出 | Android / ADB 兼容鸿蒙使用 scrcpy；iPhone / 纯鸿蒙依赖相应投屏及控制通道，能力按实际连接展示 |
| TG 云取证 | 多账号与案件隔离、在线浏览、增量留存、离线检索、官方 HTML / JSON 导出目录导入、附件与 OCR | 官方导出资料可离线导入；在线功能需操作者自己的 Telegram API 凭据和账号授权 |
| 网络取证 | HTTPS 代理、iOS 数据流、Frida 采集、HTTP 诊断、WebKit 检查、筛选与证据文件管理 | 依通道需要配对、驱动、开发者设置、诊断文件或测试进程访问权限；不保证解密任意应用 |

截图、录像与派生检索资料保存在电脑上。自动翻页有停止、重复画面和边界判断，但动态内容或加载失败时仍可能需要人工核对。哈希和操作记录用于检查文件是否变化，不能单独证明远端内容真实或采集完整。

## 源码结构

```text
hosts/standalone-windows/     .NET 8 WPF + WebView2 桌面宿主
modules/package-acquire/     安装包模块（C# / JavaScript）
modules/mobile-forensics/    手机模块（Python / JavaScript）
modules/telegram-forensics/  TG 模块（Python / React / TypeScript）
modules/network-forensics/   网络模块（Python / Go / JavaScript）
sdk/                        模块接入协议与共享运行时
tests/                      合成数据与本地服务回归测试
tools/                      依赖准备、构建、检查脚本
docs/                       操作说明、设计与能力核对记录
```

各模块通过 [模块协议](sdk/local-module-protocol.md) 与宿主通信。模块可以独立替换；集成到其他应用时需实现相应的宿主桥接与生命周期管理，不是把 EXE 窗口嵌入网页。

## 构建

准备 Windows x64、Git、.NET 8 SDK、Python 3.12 x64、Node.js 22 LTS 与 Go 1.25 或满足 go.mod 的工具链。桌面运行需要 Microsoft Edge WebView2 Runtime。

在 PowerShell 中执行：

```powershell
git clone https://github.com/wakai8006-debug/PackageTrace.git
cd PackageTrace
pwsh -File tools/bootstrap.ps1
pwsh -File tools/check.ps1
pwsh -File tools/build.ps1 -SkipTests
```

`bootstrap.ps1` 创建两个本地 Python 虚拟环境、安装锁定依赖并安装 TG 前端依赖。构建脚本会从固定上游版本准备 scrcpy、ADB、OCR 和 WebKit 资源；首次构建需要联网与足够磁盘空间。源码仓库不包含这些下载的二进制，也不包含旧 SniffMaster EXE、用户工作空间、采集数据或登录会话。

默认只生成 `artifacts/` 下的目录，不生成压缩包。需要压缩包时才显式加 `-CreateArchives`。若只修改 C# / 静态界面，可在已有模块构建产物的前提下使用 `-SkipPythonBuild`。

完整 WebKit 检查器从 [WebKit 上游](https://github.com/WebKit/WebKit) 的固定提交重建；对应版本与准备方法见 [WebKit 构建说明](docs/WebKit构建说明.md)，不使用从其他程序中提取的前端包。

## 数据与配置

默认工作空间在 `%LOCALAPPDATA%/PackageTrace/workspaces/default/`。修改、删除或导出采集记录前，请确认当前案件、账号与目标设备。

Telegram 联网功能需在连接设置中填写自己申请的 API ID 和 API Hash；申请方式见 [Telegram 官方说明](https://core.telegram.org/api/obtaining_api_id)。公开源码不提供共用的 API 凭据。官方导出目录的离线导入和检索无需这些凭据。

Windows 用户凭据按模块使用 DPAPI 保护；这不等于整块证据磁盘加密。请勿在 Issue、PR、测试夹具或截图中上传真实聊天、手机号、验证码、会话文件、证书私钥或案件数据。更多见 [SECURITY.md](SECURITY.md)。

## 许可与贡献

项目代码采用 [GNU GPL v3.0](LICENSE)（GPL-3.0-only）。第三方组件保留各自许可，见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。GPL 不赋予其他作品、商标或未获许可程序的再分发权。

欢迎提交可复现问题与改进。请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md)，使用合成数据，并明确区分模拟测试和真机测试。
