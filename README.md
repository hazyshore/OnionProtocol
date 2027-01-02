<p align="center">
  <img src="frontend/assets/onion.png" width="68" height="68" alt="">
</p>

<h1 align="center">洋葱协议 · 恋活一站式工具箱</h1>

<p align="center"><strong>OnionProtocol</strong> · All-in-One Koikatsu Toolkit for Windows</p>

<p align="center">
  <strong>简体中文</strong> · <a href="README.en-US.md">English</a> · <a href="README.ja-JP.md">日本語</a> · <a href="README.ko-KR.md">한국어</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ru-RU.md">Русский</a>
</p>

<p align="center">
  为恋活（KK / Koikatsu）和恋活Sunshine（KKS / Koikatsu Sunshine）提供角色卡管理、人物卡编辑和 Mod 缺失补全。<br>
  可以在导入前批量检查缺失的 ZipMod，也能用独立 3D 预览换装、调整材质和播放 MMD 动作。<br>
  <sub>项目维护者 · <a href="https://github.com/hazyshore">@hazyshore</a></sub>
</p>

<p align="center">
  <strong><a href="https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.5">V3.0.0-pre.5 预览版</a></strong> ·
  <a href="https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.5/OnionProtocol.V3.Setup-3.0.0-pre.5.exe">安装版 EXE</a> ·
  <a href="https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.5/OnionProtocol.V3.0.0-pre.5-win-x64.zip">免安装 ZIP</a> ·
  <a href="https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.5/SHA256SUMS.txt">SHA-256</a><br>
  <a href="https://github.com/hazyshore/OnionProtocol/releases/tag/v2.3.0">V2.3.0 稳定版</a> ·
  <a href="https://github.com/hazyshore/OnionProtocol/releases">全部版本与更新记录</a>
</p>

<p align="center">
  <a href="#quick-start"><strong>快速开始</strong></a> ·
  <a href="#features">功能与教程</a> ·
  <a href="guides/faq.md">常见问题</a> ·
  <a href="guides/compare.md">工具对比</a> ·
  <a href="#build">从源码构建</a> ·
  <a href="https://github.com/hazyshore/OnionProtocol/issues/new/choose">问题反馈</a>
</p>

<p align="center">
  <a href="#build"><img src="https://img.shields.io/badge/Windows-x64-2673A6" alt="Windows x64" height="20"></a>
  <a href="#quick-start"><img src="https://img.shields.io/badge/版本-V3%20Preview-426EA0" alt="V3 试用版" height="20"></a>
  <a href="#build"><img src="https://img.shields.io/badge/桌面端-Go%20%2B%20Wails-007D9C" alt="Go + Wails" height="20"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/许可-MITNC--1.1-666666" alt="MITNC-1.1" height="20"></a>
</p>

<p align="center">
  <a href="https://github.com/hazyshore/OnionProtocol/actions/workflows/tests.yml"><img src="https://github.com/hazyshore/OnionProtocol/actions/workflows/tests.yml/badge.svg?branch=main" alt="自动测试"></a>
  <a href="https://github.com/hazyshore/OnionProtocol/actions/workflows/windows-build.yml"><img src="https://github.com/hazyshore/OnionProtocol/actions/workflows/windows-build.yml/badge.svg?branch=main" alt="Windows x64 构建"></a>
  <a href="https://github.com/hazyshore/OnionProtocol/actions/workflows/security.yml"><img src="https://github.com/hazyshore/OnionProtocol/actions/workflows/security.yml/badge.svg?branch=main" alt="密钥与依赖检查"></a>
</p>

<p align="center">
  <a href="resources/readme/onionprotocol-v3-card-browser.png?raw=true"><img src="resources/readme/onionprotocol-v3-card-browser.png" width="950" alt="卡片浏览器按修改时间排列角色卡，左侧列出 KK、KKS 分类和文件夹，顶部可搜索、筛选和调整缩略图大小"></a>
  <br><strong>卡片浏览器</strong> · 按游戏、文件夹或标签缩小范围，用缩略图挑选卡片，再将选中的卡片导入游戏。
</p>

## 界面速览

