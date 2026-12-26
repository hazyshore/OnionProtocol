<p align="center">
  <img src="frontend/assets/onion.png" width="68" height="68" alt="">
</p>

<h1 align="center">洋葱协议</h1>

<p align="center">
  在 Windows 上整理恋活（Koikatsu）和恋活 Sunshine 的角色卡、服装卡、场景卡与 Mod。<br>
  导入前检查缺失依赖，确认后再补齐。整理好的卡片和依赖可以打成分享包。<br>
  也能管理 BepInEx 插件，处理普通压缩包、分卷和洋葱包。<br>
  <sub>项目维护者 · <a href="https://github.com/hazyshore">@hazyshore</a></sub>
</p>

<p align="center">
  <a href="#quick-start"><strong>快速开始</strong></a> ·
  <a href="#features">功能一览</a> ·
  <a href="#build">从源码构建</a> ·
  <a href="#v2">V2 迁移与下载</a> ·
  <a href="#license">许可</a>
</p>

<p align="center">
  <a href="#build"><img src="https://img.shields.io/badge/Windows-x64-2673A6" alt="Windows x64" height="20"></a>
  <a href="#quick-start"><img src="https://img.shields.io/badge/版本-V3%20Preview-426EA0" alt="V3 试用版" height="20"></a>
  <a href="#build"><img src="https://img.shields.io/badge/桌面端-Go%20%2B%20Wails-007D9C" alt="Go + Wails" height="20"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/许可-MITNC--1.1-666666" alt="MITNC-1.1" height="20"></a>
</p>

<p align="center">
  <a href="resources/readme/onionprotocol-v3-card-browser.png"><img src="resources/readme/onionprotocol-v3-card-browser.png" width="950" alt="洋葱协议 V3 卡片浏览器界面预览，左侧是功能导航和文件夹分类，右侧是卡片详情"></a>
  <br><sub>V3 卡片浏览器界面预览。添加卡片文件夹后，可在中间列表筛选和整理资源。</sub>
</p>

<a name="features"></a>

## 什么情况下值得用洋葱协议？

| 我想做什么 | 可以怎么做 |
| --- | --- |
| 卡片散在不同文件夹，怎么一起找？ | 在「卡片浏览器」添加多个目录，按游戏、卡片类型或标签筛选。要整理时，可预览批量改名、查重和导入游戏。 |
| 打开卡片发现缺 Mod，怎么查？ | 将卡片送到「Mod 缺失补全」，查看识别到的 GUID 和依赖。先从本地仓库补齐，需要时再查询云端候选。 |
| 同一个 Mod 存了几份，哪份该留？ | 在「Mod 仓库」按 GUID 或作者查找，比较版本与内容，确认后归档重复项。 |
| 想查看场景里的角色，或修改一张角色卡？ | 在「场景卡工具」查对象树并提取内嵌角色。在「角色卡编辑」核对字段差异，替换预览图或批量转换 KK/KKS 卡片。 |
| 分享给别人时，怎么把依赖带齐？ | 用「分享整理导入」找出卡片所需的 Mod，预览清单后按角色或分类导出。收到分享包后，可预览并导入游戏目录。 |
| 插件换版以后出了问题，怎么恢复？ | 「插件管理器」可预览安装、检查依赖和目标冲突，也可禁用、归档或恢复已有批次。 |
| 下载的压缩包有分卷，能一起解吗？ | 把任一分卷加入「解包 / 打包」。软件会查找同组文件，也支持用 7-Zip 打包及配置媒体素材池。 |

<a name="quick-start"></a>

## 快速开始

