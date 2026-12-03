# 本地模块协议 v1

一个模块目录包含 `module.json`、`runtime/`、`ui/`、依赖声明与许可文件，可包含独立的 `tools/` 目录。安装包获取保留原命名管道协议；手机、TG 与网络取证使用 `local-http-stdio-v1`。原生模块之间不互相导入业务代码，不共享账号、数据库、WebView 配置或服务进程。

宿主扫描 `modules/*/module.json` 中 `hostApi: 1`、`transport: local-http-stdio-v1` 的模块，并添加菜单。新增同协议模块只需交付完整目录。清单必须声明唯一 `moduleId`、`displayName`、`version` 和目录内的 `entry`。只安装可信模块；本地模块拥有当前用户的文件访问能力，此协议不是操作系统沙箱。

启动入口为控制台子进程，宿主隐藏窗口，重定向 stdin/stdout/stderr。宿主第一行写入 UTF-8 JSON：

```json
{"dataRoot":"D:/Workspace/modules/example.tool","token":"每次启动重新生成的至少32字符随机密钥"}
```

服务持有数据目录锁，只监听 `127.0.0.1` 的系统分配端口。准备完成后 stdout 输出一行：

```json
{"type":"ready","moduleId":"example.tool","hostApi":1,"origin":"http://127.0.0.1:随机端口"}
```

每个请求（含 UI、图片与导出）需要 `X-PackageTrace-Token`，仅宿主在精确来源的请求上注入；禁止把密钥放入 URL、日志或前端存储。服务核验 Host 与 Origin，拒绝跨域访问。stdout 保留给协议，诊断写 stderr。模块不得导航可信 UI 到远程网页或证据 HTML；外部浏览器必须使用独立、无桥接的运行区。

通用接口 `GET /api/module` 返回标识、本地目录、协议版本。业务接口放入模块命名空间。UI 只在 `/`、`/index.html` 与 hash 路由内导航。导出时 UI 发送 `chrome.webview.postMessage({type:'module.download',url})`，宿主核对精确本地来源与 `/api/` 前缀，用带密钥的 HTTP 流读取，并通过系统另存为对话框保存。采集的 HTML/SVG 默认沙箱化，不能获得业务脚本权限。

切换模块不结束进程；关闭宿主时关闭 stdin。服务收到 EOF 后停止任务、尽量封存已有内容并退出（宿主最长等待 18 秒）。异常退出后的任务必须显示中断，不得标成成功。长期任务进度持久化，原始证据与派生文件分开保存。模块数据始终在宿主分配的 dataRoot；用户主动指定的案件目录由对应模块负责记录与备份。

当前宿主适配器：`hosts/standalone-windows/LocalModuleView.cs`。嵌入其他桌面框架需实现相同启动、来源校验、请求鉴权、导出和退出流程。此版本不包含模块在线商店、自动更新或跨模块数据自动同步。

手机模块 0.5.0 的实时画面通过自身 `/api/mobile/mirror/{id}/stream` HTTP 流传输，控制与状态也在自身 API 内完成，沿用每次启动密钥。目标宿主的浏览器需支持 WebCodecs H.264 解码，并允许带鉴权头的持续 HTTP 响应；不可将流整体缓冲后再返回。迁移完整手机模块时一并保留 `tools/` 的 ADB、scrcpy 服务端、来源与许可文件；无需导入其他业务模块或新加专用宿主桥接。
