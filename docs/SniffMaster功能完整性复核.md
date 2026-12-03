> 历史开发核对记录。文中分析目录与旧版验收不随本次发布；公开版来源、构建方式和本轮验证以根目录 README / VALIDATION 及 WebKit构建说明为准。提取资源包未进入公开仓库。

# SniffMaster 功能完整性复核

后续更新：0.3.6 复用原 iOS WebKit 前端并接入协议通道；补入设备辅助缺项、设备事件监听、文件队列与请求 URL/方法改写。当前 116 项逐条状态以 [迁移核对清单](SniffMaster逐项迁移核对.csv) 为准，下文未完成段落为历史基线。0.3.5 已将下文第 1 项及第 2 项的主要脚本契约接入 Go/Goja 核心；详见 [网络模块 Go 同步进度](网络模块Go同步进度.md)。本文件其余内容保留为 0.3.4 的差异基线，不能据此把未完成项标成已同步。

复核日期：2026-10-10。目标版本：包迹网络模块 0.3.4-alpha.1。参照：用户提供的 20250716 Windows 样本，SHA-256 `73374b9da4e4df1e691580f92e9ae8623e4bec2cc5c00afe7d1c333a457b0ecf`。本次是源码、提取资源及既有动态证据的差异核对，没有增加采集能力，也没有重新执行真机操作。

结论：五条主要采集路径已由包迹实现并安排了对应操作流程，但没有复用原 Go 采集引擎，不能称为原软件功能完整迁移。62 项功能清单和 116 个 RPC 包装器也不代表 62 项或 116 项全部可用。已有测试证明特定链路可运行，不证明两款软件行为完全一致。

## 当前明确缺口

1. **采集过滤未完整同步。** 原程序是 `method[] + rule[] + ruleType`，支持多选方法、多 URL、通配符/正则。包迹采集器目前只读一个 `urlFilter` 和一个 `methodFilter`，界面还缺 HEAD、OPTIONS、TRACE、CONNECT 选项。已实现的高级组合筛选属于显示过滤，不能抵消这一缺口。原依据：`readable/729.ccbd8ae1.js:19170`；现实现：`engine/capture.py` 的 `allowed()`、`ui/index.html`。

2. **原代理脚本不能直接照用。** 样本生成的 `Sniffmaster/filter.js` 使用 `URL`、`Header` 多值数组、`Body`、`IsBase64Body`、`StatusCode` 以及 `filterUrl()`。包迹仅提供小写 `url/headers/body/status`，没有原二进制正文和多值头契约，未调用 `filterUrl()`；“保存/清空”没有覆盖原“恢复默认”。现脚本随任务启动加载，运行中启停/更新也未对应。原依据：样本生成的默认脚本、`readable/729.ccbd8ae1.js:20118`；现实现：`engine/capture.py`、`ui/enhancements.js`。同名回调函数不代表兼容。

3. **完整 WebKit / DevTools 未复用。** 当前是包迹自己的 Network、Console、DOM/CSS、源码和断点面板；原完整性能、内存等图形面板未接入。已提取原 iOS 检查器前端，共 1,162 个文件、12,015,636 字节，含 WebKit 版权与许可说明，可作为直接复用的组件接入；目前仅位于分析目录，不在运行模块。它仍需要设备协议和本地 WebSocket 桥接，复制静态目录不能算完成。原 Android 路径指向远端 Chromium DevTools，不能把这套 iOS WebKit 前端当作 Android 通用前端。依据：`extracted/frontend/dist/webkit_devtool/`、`readable/630.3fadac49.js`；现实现：`engine/inspector.py`、`ui/inspector-workbench.js`。

4. **TLS 适配覆盖和原接口还有差异。** 当前明确不支持通用 Rustls、无可用导出的静态 TLS 和应用自定义加密；部分适配器尚无可靠远端地址映射。`StopSslPin`、`StopFrontmostSslPin` 两个原保留接口未接入，原样本也未找到当前可见入口。提取的原 Hook 脚本可以读取和研究，但原样本的多库参数约定曾被隔离测试发现错误，不能把库名列表作为已支持结论。依据：原 `backend-resources/ssl-part-8.js`、`hook-contract-results.json`；现 `engine/tls_agent.js`。

5. **设备辅助操作不全。** 未对应接入：`LaunchApp`、`KillApp`、`HouseArrestCopyToPhone`、`HouseArrestRemove`、专用可访问沙盒 App 列表、`CrashReportCollect`、`CrashReportRemove`、`WirelessGetting`。目前已有 App 安装/卸载、Documents 读取、AFC 文件操作、崩溃报告单文件保存、无线开关等，不能把这些相邻能力合并算成原全部操作完成。原描述文件列表/安装/移除三项已有对应接口，应与尚缺功能分开。依据：`RPC接口清单.csv`；现 `engine/devices.py` 的 `READS/WRITES` 及分派、`ui/enhancements.js`。

6. **部分公共流程未同步。** 原独立截图目录浏览/改名/删除，监控/PCAP/截图三类目录分别设置，中英文切换，以及 `EnableIosInspector`、`StartAndroidHttpsListener` 额外保留接口未完整对应。当前统一工作空间和其他模块的相近功能不等于这些流程已接通。保留接口在原现行界面是否可达，需要与五条主要采集流程分开记账。

7. **诊断准备仍存在交互差异。** 当前首次需导入有效 CFNetwork 描述文件，之后可按内容哈希缓存复用并 USB 下发；原流程调用内置下载/安装。之前核对原下载地址返回普通网页，官方入口要求登录，尚未取得可直接随包复用的有效诊断描述文件。不能以原资源名称、网页响应或缓存空文件冒充安装成功。依据：`docs/SniffMaster流程对照.md`、`engine/capture_preparation.py`。

## 不应算作遗漏的差异

- 按用户要求去掉原首页宣传、原窗口、商业账号/激活/套餐流程，保留包迹自己的界面和模块结构。
- 保留包迹切换模块后继续采集、原件留存、每个工作空间独立 CA 和本地任务归档。原程序的离页停止、删除展示行同时销毁原记录、固定 CA 私钥不照搬。
- PCAP 扩展名与文件实际格式匹配，使用 `.pcapng`，不复刻原 `.pacp` 拼写。

## 可复用材料与当前限制

已取得：原前端与流程代码、Wails 方法包装器、WebKit 完整前端、内嵌部分 Frida 脚本、后端函数符号及调用线索。当前包迹没有调用原 SniffMaster.exe 采集后端。ZIP 中没有 Go/Wails 工程、独立引擎 DLL/SDK；未确认存在可供外部应用调用的完整采集 API。JS 包装器通过 `window.go` 进入原宿主，不是采集算法本身，不能单独复制后在包迹调用。

复用的优先顺序是：取得原 Go 工程或引擎 SDK 时直接适配包迹模块协议；现有可提取组件直接接入；对于只有编译后代码的部分，明确记录桥接或重实现的差异。先完成脚本与规则兼容、完整检查器，再补齐设备辅助操作。完成标准包括输入、默认值、操作顺序、实际数据、停止/异常行为和导出结果的对照，不以菜单、按钮、构建成功作为功能完成证明。

本次已纠正 `ui/coverage.json` 中采集过滤、脚本、检查器与设备辅助操作的笼统状态。没有新建发行目录或压缩包。