从卡片浏览器打开一张角色卡，就能检查它用到了哪些 Mod。装有完整预览组件时，还可以直接试穿衣装、调整材质，无需启动游戏。点击截图可查看原图。

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="resources/readme/onionprotocol-v3-card-details.png?raw=true"><img src="resources/readme/onionprotocol-v3-card-details.png" alt="角色卡详情，右侧列出 5 项所需 Mod，其中 4 项已安装、1 项 GUID 重复"></a>
      <br><strong>卡片详情 · 核对依赖</strong><br>
      打开卡面大图，在「所需 MOD」里查看安装状态。遇到重复 GUID，点开对应条目就能比较候选文件。
    </td>
    <td width="50%" valign="top">
      <a href="resources/readme/onionprotocol-v3-mod-library.png?raw=true"><img src="resources/readme/onionprotocol-v3-mod-library.png" alt="Mod 仓库的全局索引、启用状态筛选和右侧文件详情"></a>
      <br><strong>Mod 仓库 · 找到对应文件</strong><br>
      用 GUID、名称或作者搜索本地 Mod。选中一项，就能核对来源、版本和路径，也能直接启用或禁用。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="resources/readme/onionprotocol-v3-outfit-preview.png?raw=true"><img src="resources/readme/onionprotocol-v3-outfit-preview.png" alt="换装面板选中室外鞋，从本机 Mod 搜索鞋款并在角色模型上试穿"></a>
      <br><strong>换装 · 单独试穿一件</strong><br>
      只想换双鞋？在「编辑搭配」里选中「室外鞋」，从本机 Mod 挑一双试穿。满意后可以导出服装卡。
    </td>
    <td width="50%" valign="top">
      <a href="resources/readme/onionprotocol-v3-material-editor.png?raw=true"><img src="resources/readme/onionprotocol-v3-material-editor.png" alt="角色头饰以橙色轮廓高亮，右侧显示材质层级、主色和主贴图设置"></a>
      <br><strong>饰品与材质 · 对比修改效果</strong><br>
      在层级里选中头饰，模型会高亮对应部位。调整主色或替换贴图后，点击「对比原材质」查看变化。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="resources/readme/onionprotocol-v3-card-editor.png?raw=true"><img src="resources/readme/onionprotocol-v3-card-editor.png" alt="角色卡编辑器显示基本资料、角色设定、卡面缩略图和写回差异预览入口"></a>
      <br><strong>角色卡编辑 · 保存前核对改动</strong><br>
      修改昵称、性格或角色设定后，先点「预览写回差异」核对变更，再选「另存为新卡」保留原件。
    </td>
    <td width="50%" valign="top">
      <a href="resources/readme/onionprotocol-v3-scene-characters.png?raw=true"><img src="resources/readme/onionprotocol-v3-scene-characters.png" alt="场景卡工具左侧显示场景预览，右侧列出 3 个内嵌角色和提取选项"></a>
      <br><strong>场景卡工具 · 提取内嵌角色</strong><br>
      打开 Studio 场景卡，在「内嵌角色」里逐个查看卡面和 Mod 线索。可以勾选需要的角色，也可以一次提取全部。
    </td>
  </tr>
</table>

<sub>截图中的卡片、场景和 Mod 仅作功能演示，不随软件分发。</sub>

<a name="features"></a>

## 恋活工具箱能做什么？

| 我想做什么 | 可以怎么做 |
| --- | --- |
| 想改分辨率、启动工作室，或查哪个插件占用了快捷键？ | 打开「游戏启动台」，选择 KK 或 KKS，在「启动与设置」调整画面，或在「游戏快捷键」点击键盘查看绑定。 |
| [卡片散在不同文件夹，怎么一起找？](guides/card-manager.md) | 在「卡片浏览器」添加多个目录，按游戏、卡片类型或标签筛选。要整理时，可预览批量改名、查重和导入游戏。 |
| [如何不启动游戏就预览角色和试穿衣装？](guides/3d-preview.md) | 在完整预览版中配置游戏目录，从「卡片浏览器」打开角色卡，就能切换衣装、动作和光照，无需启动游戏。 |
| [恋活人物卡缺 Mod，怎么查？](guides/missing-mods.md) | 在「Mod 缺失补全」中检查卡片，区分已安装、仓库可补和仍然缺失的依赖。 |
| [很多卡都缺 Mod，怎么批量补齐？](guides/batch-mods.md) | 添加文件夹，按 Mod 汇总结果，优先从本地仓库补齐。云端补全需要会员 Key，受收录范围和额度限制。 |
| [怎么整理重复和未使用的 Mod？](guides/mod-cleanup.md) | 在「Mod 仓库」按 GUID 或作者查找，比较版本与内容，确认后归档重复项。 |
| [如何从 Studio 场景卡提取人物？](guides/scene-extraction.md) | 在「场景卡工具」查看内嵌角色，选中需要的角色单独保存，再检查依赖。 |
| [如何在 KK 和 KKS 之间转换角色卡？](guides/card-conversion.md) | 在「角色卡编辑」转换单张卡片，或从编辑队列批量转换并核对结果。 |
| 分享给别人时，怎么把依赖带齐？ | 用「分享整理导入」找出卡片所需的 Mod，预览清单后按角色或分类导出。收到分享包后，可预览并导入游戏目录。 |
| 插件换版以后出了问题，怎么恢复？ | 「插件管理器」可预览安装、检查依赖和目标冲突，也可禁用、归档或恢复已有批次。 |
| 下载的压缩包有分卷，能一起解吗？ | 把任一分卷加入「解包 / 打包」。软件会查找同组文件，也支持用 7-Zip 打包及配置媒体素材池。 |
| 移动卡片文件夹后，怎么清理旧预览图？ | 在「软件设置 → 存储空间」查看失效卡片缓存，核对文件数和预计释放的空间后再清理。 |

<a name="quick-start"></a>

## 快速开始

**第一次使用 V3**，从 [预览版发布页](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.5) 选择安装版 EXE 或免安装 ZIP。使用 ZIP 时请完整解压到新文件夹，再运行 `OnionProtocol.V3.exe`。保留同目录的 `tools` 和 `unity-preview`。两个版本共用本机 V3 设置和数据。

需要 Windows x64 和 Microsoft Edge WebView2 Runtime。Pre.5 未签名，下载后可对照 [SHA-256 清单](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.5/SHA256SUMS.txt) 核验文件。软件不附带游戏、卡片、Mod 或游戏插件。3D 预览需要本机游戏资源。