当前桌面客户端为 V3。可以在 Windows 上[从源码构建试用](#build)。需要旧版时，可下载 [V2.3.0](https://github.com/hazyshore/OnionProtocol/releases/tag/v2.3.0)。

1. **配置游戏目录。** 打开「软件设置」，选择 KK 或 KKS 的安装位置。软件会识别对应的 Mods、BepInEx 和卡片目录。
2. **添加卡片文件夹。** 打开「卡片浏览器」，添加已有的角色卡、服装卡或场景卡目录。可以同时浏览多个目录。
3. **检查后再导入。** 选中卡片，发送到「Mod 缺失补全」核对依赖，再按需导入游戏、编辑卡片或生成分享包。

如果只是解包，选择侧栏「场景卡工具」下方的「解包 / 打包」，拖入压缩包或分卷，确认输出位置后长按「开始解包」。

## 功能详解

### 卡片浏览器

卡片浏览器沿用 V2 的顶栏搜索、缩略图大小控件、左侧文件夹树、中间卡片网格和右侧详情。选一个目录后，程序递归查找 KK / KKS 角色卡、服装卡与场景卡。可按分类、直属或递归文件夹筛选，按名称、修改时间或大小排序。多选后可发送到已接入的编辑、分享或检查队列。

多个浏览根目录和顺序保存在 `%LOCALAPPDATA%\OnionProtocol\CardBrowser`。首次启动可读取 V2 浏览根目录、角色名、昵称、标签和标签分组。标签存储与 V2 共用。V3 的扫描快照仍写入独立索引文件，可读取早期 V3 快照。停止扫描或目录读取失败时会保留上一次完成的索引。

可预览并执行卡片导入、复制、移动、重命名与回收站删除。卡片可通过 Windows 文件剪贴板和原生拖放转交给资源管理器。目录变动会触发后台扫描，扫描沿用上次索引。右键菜单提供文件夹收藏、颜色标记、最近位置和新建同级目录。批量重命名支持模板编号、查找替换、前后缀及大小写，发现同名冲突会在预览前提示。游戏导入可选择先检查缺失 Mod。查重按文件大小和 SHA-256 分组，删除前会重新校验原件和副本。最近操作可撤销已校验的复制、移动或改名，并重试失败项。

### 角色预览

完整预览版包含独立 Unity 播放器和角色读取器。配置本机游戏目录后，从「卡片浏览器」打开角色卡即可预览，无需启动游戏。可切换背景、光照、动作和衣装，调整脸型和体型，或在「材质」面板编辑饰品与材质。编辑后建议另存新卡。

「插件 → Unity 插件」会扫描本机的插件和依赖。仅勾选可信文件，入口启动后仍需验证具体效果。部分插件需要完整的游戏、Maker 或 Studio 环境。详见[插件兼容说明](tools/unity_preview/CHAINLOADER.md)。

### 解包 / 打包

长按确认后，Go 后端通过 7-Zip 处理普通压缩包和分卷，并支持媒体封装及 Onion 包的密码和图片密钥。选取图片时计算 SHA-256。目录设置读取 V2 的输出目录与素材池，修改后保存在 V3 的 `archive.json`。

打包需要设置素材池。产物验证后直接写入输出目录，解包可保留拖入文件夹的相对层级或输出到源文件所在目录。遇到同名文件或目录时使用 V2 的 `_提取保留_N` 后缀。可以选择任一分卷开始解包，程序会查找同组分卷，并保留内层的恋活卡和 ZipMod。

V3 首次读取 V2 的密码、图片路径与压缩选项，后续用 Windows 当前用户账户保护 V3 保存的选项。密码本留空时，普通压缩包需要密码会弹窗，临时密码仅用于当前文件及其分卷和内层。删除源文件每次启动默认关闭，只有对应任务校验成功后才执行。检测到 WinRAR 时可尝试修复独立压缩包。修复件仍无法解包时保存在输出目录，无法生成修复件时保留原件副本。输出位置和源目录相同时原件留在原处。

### 角色卡编辑

Go 后端支持解析 KK / KKS 角色卡、校验字段差异、另存或备份后覆盖、替换外层预览图以及单张和批量转换。编辑队列可从卡片浏览器添加当前角色卡。批量转换分别记住 KK 和 KKS 的输出目录，可保留来源结构、选择是否复制已是目标类型的卡片，并写入 V2 兼容的 `conversion_record.csv`。

解析报告、坐标、捏脸字段和 KKEx 导出按 V2 格式对照。贴图支持大图缩放和拖动，带法线用途的贴图还能切换法线解码和光照预览。支持导出及改写允许替换的 MaterialEditor 和 KSOX 贴图。V3 编辑器目前限制单张卡片不超过 256 MiB，替换图不超过 16 MiB。

### Mod 仓库

Mod 仓库由 Go 和 Wails 实现，可直接使用 V2 配置中的仓库路径、SQLite 索引、缩略图缓存和归档历史。V2 的 `zipmod_index_dir` 优先于默认 `%LOCALAPPDATA%\OnionProtocol\cache`。V2 与 V3 使用同一索引，所以从任一版本清空索引均会影响另一版本。

V3 从工作目录、EXE 所在目录及其上级目录，以及 `%LOCALAPPDATA%\OnionProtocol` 查找 `OnionProtocol_config.json`。可以设置 `ONION_V2_CONFIG` 指向单独存放的 V2 配置文件。可在 V3「软件设置」覆盖四个 Mod 来源，V3 设置和识别出的整理规则写入 `%LOCALAPPDATA%\OnionProtocol\V3\mod-repository.json`。

支持全局索引、GUID 与名称搜索、预览、兼容性体检、重复项对比及归档、按作者整理、清单导出，以及未引用 Mod 的审核、归档和恢复。按作者整理可以导入未引用归档的保护规则，会把与目标目录内容完全相同的文件送入回收站。归档和恢复后会检查游戏进程，再清理配置中的 BepInEx 缓存，清理结果写入批次历史。

兼容性问题表支持按列排序、拖动调整列宽和右键打开 Mod 位置。重复项采用左右候选对比，显示 ChaList、内容指纹、深度分析结果和归档建议。深度分析使用 2 GiB 单 Unity 资源包上限，大包经临时文件分块传给 WebAssembly 解码器。卡片归档扫描可分别设置普通卡与场景卡的并发数，按块扫描附加数据，并从场景内嵌角色的 KKEx 读取依赖。V3 复用未变化的 V2 依赖缓存，并在同一数据库中保存 V3 解析结果。无法完整解析卡片依赖的范围标为「无法判断」。

### 分享整理导入

- 分享包支持按角色分组或集中分类。依赖从共用的全局 Mod 索引查找，支持 G 大整合基准和账本接收方排除。
- 导入支持 ZIP 和分类文件夹。确认预览后，可复制到自选文件夹或已配置的 KK/KKS 目录。已有文件会跳过。
- 仓库整理和下载目录整理从预览清单执行。整理默认复制。启用移动时，修复后的 ZIPMOD 和重新打包的 Mod 目录也会在通过内容校验后移除原件。下载目录的处理记录和断点日志存放在用户配置目录，输出目录保留整理报告。
- 离线对账按 V2 的持有人和仓库身份合并 `.opledger` 快照，支持按持有人展开差异，并预览和导出补齐项。

首次打开会读取 V2 的整理选项、近期目录和 G 大整合基准设置。之后的设置保存在 V3 配置中。分享包元数据、整理清单和 SQLite 账本使用 V2 可读取的格式。

### Mod 缺失补全

支持选择或拖入卡片与文件夹，也可从已配置的 KK/KKS 角色卡、服装卡和场景卡目录批量加入。V2/V3 共用 SQLite Mod 索引和卡片解析缓存，沿用 V2 的 GUID、迁移别名、同 GUID 多版本的分类与槽位判定，以及 MaterialEditor Shader 提供者识别。

本地补齐按全部或选中行处理。场景本体的 Mod 写入 `ForStudioScenesLoading`，内嵌角色、普通卡片和 Shader 提供者写入 `ForCharactersLoading`。按作者分组，同名文件跳过。缺失 GUID 清单使用 V2 的 JSON 格式。

云端查询使用 V2 的 GUID、分类、槽位和 Shader 协议。可为一条依赖勾选多个候选，最多同时下载三个文件。确认框显示目标目录、文件数和预计大小。下载时显示进度，并校验 SHA256、GUID 或 Shader。文件按 V2 顺序落到游戏 Mods、外部仓库或卡片所在目录。能识别到索引来源时会更新共用索引。云端配置默认沿用 V2 设置，也可在 V3 软件设置中修改。

### Mod 升级

KK/KKS 更新目标沿用 V2 路径，也可在 V3 软件设置中选择游戏安装目录。Go 后端读取并校验发布的更新索引，镜像不可用时读取 KKManager 官方清单。支持配置自定义更新源以及选择官方或 BetterRepack 下载节点。

检查后可查看 Modpack 和文件差异，逐项选择要下载或备份的文件。升级会先校验整包所选文件，再写入游戏目录。覆盖或移出的文件会保存在游戏目录下的 `OnionProtocol_Backups/ModUpdates`。更新记录可恢复备份、继续提交已校验的文件或清理指定批次。更新完成后刷新对应游戏的共用 Mod 索引。

支持通过 MonoTorrent 获取所选 Torrent 文件，传输失败时回退直连。aria2 使用和 V2 相同的下载缓存路径，可继续已有下载。Unity 文件的 SB3U 校验沿用 V2 算法。V3 支持沿用 MEGAcmd 安装和 V2 保存在 Windows 凭据管理器中的账号密码。更新源支持本地目录、ZIP、7z、RAR、HTTP(S)、FTP、对象存储及 MEGA。

升级成功后自动复查。可重试失败或未提交的文件，也可从历史记录继续已校验的批次。历史页会按 V2 设置保留下载暂存，超期后清理暂存文件，正式备份由用户从批次中清理。

### 插件管理器

沿用 V2 的 KK/KKS 游戏与 BepInEx 路径。启动后会在后台扫描已配置的游戏，并通过 PluginMetadataHost 静态读取 DLL 元数据。本地列表显示硬依赖、软依赖、依赖库和最近的加载日志。支持启停、归档、批次恢复，以及 DLL、ZIP、7z 和 RAR 安装预览。操作记录保存在游戏目录的 `OnionProtocol_Backups/Plugins`。

云端库复用 V2 已验签的索引、插件包缓存和安装记录。可以查看推荐环境、选择历史版本、升级、降级、重装或恢复上一次版本。切换保留入口插件的启用状态，并检查依赖、目标冲突和 SHA-256。

卡片浏览器可把卡片送入插件依赖队列。结果区分 PluginListTool 记录的明确依赖与 KKEx 推测依赖，并可导出明确且缺失的 GUID。插件上传会扫描目录并识别 DLL 的目标游戏。用户确认后才提交审核包，结果中可复制审核编号。设备签名登录复用 V2 的 Windows 受保护身份文件。

### 场景卡工具

可选择文件或从卡片浏览器发送场景卡。拖入有效的 KK/KKS Studio 场景卡会自动分析。Go 后台分析沿用 V2 的中文报告和 JSON 字段，包括完整对象树、地图和环境设置、相机、灯光、音频、插件数据以及 Timeline 判定。

可直接提取内嵌角色，沿用 V2 已保存的提取目录，也会记住在 V3 选择的目录。提取保留原有 PNG 和角色数据，同名文件自动追加编号。导出 JSON 前会自动分析尚未分析的场景卡。

### 运行日志

汇集启动环境、目录变更和各模块的任务进度、结果与错误。日志区可选择和复制文本，搜索框按回车循环定位。可从任务进度窗口打开运行日志。

日志在本次会话内一直保留，清理后继续接收新记录。新记录到达时，日志区按 V2 的规则跟随末尾。搜索会保留输入焦点，检索到末尾后从首行继续。Windows 保存对话框导出打开对话框时的日志快照，文件为 UTF-8 文本。日志中的凭据和网络地址查询参数会被隐藏。

### 软件设置

软件设置首次读取 V2 配置。游戏根目录通过 V2 的安装结构校验后会推导 Mods、BepInEx 和卡片目录。任务目录与解包 / 打包共用配置，工具路径也供对应模块读取。Mod 索引目录保存后即可切换，旧索引保留在原目录。卡片缓存沿用 V2 的目录规则，扫描并发从下一次扫描起使用。

云端配置在编辑完成时自动保存。会员状态查询沿用 V2 的常见错误分类和重试规则。V3 保存的会员 Key 由当前 Windows 用户的 DPAPI 保护。界面语言重启后应用于主导航及功能页。安装包运行时读取已嵌入的界面字典。

在「软件设置 → 存储空间」可查看应用数据占用，勾选「包含卡片、Mod 和插件」可同时统计已配置的游戏资源。清理前可核对文件数与预计释放量。失效卡片缓存自动清理默认关闭，含标签的共享数据库只统计占用。

### 关于

关于页、软件设置和归档任务共用 WinRAR、7-Zip 检测结果。7-Zip 优先读取命令行版本，WinRAR 使用 Windows 文件版本资源。手动工具版本偏旧时，可暂用检测到的合适版本。赞助、领取、开发者主页和 QQ 群链接会在系统浏览器打开。

V3 更新源独立配置在 `%LOCALAPPDATA%\OnionProtocol\V3\update-check.json` 中。`manifest_url` 填写 V3 发布使用的 HTTPS 清单，`fallback_urls` 可提供备用源。默认在启动时静默检查，有新版时提示窗口标题栏。手动检查会显示结果弹窗。可用 `auto_check: false` 仅保留手动检查，或用 `enabled: false` 关闭检查。忽略非必要版本后，标题栏停止提醒该版本，手动检查仍会显示详情。

开发构建显示 `3.0.0-dev`。发布脚本通过 Go 链接参数设置 `onionprotocol-desktop/internal/desktop` 包中的版本、通道、日期和默认更新源。

<a name="build"></a>

## 从源码构建

需要 Go 1.24.6 或更新版本，以及 Microsoft Edge WebView2 Runtime。网页文件随程序编译进 EXE。

```powershell
$env:CGO_ENABLED = '0'
go test -tags production . ./internal/... ./frontend
go build -tags production -trimpath -ldflags '-s -w -H windowsgui' -o .\dist\onionprotocol-v3-native\OnionProtocol.V3.exe .
```

双击 `dist/onionprotocol-v3-native/OnionProtocol.V3.exe` 启动。默认进入「卡片浏览器」。可以用 `-folder 'D:\卡片仓库'` 在启动时打开指定卡片目录。此命令仅编译桌面程序，完整预览版还需下方的构建步骤。

### 仓库目录

| 目录或文件 | 内容 |
| --- | --- |
| `main.go`、`go.mod` | V3 入口和 Go 模块 |
| `frontend/` | V3 页面、样式和嵌入资源 |
| `internal/desktop/` | V3 桌面后端和测试 |
| `locales/`、`resources/` | 本地化目录和共享资源 |
| `installer/` | V3 的 Inno Setup 安装配置 |
| `tools/unity_preview/` | Unity 工程、角色读取器、离线测试及打包脚本 |
| `tools/monotorrent_host/`、`tools/plugin_metadata_host/` | 下载与插件元数据读取工具源码 |
| `bot/` | 机器人及 OCR 服务 |

### 构建 Windows x64 完整预览版

在 Windows 上使用 PowerShell 7，准备 Go、.NET 8 SDK、Inno Setup 6、Python 3.12 x64、Node.js 和 Unity 2022.3.22f1（Windows Mono）。以下命令在仓库根目录运行。将 `-NodeLicense` 指向与所用 Node.js 二进制文件同版本的完整 LICENSE。Pre 2 验证使用 Node.js 24.16.0。

```powershell
python -m pip install -r tools/unity_preview/character_core/requirements.txt
go install github.com/tc-hib/go-winres@v0.3.3
$bin = go env GOBIN
if (!$bin) { $bin = Join-Path (go env GOPATH) 'bin' }
.\tools\unity_preview\build-core-release.ps1 -Batch pre2 -PreviewNumber 2 -Editor 'C:\Program Files\Unity\Hub\Editor\2022.3.22f1\Editor\Unity.exe' -NodeLicense 'C:\tools\node\LICENSE' -GoWinRes (Join-Path $bin 'go-winres.exe')
```

安装包、免安装 ZIP 和 SHA-256 校验文件输出到 `build/pre2-release/`。每次重建请换用新的 `-Batch` 名称。可通过 `-Aria2Archive` 指定固定版本的本地归档。脚本只在本地构建，不上传文件。游戏资源、角色卡和用户安装的插件不随包分发。

以下检查无需启动游戏。

```powershell
node --test tools/model-*.test.mjs
python -m unittest discover -s tools/unity_preview/offline -p 'test_*.py'
python -m unittest discover -s tools/unity_preview -p 'test_motion_reader.py'
```

### 本地发行构建

构建 V3 安装包需准备本地 `tools/` 工具链，并安装 Go、.NET 8 SDK 和 Inno Setup。`tools/build_v3_release.ps1` 会编译桌面客户端和两个 .NET 工具，准备 7-Zip 和 aria2，再通过 `installer/OnionProtocol.V3.iss` 生成安装包。aria2 固定使用上游 Windows x64 归档并校验 SHA-256，可用 `-Aria2Archive` 指定已下载的归档。V3 有独立安装目录和卸载项，可和 V2 同时安装。

```powershell
.\tools\build_v3_release.ps1 -Version 3.0.0 -Channel alpha -DownloadUrl 'https://example.org/updates/OnionProtocol.V3.Setup-3.0.0-alpha.exe'
```

Alpha 和 Stable 构建默认读取洋葱协议更新站点下独立的 `updates/latest-v3-alpha.json` 或 `updates/latest-v3-stable.json`。脚本生成对应文件，写入安装包 SHA-256 和下载地址。使用自定义发布站点时传入 `-ManifestUrl`。生成的清单和安装包由发布流程上传到指定位置。

Unity 解码器已随 Go 构建嵌入。修改解码器时，在 `internal/desktop/modassets` 运行 `npm ci` 和 `npm run build` 重新生成 `frontend/vendor/modthumb/`。

便携版的组件放在 EXE 同级的 `tools` 目录。`tools/monotorrent_host` 项目输出的 Windows x64 MonoTorrent Host 放入 `tools/monotorrent`。aria2 和 7-Zip 分别从 `tools/aria2` 和 `tools/7zip` 加载。MEGAcmd 可放入 `tools/megacmd`，也可沿用已安装或 V2 中配置的组件路径。`tools/plugin_metadata_host` 项目输出的插件元数据解析器放入 `tools/plugin_metadata`。

<a name="v2"></a>

## V2 迁移与下载

V2 Python + PySide6 客户端及其主题、安装脚本和旧官网已单独归档。旧源码可从 Git 历史查看，[V2.3.0 发布页](https://github.com/hazyshore/OnionProtocol/releases/tag/v2.3.0)提供旧版安装包。

V2 和 V3 可以并存。V3 可迁移旧版的游戏路径、卡片目录、标签和解包配置，并复用 Mod 仓库索引。配置放在其他位置时，可用 `ONION_V2_CONFIG` 指定旧版的 `OnionProtocol_config.json`。两代共用索引时，从任一版本清空索引都会影响另一版本。

<a name="license"></a>

## 许可

洋葱协议桌面客户端的原创代码和文档采用 [MIT + No Capture（MITNC-1.1）](LICENSE) 许可，属于**源码公开（source-available）**项目。许可证第 2 节根据 AI 模型训练、研究限制和访问权限等方面的行为界定排除对象，并列明例外和权利恢复条件。

此前按 MITNC-1.0 或 AFL 3.0 发布的版本仍适用发布时随附的许可证。

机器人包及其他带独立许可声明的组件按各自的许可分发。第三方许可和归属声明见 `third_party/`、`resources/licenses/` 和 `frontend/vendor/`。WinRAR 在安装到本机后可通过软件设置指定。
