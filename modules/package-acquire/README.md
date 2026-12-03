# 包迹 · 0.3.1-alpha.1

本版修复只切 UA、仍使用桌面宽度导致下载按钮被隐藏的问题。手机模式同时配置页面宽度、屏幕尺寸和触控能力；Android 为 412 CSS 像素，iPhone 为 390 CSS 像素。自动浏览的无可见入口、点击后无下载、清单异常和下载超时分别记录原因，最近任务直接显示失败说明。

自动浏览接力：桌面端默认勾选“自动处理动态网页”，点击“开始获取”后，静态解析找不到入口时自动加载对应 Android / iPhone 页面、等待脚本渲染、点击明确的下载入口，并跟进 iOS 安装清单。浏览器下载保留当前会话，结果直接合并到原任务的对应分支。数据库兼容上一版。

安装包获取模块的首个可运行版本。输入入口，分别用 Android / iPhone 网页 UA 解析静态 HTTP 下载链，保存 APK / IPA、包内标识、SHA-256 与来源记录。不会自动安装或执行取得的文件。

## 运行

解压完整发行包，双击 `PackageTrace.exe`。不要单独移动 EXE，保留相邻 DLL 和 `modules` 文件夹。面向 Windows 10/11 x64；系统需要 Microsoft Edge WebView2 Runtime。`standalone` 发行包已包含 .NET 8.0.31，`framework-dependent` 包需要另装 .NET 8 Desktop Runtime 8.0.31 或更高 8.0 补丁版。首版未签名，未制作安装向导和自动更新。

1. 输入完整 HTTP(S) 或 `itms-services://` 地址，选择目标平台。
2. “开始获取”沿唯一候选继续；出现多个候选时选择目标。“仅分析链接”停在候选处；如果入口直接返回安装包，仍需接收临时文件才能校验，可以再保存或取消。
3. 查看安装包与来源链，打开文件所在目录，或导出 JSON 报告。
4. 自动浏览过程中可查看页面，也可点击“停止自动操作”取消该任务未完成的分支。多个同等候选、登录验证或超时会停止自动操作，并提供“在浏览器继续”；历史任务缺少已脱敏的原始参数时，需要重新粘贴入口。主动打开的手动浏览工作区会暂停领取新自动任务，返回工作台后继续。
5. 取消勾选“自动处理动态网页”或使用“仅分析链接”，都不会自动点击网页。手动浏览右侧列出观察到的入口；交给“静态引擎获取”会另建 GET 会话，不携带浏览器 Cookie。

任务与报告中的来源查询参数在持久化前隐藏；不导出 Cookie、请求体或认证头。浏览器使用独立的 InPrivate 配置，每种 UA 隔离会话；“清空浏览会话”关闭这些页面并开启新会话。WebView2 自身的运行缓存不属于任务报告，不承诺没有运行痕迹。**网址路径、域名、站点元数据仍会保留，路径也可能含令牌，分享报告前需人工检查。** 没有自动日志上传。

## 已实现与边界

- GET 直链、HTTP 301/302/303/307/308、相对地址、静态 HTML 下载链接、meta refresh、JSON URL 字段、OTA plist、itms-services 清单解析。
- 分平台 UA 与 Cookie 会话；从实际 ZIP 结构读取 APK 二进制 AndroidManifest.xml、IPA XML/二进制 Info.plist。名称引用 Android 资源表时可能无法显示友好名称。
- 取消、候选选择、部分成功、最近 100 条历史、重启中断标识、SHA-256 去重、来源报告与文件定位。
- 2 条同时运行的分支，最多 32 个活动/待选会话；每个会话最多 32 次请求，自动链深度 12，单包 512 MiB、页面 8 MiB。
- 原生 WebView2 工作区：前进、后退、刷新、UA 切换、人工操作 JavaScript 网页；HTTP / POST / Blob 实际下载交接，itms-services 清单捕获，不调用系统安装器。一次接收一个浏览器下载。WebView2 自身的网页资源加载不受静态引擎的 8 MiB 页面限制。
- 自动接力采用明确下载链接与可见按钮识别；按平台筛选，跳过登录、付款、信任、授权、删除等按钮及带敏感输入的表单。每个分支最多 4 次不同按钮点击、12 次主页面导航；50 秒未触发有效文件即停止，文件下载最长 5 分钟。自动浏览保留浏览器内 Cookie；静态 HTTP 阶段的 Cookie 不迁入浏览器，会重新加载失败入口。OTA XML 清单最多 2 MiB，使用浏览器会话读取并跟进唯一 software-package 地址。不处理跨域 iframe 内按钮、画布按钮、所有验证码类型或所有设备检测。
- 浏览器来源记录保存最近最多 80 条已观察响应；它们只是观察记录，不声称构成完整下载因果链。最多显示 100 个候选；退出后不恢复页面、Cookie 或候选。手动浏览的独立下载接收完成才创建任务；自动下载写回已有任务，接收中的进度在浏览器底栏显示，异常退出后清理未完成文件，不支持断点续传。

