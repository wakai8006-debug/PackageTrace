# 第三方来源与许可

PackageTrace 自有代码按 GPL-3.0-only 发布。下表是主要组件的来源索引，不取代具体版本随附的 LICENSE / NOTICE。已收集的通知位于根目录及各模块的 `third-party-licenses/`，锁定版本位于对应 lock / go.sum / packages.lock.json。

| 组件 | 上游 | 许可信息 |
| --- | --- | --- |
| .NET / WPF | https://github.com/dotnet | MIT；发布时保留运行时通知 |
| WebView2 | https://learn.microsoft.com/microsoft-edge/webview2/ | 使用 Microsoft SDK / Runtime 的对应条款 |
| React、Vite、TypeScript 等前端依赖 | npm lock 文件中的公开包 | 各包许可，见 frontend 第三方通知 |
| FastAPI、Uvicorn、Telethon | https://github.com/fastapi/fastapi · https://github.com/encode/uvicorn · https://github.com/LonamiWebs/Telethon | 各包原始许可 |
| scrcpy | https://github.com/Genymobile/scrcpy | Apache-2.0 |
| Android platform-tools / ADB | https://developer.android.com/tools/releases/platform-tools | 按下载包内 NOTICE 与适用条款使用 |
| mitmproxy | https://github.com/mitmproxy/mitmproxy | MIT |
| Frida | https://github.com/frida | 各子组件原始许可，含 wxWindows Library Licence 等 |
| pymobiledevice3 | https://github.com/doronz88/pymobiledevice3 | GPL-3.0 |
| Go / Goja | https://go.dev/ · https://github.com/dop251/goja | Go BSD 风格许可；Goja MIT |
| WebKit WebInspector | https://github.com/WebKit/WebKit | 文件级版权 / BSD 风格及 External 中各自许可；构建保留完整资源通知 |
| Tesseract 与语言数据 | https://github.com/tesseract-ocr/tesseract · https://github.com/tesseract-ocr/tessdata | Apache-2.0；Windows 分发依赖各自许可 |
| PyAV / FFmpeg | https://github.com/PyAV-Org/PyAV · https://ffmpeg.org/legal.html | PyAV BSD；FFmpeg 取决于实际构建选项，发布二进制时必须复核 |

PyInstaller 及 Python / OCR / 网络依赖的通知由构建脚本收集。下载依赖并不改变这些组件的许可；第三方二进制是否允许按特定方式分发需按实际产物复核。本次公开的是源码，不包含 EXE 发行包。

## 来源界限

Telegram 模块包含用户自有 APK_FX 工程迁移后的逻辑，其来源记录在 `modules/telegram-forensics/SOURCE.json`。本项目不包含 Telegram Desktop 的导出数据或登录凭据。

SniffMaster 曾作为功能与交互核对参考，但没有取得其完整 Go / 服务端源码。公开版本不分发 SniffMaster EXE、从样本复制的测试脚本或提取的 WebKit 资源包。网络模块的采集器、Go/Goja 兼容核心和界面是 PackageTrace 的实现，不声称获得或开源了 SniffMaster 全部源码。

完整 WebKit 面板改为从固定公开上游重建，PackageTrace 适配器在 `modules/network-forensics/inspector-adapter/`。Telegram 背景图与安装包模块 SVG 为本项目原创资源。