本文同时介绍主分支的开发功能，界面可能与发布版不同。想运行源码请参阅[构建步骤](#build)。

1. **配置游戏目录。** 打开「游戏启动台」或「软件设置」。未配置时会自动检查注册表和常用安装位置，找到游戏后点「使用此目录」。也可手动选择安装位置，软件会识别对应的 Mods、BepInEx 和卡片目录。
2. **添加卡片文件夹。** 打开「卡片浏览器」，添加已有的角色卡、服装卡或场景卡目录。可以同时浏览多个目录。
3. **检查后再导入。** 选中卡片，发送到「Mod 缺失补全」核对依赖，再按需导入游戏、编辑卡片或生成分享包。

如果只是解包，选择侧栏「场景卡工具」下方的「解包 / 打包」，拖入压缩包或分卷，确认输出位置后长按「开始解包」。

## 功能详解

### 游戏启动台

如果没有找到整合包，可以用「深度搜索」查找本地固定磁盘里的主程序，搜索过程中可以停止或直接选择已找到的目录。搜索会跳过常见系统目录、链接和已识别的游戏资源树。多个安装目录会分别列出，已有效配置的版本不参与替换。只有主程序、UserData、abdata、BepInEx 和 mods 都通过检查后才能采用该目录。

横幅优先读取 KK 的 `UserData/LauncherEN/LauncherBG.png` 或 KKS 的 `DefaultData/bg/bg_ks_01.png`，图片不可用时保留手柄图标。右下角可暂停动效，系统启用减少动态效果时横幅保持静止。

选择已在「软件设置」中配置的 KK 或 KKS，可启动主游戏、工作室、原启动器和已安装的 VR 程序。分辨率、全屏、画质和显示器保存在 `UserData/setup.xml`。修改后可以单独保存，也可点「保存并启动游戏」或「保存并启动工作室」。

启动按钮下方可打开本机的游戏、工作室、VR 和 VR 剧场手册。启动台会在 `manual`、`manual_s`、`manual_v` 和 `manual_vt` 中查找 HTML 文件，优先使用与界面语言匹配的版本。

「启动选项」按当前安装显示禁用成人内容、控制台、实验模式、RimRemover、自动保存和后处理效果。切换后立即保存，下次启动生效，不会提交未保存的显示设置。实验模式只切换实验性更新标记，不移动已有 Mod。插件开关复用插件管理器的启停和恢复记录，后处理效果会同步切换已安装的 PostProcessingRuntime。请先关闭游戏、工作室和原启动器，再点「重新读取」。

首页可打开游戏目录、用户数据、男女角色卡、服装卡、场景、截图、Mods 和插件目录。目录不存在时对应按钮不可用。点击检查摘要进入「环境诊断」，查看主程序文件版本、BepInEx、Sideloader、插件依赖、显示配置和磁盘可用空间。低于 5 GiB 时提醒，仍可启动游戏。Mod 文件数、大小、重复和异常情况取自当前目录最近一次索引。没有索引时可前往「Mod 仓库」建立索引。

「环境诊断」读取当前安装目录内最近更新的非空 `BepInEx/LogOutput.log` 或 `output_log.txt`（含启动程序对应的 `*_Data` 子目录），分析末尾最多 2 MiB。相同消息合并计数，优先显示错误，最多列出 100 条不同消息。日志按文本特征匹配，需结合插件信息核实原因。

「启动方案」提供日常游玩、捏人、工作室创作、轻量和故障排查预设。可将当前显示草稿和已识别的控制台、RimRemover、自动保存、后处理开关另存为自定义方案，也可以复制、删除或通过 JSON 导入导出。KK 和 KKS 分开保存。应用前先核对变化，切换后可在同一游戏目录选择「恢复上一次配置」。方案不会改动成人内容过滤、实验更新、其他插件或 ZipMod 文件。

「游戏快捷键」读取 `BepInEx/config` 下标有 `KeyboardShortcut` 或 `KeyCode` 的 CFG 配置项。点击键帽查看用到该键的功能，或在列表中按插件、功能和组合键搜索。编辑时可直接录制，也可手选、解除绑定或恢复配置中声明的默认键。单键配置不接受组合键。游戏内写死的按键和插件自定义格式不在扫描范围内。

橙色叹号表示多个功能使用相同组合，左右修饰键分开统计。不同场景的功能可能互不影响，可点击冲突组核对。关闭对应游戏、工作室和原启动器后再保存。每次修改前会在游戏目录的 `OnionProtocol_Backups/Launcher` 下按时间备份原文件，点「打开备份」即可查看。

### 卡片浏览器

选择文件夹后，卡片浏览器会递归查找 KK / KKS 角色卡、服装卡与场景卡。用顶栏搜索角色名、昵称、文件名或标签，拖动滑块调整缩略图大小。可按分类筛选，也可在左侧文件夹树选择只看当前目录或包含子目录。卡片支持按名称、修改时间或大小排序，多选后可发送到编辑、分享或依赖检查队列。

卡片目录及其顺序保存在 `%LOCALAPPDATA%\OnionProtocol\CardBrowser`。卡片扫描结果按根目录分别存入同一个 `card-index-v3.sqlite3` 索引库。默认位置为 `%LOCALAPPDATA%\OnionProtocol\CardBrowser\cache`。可在「软件设置 → 索引与性能」指定其他统一缓存目录，留空恢复默认。停止扫描或读取目录失败时，仍可使用上一次完成的索引。

可预览并执行卡片导入、复制、移动、重命名与回收站删除。卡片可通过 Windows 文件剪贴板和原生拖放转交给资源管理器。目录变动会触发后台扫描，扫描沿用上次索引。右键菜单提供文件夹收藏、颜色标记、最近位置和新建同级目录。批量重命名支持模板编号、查找替换、前后缀及大小写，发现同名冲突会在预览前提示。游戏导入可选择先检查缺失 Mod。查重按文件大小和 SHA-256 分组，删除前会重新校验原件和副本。最近操作可撤销已校验的复制、移动或改名，并重试失败项。

**卡片关联网络**　在卡片大图中打开「关联网络」，查看当前列表里有哪些卡片用到了相同的 Mod。点选一个 Mod 可以筛选关联卡片。扫描未完成时，结果只涵盖已读取的卡片。

### 角色预览

完整预览版包含独立 Unity 播放器和角色读取器。配置本机游戏目录后，从「卡片浏览器」打开角色卡即可预览，无需启动游戏。可切换背景、光照、动作和衣装，调整脸型和体型，或在「材质」面板编辑饰品与材质。编辑后建议另存新卡。

只装了 KKS 也可以打开 KK 角色卡，反向同样支持。两套目录都可用时优先使用原卡对应的游戏。跨版本预览在内存中转换，不会改写原卡或游戏目录设置。预览栏中的「KK → KKS」表示正在使用 KKS 资源。缺少对应 Mod 时外观可能不同，临时使用原版头模时会在预览栏提示。

打开角色后，可直接把 KK 或 KKS 服装卡 PNG 拖到预览画面，也可在「换装」中选择文件。点击「衣装 → 还原卡内衣装」即可结束试穿。

「插件 → Unity 插件」会扫描本机的插件和依赖。遇到未经验证的 BepInEx 5 或专用组件时，在「待确认信任」核对路径和版本，只勾选可信文件并点击「应用更改」。授权与游戏类型、文件路径和内容绑定。入口启动后仍需验证具体效果。部分插件需要完整的游戏、Maker 或 Studio 环境。详见[插件兼容说明](tools/unity_preview/CHAINLOADER.md)。

### 解包 / 打包

长按确认后，Go 后端通过 7-Zip 处理普通压缩包和分卷，并支持媒体封装及 Onion 包的密码和图片密钥。选取图片时计算 SHA-256。输出目录和素材池设置保存在 `archive.json`。

打包需要设置素材池。产物验证后直接写入输出目录，解包可保留拖入文件夹的相对层级或输出到源文件所在目录。遇到同名文件或目录时自动添加 `_提取保留_N` 后缀。可以选择任一分卷开始解包，程序会查找同组分卷，并保留内层的恋活卡和 ZipMod。

已保存的密码和压缩选项由当前 Windows 用户账户保护。密码本留空时，普通压缩包需要密码会弹窗，临时密码仅用于当前文件及其分卷和内层。删除源文件每次启动默认关闭，只有对应任务校验成功后才执行。检测到 WinRAR 时可尝试修复独立压缩包。修复件仍无法解包时保存在输出目录，无法生成修复件时保留原件副本。输出位置和源目录相同时原件留在原处。

### 角色卡编辑

Go 后端支持解析 KK / KKS 角色卡、校验字段差异、另存或备份后覆盖、替换外层预览图以及单张和批量转换。编辑队列可从卡片浏览器添加当前角色卡。批量转换分别记住 KK 和 KKS 的输出目录，可保留来源结构、选择是否复制已是目标类型的卡片，并将转换记录写入 `conversion_record.csv`。

可导出解析报告、坐标、捏脸字段和 KKEx 数据。贴图支持大图缩放和拖动，带法线用途的贴图还能切换法线解码和光照预览。支持导出及改写允许替换的 MaterialEditor 和 KSOX 贴图。V3 编辑器目前限制单张卡片不超过 256 MiB，替换图不超过 16 MiB。

### Mod 仓库

在「软件设置」中配置 Mod 来源和索引目录。索引默认保存在 `%LOCALAPPDATA%\OnionProtocol\cache`，仓库设置和整理规则保存在 `%LOCALAPPDATA%\OnionProtocol\V3\mod-repository.json`。

游戏会扫描游戏 Mods 目录，外部仓库用于存放备用文件。选中 Mod 后可在详情里点击「启用」或「禁用」，核对文件名并确认后才会切换后缀（`.zipmod` ↔ `.zi_mod`，`.zip` ↔ `.zi_`，旧格式 `.zipmodzip` 启用为 `.zipmod`）。请先关闭游戏和工作室。切换只影响当前文件，外部仓库里的文件仍需复制到游戏 Mods 才能使用。

在「保护文件夹」中选择要保留的子目录，刷新预览或重新扫描后核对结果。预览中的「文件不可用」表示原路径下找不到文件或无法读取，整理和归档会跳过这些文件。如果此前移动或改名过文件，可以直接重建索引并刷新结果。

打开「按作者名整理 Mod → 指定文件夹」即可预览，无需先建立全局索引。选择游戏 Mods 或仓库内的子目录时，只扫描所选范围，结果归入所属来源根目录下的 Sideloader Modpack 系列目录。仓库中已有的 KK / KKS 分区会保留。选择独立下载目录时，结果保存在该目录内。确认前请核对目标路径。此模式下修改保护规则不会覆盖全局设置。整理所有来源时切换到「全部已索引来源」。

角色资源归入 `Sideloader Modpack`，工作室物品、动作、地图分别归入后缀为 `- Studio`、`- Animations`、`- Maps` 的目录。KKS 地图使用 `- KKS_Maps`，Shader 直接放在 `Sideloader Modpack - KK_MaterialEditor`。近期检查过官方更新时，优先采用本机清单缓存中按游戏、文件名和大小唯一匹配的路径，否则按资源类型和作者整理。无法判断的文件保留原位。整理不会把未收录的 Mod 加入官方清单。

旧版的 `OnionProtocol Modpack` 可作为整理来源。选中这个目录预览并确认即可迁移其中可整理的文件。若它不属于已配置来源，请选择其上级目录。默认保护已有的 Sideloader Modpack 文件。

在「按作者名整理 Mod」中点「清理空文件夹」，可以预览所选范围内的空目录和仅含空子目录的父目录。勾选并确认后，从最深的目录开始清理。扫描根目录、官方包、兼容和受保护目录、归档、备份、隐藏目录及链接会保留。执行前会再次确认目录身份和内容，零字节文件也算文件。

支持全局索引、GUID 与名称搜索、预览、兼容性体检、重复项对比及归档、按作者整理、清单导出，以及未引用 Mod 的审核、归档和恢复。按作者整理可以导入未引用归档的保护规则，会把与目标目录内容完全相同的文件送入回收站。归档和恢复后会检查游戏进程，再清理配置中的 BepInEx 缓存，清理结果写入批次历史。

兼容性问题表支持按列排序、拖动调整列宽和右键打开 Mod 位置。重复项采用左右候选对比，显示 ChaList、内容指纹、深度分析结果和归档建议。深度分析使用 2 GiB 单 Unity 资源包上限，大包经临时文件分块传给 WebAssembly 解码器。卡片归档扫描可分别设置普通卡与场景卡的并发数，按块扫描附加数据，并从场景内嵌角色的 KKEx 读取依赖。再次扫描时，未变化的卡片可复用缓存的依赖解析结果。无法完整解析卡片依赖的范围标为「无法判断」。

### 分享整理导入

- 分享包支持按角色分组或集中分类。依赖从共用的全局 Mod 索引查找，支持 G 大整合基准和账本接收方排除。
- 导入支持 ZIP 和分类文件夹。确认预览后，可复制到自选文件夹或已配置的 KK/KKS 目录。已有文件会跳过。
- 仓库整理和下载目录整理会按软件设置并行解析卡片。同一次运行中，重复扫描会复用未变化卡片的解析结果。预览和执行结果每页显示 500 项，确认执行会处理清单中所有可整理的项目。
- 整理默认复制。进度窗口显示当前文件的处理阶段、已读大小、速度和总进度。启用移动时，修复后的 ZIPMOD 和重新打包的 Mod 目录会在通过内容校验后移除原件。
- 下载目录整理只把结构明确的独立 Mod 打包。如果 `manifest.xml`、`abdata` 旁边还有角色卡、场景或视频等资源，清单和 `abdata` 会留在原地并标为「待确认」，其他资源按各自的规则整理。
- 勾选「忽略无关压缩包」后，无关压缩包会留在原地。带 KK/KKS 等游戏标记的压缩包和内含 ZIPMOD 的普通 ZIP 仍会按原格式整理到「其他文件/压缩包」。开启「移动源文件」时，这些压缩包也会移动。
- 下载目录整理会记住首次选择的输出目录。KK 和 KKS 的角色卡按卡内性别分别存入「角色卡」下的「男性」「女性」或「性别未识别」目录。每次整理的清单、报告和断点日志单独存放在 `%LOCALAPPDATA%\OnionProtocol\cleanup_tasks`，可从清单恢复任务。
- 离线对账按持有人和仓库标识合并 `.opledger` 快照，支持按持有人展开差异，并预览和导出补齐项。

### Mod 缺失补全

支持选择或拖入卡片与文件夹，也可从已配置的 KK/KKS 角色卡、服装卡和场景卡目录批量加入。程序结合本地 Mod 索引和卡片解析缓存，按 GUID 及其迁移别名查找依赖。同一 GUID 有多个版本时，会进一步核对分类与槽位。也可识别提供 MaterialEditor Shader 的 Mod。

本地补齐按全部或选中行处理。场景本体的 Mod 写入 `ForStudioScenesLoading`，内嵌角色、普通卡片和 Shader 提供者写入 `ForCharactersLoading`。按作者分组，同名文件跳过。缺失 GUID 清单可导出为 JSON 文件。

云端补全需要在设置中启用并填写有效会员 Key，下载受额度和资源收录范围限制。云端查询会核对 GUID、分类、槽位和 Shader。可为一条依赖勾选多个候选，最多同时下载三个文件。确认下载时可选择「游戏 Mods」「Mod 仓库」或「卡片所在位置」，并预览实际目录、文件数和预计大小。游戏 Mods 按卡片所属的 KK 或 KKS 分别保存。选择卡片位置时，文件分别保存到每张卡所在的目录，同一目录内相同文件只下载一次。不可用的选项会禁用，不提供任意文件夹选择。下载时会校验 SHA-256、GUID 或 Shader。保存到游戏 Mods 或仓库时会更新共用索引。

### Mod 升级

在「软件设置」中选择要更新的 KK 或 KKS 游戏安装目录。默认直接读取 KKManager 官方来源的 XML 清单和文件列表。配置自定义来源后，改用指定来源。下载节点仍可选择自动、官方 FTP 或 BetterRepack HTTPS 镜像。普通检查可复用 30 分钟内的本地清单缓存，点击「刷新清单」可重新获取。

在「下载到」选择游戏 Mods 或 Mod 仓库，再检查更新。升级会记住所选类型，只比较清单中面向 Mods 的包。切换目标后要重新检查。仓库模式沿用 Modpack 子目录，不会写入游戏或清理仓库里的清单外文件。两个下载入口均优先使用已配置的主仓库，主仓库不可用时使用仓库 2，实际路径以确认框为准。

检查时会核对当前目标的全局 Mod 索引。跨目录已确认内容相同的文件会跳过。只有文件名和大小相同、或文件名提示本地版本较新时，项目标为「待核对」，不随批量选择勾选，可单独选择验证。官方清单通常不含每个文件的 Mod GUID，首次可能需要下载到暂存区才能核对 manifest.xml，之后在本机复用已核对的版本记录。唯一同 GUID 的数字版本较新时在原路径升级，保留目录和禁用状态。同版本、本地较新、版本不明或本地多份冲突时保留原文件。可从更新记录查看跳过原因。

升级时，同一 Modpack 中通过校验和索引核对的 ZipMod 可独立安装。通常安装的游戏在游戏根目录保存 `OnionProtocol_Backups/ModUpdates`，独立 Mods 目录和仓库在各自根目录保存备份。切换到对应目标后，可在「更新记录」恢复备份、继续提交或清理该批次。更新完成后刷新相应目录的共用 Mod 索引。

升级后点「查看本次下载」，或在「更新记录」里选一个批次，按文件名、作者、Mod GUID 或路径搜索。右键文件或点「定位」可在资源管理器中选中它。可跨页勾选已安装的 Mod，确认后移入 Windows 回收站。覆盖更新的文件可点「恢复旧版」，清单外备份可单独恢复。新增文件没有旧版，移入回收站后可从 Windows 还原。操作前会核对文件内容，避免覆盖或移走后来修改的版本。

支持通过 MonoTorrent 获取所选 Torrent 文件，传输失败时回退直连。aria2 可利用下载缓存续传。Unity 文件支持 SB3U 校验。MEGA 下载可使用已安装的 MEGAcmd 和 Windows 凭据管理器中保存的账号密码。更新源支持本地目录、ZIP、7z、RAR、HTTP(S)、FTP、对象存储及 MEGA。

检查时会交叉比对各来源的文件列表。仅部分来源列出的文件也会保留。遇到版本冲突时，能根据修改时间区分新旧的文件使用较新版本，无法判断的文件会跳过并提示。官方 FTP 不支持递归列目录时会改为逐目录读取，并停用该包的清单外清理。

开始升级前会检查游戏所在磁盘的可用空间，估算暂存、备份和下载缓存的占用。可用的服务器会分担不同文件的下载，同一台官方 FTP 服务器一次传输一个文件。ZipMod 会检查压缩包结构、内部 CRC 和 manifest.xml 中的 GUID。单个文件下载或校验失败后会尝试其他匹配来源，其他文件和 Modpack 会继续处理。同包部分下载失败时，会保留失败项的本地原件和清单外文件，成组的非 ZipMod 文件等整包通过后再提交。

点击「重试失败项」时会排除已安装和已跳过的文件。可用的暂存文件会在原地复核后移入新批次，避免每次重试都留下整套副本。官方 FTP 下载中断后，重启软件并重新检查更新、选择相同文件即可尝试续传。程序会核对已保存部分的 SHA-256，并检查同一来源的远端校验值或修改时间。无法确认版本、缓存损坏或服务器不支持续传时会重新下载。

切换节点后请重新检查更新。新清单有 SHA-256 或 CRC 校验值时可复核之前的暂存文件。仅提供大小的 ZipMod 需要官方清单和文件列表一致才能跨检查复用。升级成功后自动复查。旧版本积累了大量暂存时，建议先检查更新并安装需要的文件，再用「更新记录 → 清理下载暂存」清理当前游戏与下载目标下已结束批次的暂存。此操作跳过可继续提交和正在做种的批次，保留更新记录、已安装文件和回滚备份。「清理备份」会删除所选批次的恢复数据和记录。

### 插件管理器

启动后会在后台扫描已配置的 KK / KKS 游戏目录下的 BepInEx 插件，并通过 PluginMetadataHost 静态读取 DLL 元数据。本地列表显示硬依赖、软依赖、依赖库和最近的加载日志。支持启停、归档、批次恢复，以及 DLL、ZIP、7z 和 RAR 安装预览。操作记录保存在游戏目录的 `OnionProtocol_Backups/Plugins`。

云端库使用已验签的索引，并在本地缓存插件包、保存安装记录。可以查看推荐环境、选择历史版本、升级、降级、重装或恢复上一次版本。切换保留入口插件的启用状态，并检查依赖、目标冲突和 SHA-256。

卡片浏览器可把卡片送入插件依赖队列。结果区分 PluginListTool 记录的明确依赖与 KKEx 推测依赖，并可导出明确且缺失的 GUID。插件上传会扫描目录并识别 DLL 的目标游戏。用户确认后才提交审核包，结果中可复制审核编号。设备签名登录使用受 Windows 保护的身份文件。

### 场景卡工具

可选择文件或从卡片浏览器发送场景卡。拖入有效的 KK/KKS Studio 场景卡会自动分析。分析结果可查看中文报告或导出为 JSON，内容包括完整对象树、地图和环境设置、相机、灯光、音频、插件数据以及 Timeline 判定。

可直接提取内嵌角色，程序会记住上次选择的提取目录。提取保留原有 PNG 和角色数据，同名文件自动追加编号。导出 JSON 前会自动分析尚未分析的场景卡。

### 运行日志

汇集启动环境、目录变更和各模块的任务进度、结果与错误。日志区可选择和复制文本，搜索框按回车循环定位。可从任务进度窗口打开运行日志。

日志在本次会话内一直保留，清理后继续接收新记录。新记录到达时，日志区会跟随滚动到底部。搜索会保留输入焦点，检索到末尾后从首行继续。Windows 保存对话框导出打开对话框时的日志快照，文件为 UTF-8 文本。日志中的凭据和网络地址查询参数会被隐藏。

### 软件设置

选择游戏根目录后，软件会检查安装目录结构并识别 Mods、BepInEx 和卡片目录。任务目录与「解包 / 打包」共用配置，工具路径也供对应模块读取。更改 Mod 索引目录后立即生效，原索引保留在原目录。卡片扫描并发设置从下一次扫描起生效。

云端配置在编辑完成时自动保存。已保存的会员 Key 由当前 Windows 用户的 DPAPI 保护。界面语言重启后应用于主导航及功能页。安装包运行时读取已嵌入的界面字典。

在「软件设置 → 存储空间」可查看应用数据占用，勾选「包含卡片、Mod 和插件」可同时统计已配置的游戏资源。清理前可核对文件数与预计释放量。「优化索引」可压缩卡片和 Mod 数据库，并把旧版独立扫描清单与卡片快照合并入统一索引库。合并会校验数据，保留含收藏、标签或数据库的目录。进入「管理缓存 → 卡片目录中的旧缓存」可核对已添加的卡片目录和已配置的游戏卡片目录中的旧缓存位置。手动确认后只清理可验证的索引和缩略图，并移除清空的缓存文件夹。保留标签、收藏、数据库及其他文件。失效卡片缓存自动清理默认关闭。

### 关于

关于页、软件设置和归档任务共用 WinRAR、7-Zip 检测结果。7-Zip 优先读取命令行版本，WinRAR 使用 Windows 文件版本资源。手动工具版本偏旧时，可暂用检测到的合适版本。赞助、领取、开发者主页和 QQ 群链接会在系统浏览器打开。

「关于」页可选择更新渠道和更新方式。预览版渠道接收预览版和正式版，正式版渠道只接收正式版。例如，`3.0.0-pre.5` 可直接升级至 `3.0.0`。切换渠道不会降级。

开发版、预览版和正式版的 `OnionProtocol.V3.exe` 默认在启动时检查 GitHub Releases。选择自动下载后，启动检查和点击「检查更新」都会在软件内下载符合条件的安装包，校验大小和 SHA-256。默认点击「重启更新」并确认后安装，也可选择「自动下载，退出时安装」。忽略的版本不会自动下载。「发布页」在浏览器中打开。通过 `go run` 启动的临时程序无法原地更新。

V3 更新设置保存在 `%LOCALAPPDATA%\OnionProtocol\V3\update-check.json`。独立的 HTTPS 清单可通过 `manifest_url` 和 `fallback_urls` 配置，仅提供手动下载链接。可用 `auto_check: false` 仅保留手动检查，或用 `enabled: false` 关闭检查。

开发构建显示 `3.0.0-dev`。发布脚本通过 Go 链接参数设置 `onionprotocol-desktop/internal/desktop` 包中的版本、通道、日期和默认更新源。

<a name="build"></a>

## 从源码构建

需要 Go 1.24.6 或更新版本，以及 Microsoft Edge WebView2 Runtime。网页文件随程序编译进 EXE。

直接运行源码时，先退出已打开的 V3，再双击仓库根目录的 [Start-V3-Preview.cmd](Start-V3-Preview.cmd)。脚本会用当前源码编译并启动主窗口。若已有实例在运行，启动程序只会唤起已有窗口。

卡片浏览器中按 `Ctrl+T` 新建标签页，按 `Ctrl+N` 在独立窗口打开当前页。也可用鼠标中键点击文件夹，或把标签页拖出窗口。独立窗口共享主窗口的卡片索引，主窗口退出时会一起关闭。

```powershell
$env:CGO_ENABLED = '0'
go test -tags production . ./internal/... ./frontend
go build -tags production -trimpath -ldflags '-s -w -H windowsgui' -o .\dist\onionprotocol-v3-native\OnionProtocol.V3.exe .
```

双击 `dist/onionprotocol-v3-native/OnionProtocol.V3.exe` 启动。默认进入「卡片浏览器」。可以用 `-folder 'D:\卡片仓库'` 在启动时打开指定卡片目录。此命令仅编译桌面程序，完整预览版还需下方的构建步骤。

Windows x64 的 `go run` 和 `go build` 自动链接仓库中的 `appicon_windows_amd64.syso`。更换 `icon.ico` 或修改 `winres.json` 后，用 `go-winres` v0.3.3 在仓库根目录运行 `go generate .`，同步提交生成的资源。图标组 3 和 32512 分别供 Wails 窗口和 Windows 窗口类使用。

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

在 Windows 上使用 PowerShell 7，准备 Go、.NET 8 SDK、Inno Setup 6、Python 3.12 x64、Node.js 和 Unity 2022.3.22f1（Windows Mono）。以下命令在仓库根目录运行。将 `-NodeLicense` 指向与所用 Node.js 二进制文件同版本的完整 LICENSE。Pre.5 构建使用 Node.js 24.16.0。

```powershell
python -m pip install -r tools/unity_preview/character_core/requirements.txt
go install github.com/tc-hib/go-winres@v0.3.3
$bin = go env GOBIN
if (!$bin) { $bin = Join-Path (go env GOPATH) 'bin' }
.\tools\unity_preview\build-core-release.ps1 -Batch pre5 -PreviewNumber 5 -Editor 'C:\Program Files\Unity\Hub\Editor\2022.3.22f1\Editor\Unity.exe' -NodeLicense 'C:\tools\node\LICENSE' -GoWinRes (Join-Path $bin 'go-winres.exe')
```

安装包、免安装 ZIP 和 SHA-256 校验文件输出到 `build/pre5-release/`。每次重建请换用新的 `-Batch` 名称。可通过 `-Aria2Archive` 指定固定版本的本地归档。脚本只在本地构建，不上传文件。游戏资源、角色卡和用户安装的插件不随包分发。

向 `main` 推送代码或提交 PR 时，[GitHub Actions](https://github.com/hazyshore/OnionProtocol/actions) 会运行自动测试、Windows x64 编译和安全检查。也可以在各工作流页面手动运行。完整 Unity 预览版和安装包仍在本地构建。

安全检查会扫描提交历史中的凭据，并在任务摘要列出依赖安全公告。PR 引入新的依赖与公告组合时，检查会失败。

以下检查无需启动游戏。

```powershell
node --test tools/model-*.test.mjs
python -m unittest discover -s tools/unity_preview/offline -p 'test_*.py'
python -m unittest discover -s tools/unity_preview -p 'test_motion_reader.py'
```

### 本地发行构建

构建 V3 安装包需准备本地 `tools/` 工具链，并安装 Go、.NET 8 SDK 和 Inno Setup。`tools/build_v3_release.ps1` 会编译桌面客户端和两个 .NET 工具，准备 7-Zip 和 aria2，再通过 `installer/OnionProtocol.V3.iss` 生成安装包。aria2 固定使用上游 Windows x64 归档并校验 SHA-256，可用 `-Aria2Archive` 指定已下载的归档。V3 有独立安装目录和卸载项。

```powershell
.\tools\build_v3_release.ps1 -Version 3.0.0 -Channel alpha -DownloadUrl 'https://example.org/updates/OnionProtocol.V3.Setup-3.0.0-alpha.exe'
```

Alpha 和 Stable 构建默认读取洋葱协议更新站点下独立的 `updates/latest-v3-alpha.json` 或 `updates/latest-v3-stable.json`。脚本生成对应文件，写入安装包 SHA-256 和下载地址。使用自定义发布站点时传入 `-ManifestUrl`。生成的清单和安装包由发布流程上传到指定位置。

Unity 解码器已随 Go 构建嵌入。修改解码器时，在 `internal/desktop/modassets` 运行 `npm ci` 和 `npm run build` 重新生成 `frontend/vendor/modthumb/`。

便携版的组件放在 EXE 同级的 `tools` 目录。`tools/monotorrent_host` 项目输出的 Windows x64 MonoTorrent Host 放入 `tools/monotorrent`。aria2 和 7-Zip 分别从 `tools/aria2` 和 `tools/7zip` 加载。MEGAcmd 可放入 `tools/megacmd`，也可使用本机已安装的版本。`tools/plugin_metadata_host` 项目输出的插件元数据解析器放入 `tools/plugin_metadata`。

## 参与项目

[提交问题或建议](https://github.com/hazyshore/OnionProtocol/issues/new/choose) · [贡献指南](CONTRIBUTING.md) · [社区行为准则](CODE_OF_CONDUCT.md)

<a name="license"></a>

## 许可

洋葱协议桌面客户端的原创代码和文档采用 [MIT + No Capture（MITNC-1.1）](LICENSE) 许可，属于**源码公开**（source-available）项目。许可证第 2 节根据 AI 模型训练、研究限制和访问权限等方面的行为界定排除对象，并列明例外和权利恢复条件。

此前按 MITNC-1.0 或 AFL 3.0 发布的版本仍适用发布时随附的许可证。

机器人包及其他带独立许可声明的组件按各自的许可分发。第三方许可和归属声明见 `third_party/`、`resources/licenses/` 和 `frontend/vendor/`。WinRAR 在安装到本机后可通过软件设置指定。

桌面版使用 [7-Zip](https://www.7-zip.org/) 26.01 的 `7z.exe` 和 `7z.dll`。主要许可为 [GNU LGPL 2.1 或更高版本](third_party/7zip/COPYING.LESSER.txt)，部分代码另有 unRAR 限制或适用 BSD 许可，详见[随附声明](third_party/7zip/License.txt)。

仓库提供 [7-Zip 26.01 完整源码归档](third_party/7zip/7z2601-src.tar.xz)和[来源及校验值](third_party/7zip/SOURCE.txt)。安装版和免安装版均在 `tools/7zip/` 下附带同一份归档。打包脚本会核对归档和两个二进制文件的 SHA-256。

安装程序使用 [Kira 维护的 Inno Setup 简体中文翻译](https://github.com/kira-96/Inno-Setup-Chinese-Simplified-Translation)，随附 [MIT 许可](resources/licenses/InnoSetup-ChineseSimplified-MIT.txt)。