尚未实现通用网页自动化、验证码处理、账号管理、代理设置、断点续传、目录配置、APK 资源表/签名认证、IPA 重签名、App Store 获取、XAPK/APKS、任务搜索/分页和正式插件管理器。浏览器能够运行网页脚本，但不等同于 iPhone，也不会解密所有网络响应或绕过站点访问控制；只对实际触发的浏览器下载接收字节，不承诺任意链接都成功。

容器可读不代表包安全、签名有效或能安装。包解析在独立子进程中限时 20 秒运行，限制 ZIP 条目数与元数据大小，拒绝穿越路径且不解压；**尚未实现完整 OS 沙箱和子进程内存硬上限**。磁盘不足、断电及真实恶意样本的长期压力验证未完成。请将本版用于受控技术验证。

## 模块与数据

```text
package-trace/
  hosts/standalone-windows/          Windows 外壳和消息桥
  modules/package-acquire/          完整获取业务模块
    module.json                     模块版本、接口和入口
    engine/PackageAcquire.Core/     解析、下载、校验、数据
    engine/PackageAcquire.Worker/   独立运行端与解析子进程
    browser/PackageAcquire.Browser.Wpf/ 模块自带的 Windows 浏览器组件
    ui/                             模块页面、样式、素材
  sdk/module-protocol.md            接入契约
  tests/PackageAcquire.Tests/       本地样例站与集成检查
  tools/                           构建与开发预览
```

运行数据位于 `%LOCALAPPDATA%/PackageTrace/workspaces/default/modules/package.acquire/`：

```text
db/catalog.sqlite                   SQLite alpha-v1 任务快照
library/objects/sha256/ab/<hash>/     按内容寻址的 package.apk / package.ipa
library/staging/<uuid>.part          本次接收的临时文件
reports/<task-id>.json               导出的来源报告
ui-profile/                         WebView2 本地 UI 配置
browser-profile/                    外部页面独立 WebView2 运行目录
browser-inbox/<uuid>.part            原会话下载的临时文件
worker.lock                         单实例数据目录锁
```

文件库先原子提交文件再保存任务记录；异常退出可能留下孤立对象，不会据此制造成功记录。重启将未结束任务标为中断，清理命名符合本模块规范的残留临时文件。运行时同一数据目录仅允许一个 Worker；备份应先关闭软件，再复制整个模块数据目录。首版不自动迁移、删除或清理历史对象。

当前数据库采用单表 JSON 快照，是 alpha 验证实现。设计目录的 16 表草案尚未落地，不能直接覆盖本版数据库。高版本数据库拒绝打开，未来迁移必须另做版本化转换和备份。

交付中的 `modules/package-acquire` 包含 UI、运行端、`desktop/` 浏览器组件和依赖，可整体交付；接入其他工具集仍需实现本项目的版本化消息桥、进程启动、数据目录分配和来源限制。WPF 外壳可以直接挂载浏览器控件；其他框架需编写宿主适配器。模块不依赖其他业务模块。当前 Windows 外壳载入一个固定模块，尚不是通用动态插件加载器。

## 开发与构建

使用 .NET SDK 9.0.300 或兼容的更新 SDK；目标运行时为 .NET 8。首次构建需要联网还原锁定版本的 NuGet 依赖。

```powershell
dotnet run --project tests/PackageAcquire.Tests/PackageAcquire.Tests.csproj -c Release
./tools/build.ps1
```

构建脚本生成完整 EXE 目录、完整发行 ZIP、单模块 ZIP 和文件 SHA-256 清单。依赖锁文件与代码一同保留。原始主视觉及生成说明来自相邻 `package-capture-design/assets/`。

浏览器开发预览需要 Node.js；这是调用真实 Worker 的本机开发宿主，不是产品 HTTP 服务。先构建 Worker，再启动：

```powershell
dotnet build modules/package-acquire/engine/PackageAcquire.Worker/PackageAcquire.Worker.csproj -c Release
node tools/dev-host.mjs
```

终端会输出临时的 `127.0.0.1` 地址。预览数据单独存入 `.test-data`，不与 EXE 工作区混用。`dotnet run --project tests/PackageAcquire.Tests -c Release -- --serve` 可启动本地样例站；其中安装包是人为构造的不可安装测试容器。

验证情况见 `VALIDATION.md`。本版本与 `package-capture-design` 中的模拟交互原型并存；设计文档描述的全部能力并未在本版实现。
