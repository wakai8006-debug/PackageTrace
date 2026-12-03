# package.acquire 接入契约 v1（alpha）

宿主把 `package-acquire` 目录作为完整业务模块挂载。读取 module.json，核对 moduleId、hostApi、moduleApi、平台与版本。当前仅 Windows x64；外壳替换不意味着运行端可以在 Linux 或纯前端直接运行。

启动 `runtime/PackageAcquire.Worker.exe --pipe <随机名称> --data <模块独占绝对目录>`；使用当前 Windows 用户的 Named Pipe 连接。也提供 `--stdio --data ...` 用于 CLI 集成与测试。UTF-8，每行一个 JSON；命令不超过 65536 字符。仅一个连接，每条命令一条响应；后台任务不阻塞命令处理，进度通过轮询读取。

```json
{"apiVersion":1,"requestId":"request-uuid","type":"tasks.create","payload":{"url":"https://example.invalid/download","platform":"all","mode":"acquire","commandId":"command-uuid"}}
```

`requestId` 对应单次响应；`commandId` 用于创建任务幂等。平台为 `all/android/ios`，模式为 `acquire/inspect`。重复命令返回旧任务，不重启请求；重新获取应使用新的 commandId。

0.3.0 的 `tasks.create` 支持可选 `browserFallback`，默认 false。只有具备原生浏览器调度器的桌面宿主可以设为 true；inspect 模式忽略该选项。静态解析无入口时分支进入 browser_queued，整体状态仍为 running，原始入口只保留在本次 Worker 内存。

| type | payload | result |
|---|---|---|
| health | 无 | 版本、能力、限制、数据位置 |
| tasks.list | 无 | 最近 100 条任务 |
| tasks.get | taskId | 一个任务 |
| tasks.create | url, platform, mode, commandId | 新任务或幂等旧任务 |
| tasks.choose | taskId, platform, candidateId | 已继续的任务 |
| tasks.cancel | taskId | 已请求取消的任务 |
| reports.export | taskId | 本机报告 path |
| artifacts.locate | taskId, platform | 本机包文件 path |
| browser.open（桌面宿主） | url 可空, platform=android/ios/desktop | opened=true |
| browser.import（仅原生组件） | fileId, pageUrl, downloadUrl, trail | 新归档任务或幂等旧任务 |
| browser.next（仅原生调度器） | 无 | taskId, platform, url, attemptId 或 null |
| browser.finish（仅原生调度器） | taskId, platform, attemptId, reason | 原任务最新快照 |

```json
{"requestId":"request-uuid","ok":true,"result":{}}
```

```json
{"requestId":"request-uuid","ok":false,"error":{"code":"invalid_url","message":"可展示的错误说明"}}
```

总体状态为 running、awaiting_user、completed、partial、failed、cancelled 或 interrupted。分支保留 needs_browser、web_clip、platform_mismatch、too_large 等具体原因。`completed` 仅表示保存且包结构/元数据可读。候选地址并不保证是包文件。分支 Evidence 数组记录请求、响应、重定向、清单、候选和最终哈希；原始参数不存入快照。

本模块 UI 默认通过 `window.chrome.webview.postMessage` 发送同格式命令，宿主通过 WebMessageAsJson 接收，用 PostWebMessageAsJson 返回。迁移到其他壳需适配此入口或提供等价消息桥，并隐藏外层 `.rail` 等宿主布局。不得给任意网站开放桥；仅信任本地模块 UI 来源，阻止外部导航/新窗口/浏览器下载/权限请求。UI 命令应采用白名单。对文件定位，宿主只能打开 Worker 返回的既有文件所在目录，不执行包文件。

生产外壳不用 localhost HTTP 端口。关闭连接后 Worker 取消未完成任务并退出；宿主应给予最多 10 秒结束窗口后处理自己的子进程。不要强杀其他模块、浏览器或用户进程。相同数据目录启动第二个 Worker 会失败；不同工作区应分配不同目录。

## 内置浏览器接入

`desktop/PackageAcquire.Browser.Wpf.dll` 提供 `PackageAcquire.Browser.BrowserWorkspace`，目标 .NET 8 WPF / WebView2。宿主通过 `Configure(dataRoot, execute)` 提供同一模块数据根与串行化 Worker 命令委托，通过 `OpenAsync(url, platform)` 打开页面，处理 `WorkspaceRequested` 和 `TaskCreated` 事件切回业务 UI。UI 接收 `{event:"browser.taskCreated",taskId:"..."}` 后读取任务。宿主只负责布局与桥接，网页、UA、候选和下载规则位于模块目录。

外部网页必须使用独立于受信任 UI 的 WebView2 和数据目录，禁用宿主对象及 WebMessage，拒绝权限和外部协议执行。`browser.open` 只允许本地受信任 UI 调用；`browser.import` 不在页面消息白名单中，只由原生控件委托调用。远程网页不应能触发文件定位、引擎命令或操作本机文件。TLS 由浏览器正常校验。

原生组件把浏览器下载存为 `<dataRoot>/browser-inbox/<32位小写GUID>.part`。`browser.import` 只接收 fileId，不接受磁盘路径；Worker 检查命名、临时目录/文件重解析点和大小，检查真实 APK/IPA 结构后入库。返回任务即交接临时文件所有权给 Worker；重复 fileId 返回同一任务。`trail` 为最多 80 条 `{url,method,status}` 观察记录，持久化前隐藏查询参数。浏览器下载未完成前不创建任务，退出不恢复下载。

普通 HTTP UI 开发预览没有原生浏览器能力，必须明确提示需要 EXE，不能伪造浏览器成功响应。WPF 控件不是通用 iframe，也不支持在纯网页中直接加载 DLL。

自动浏览由模块控件 `RunAutomaticAsync(AutomaticJob, CancellationToken)` 实现；宿主串行领取 browser.next，再提交 browser.finish。正在领取的分支为 browser_running，重启后标为 interrupted，不重复点击历史页面。browser.import 可以附带 taskId / platform / attemptId，把检查结果写回原任务；过期 attempt 或已取消任务拒绝入库。BrowserFileId 用于同一交接的幂等，不能重用为另一次下载。自动浏览相关命令不对远程网页开放。取消原任务时停止相应浏览器操作并丢弃迟到的下载，已完成兄弟分支保留。

接口暂为 alpha：后续新增能力保持 type 命名与版本化约束，破坏性升级提升 moduleApi/hostApi，并提供显式数据迁移。其他分析模块只能经未来显式协议接收本模块的导出产物，不应写入本模块数据库或对象目录。

0.3.1 的手机浏览器配置包含 UA、设备视口和触控模拟；不等同于真实 Android/iOS 系统。`browser.finish` 继续使用原接口，新增 no_entry / no_download / manifest_timeout / download_timeout / viewport_error 等原因，写入分支消息及 browser_result 来源记录；过期或已结束的 attempt 不覆盖现有结果。
