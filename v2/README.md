<div align="center">

# OnionProtocol

**洋葱协议 · Windows 桌面工具箱**

面向压缩包自动解包、伪装打包、Onion 专属加密包，以及 Koikatsu / Koikatsu Sunshine（KK/KKS）卡片、场景、zipmod、资源索引与分享整理的一体化本地工具。

![Version](https://img.shields.io/badge/version-2.3.4%20Alpha-6f9cff)
![Platform](https://img.shields.io/badge/platform-Windows%20x64-2f80ed)
![Python](https://img.shields.io/badge/python-3.10%2B-3776ab)
![UI](https://img.shields.io/badge/UI-PySide6-41cd52)
![Status](https://img.shields.io/badge/status-internal%20alpha-ffb020)

</div>

> 当前为内部测试 / 开发版本。功能迭代很快，部分高级预览、资源解析和签到流程依赖本机环境、游戏目录、第三方库或站点状态。

> **版本命名** · 本文介绍的 Python / PySide6 客户端为 **V2**。Go + Wails 重构版为 **V3**，开发说明见 [洋葱协议 V3](../README.md)。

## 功能概览

| 模块 | 当前能力 |
| --- | --- |
| 解包 / 打包 | 批量解包、密码列表、空间预检、队列管理、伪装素材池打包、分卷、恢复记录、字典大小配置 |
| Onion 专属加密 | 将压缩 payload 以 AES-GCM 方式附加到媒体文件，支持无密码内置密钥或用户密码模式 |
| 卡片浏览器 | KK/KKS 卡片扫描、预览、筛选、搜索、标签、批量导入游戏、文件操作、依赖状态查看 |
| 角色卡编辑 | 深度读取角色卡 MessagePack 数据、基础字段编辑、预览图替换、保存写回 |
| 分享整理导入 | 队列 / 混合来源整理、角色卡依赖补齐、G-Pack 基线排除、分享包导入、资源对账 |
| Mod 仓库 | zipmod 全局索引、GUID 搜索、预览表、缺失清单、仓库归档、未使用 Mod 移动 |
| 插件管理器 | KK/KKS BepInEx 插件静态扫描、依赖图、启停、安装预览、归档恢复与卡片插件依赖检查 |
| 场景卡工具 | 场景卡头信息、Studio 对象树、内嵌角色、灯光、路径、镜头与文本解析 |
| 模型 / 资源预览 | zipmod / 游戏本体资源读取、Mesh / Texture / Material 导出、OBJ / GLB 预览路线 |
| 签到助手 | ZODGame、麻瓜屋签到配置，麻瓜屋水帖，ServerChan / Bark 通知入口 |
| 主题与外观 | 自定义标题栏、侧边栏、主题 JSON、背景图、液态玻璃风格、DPI / 最大化缩放适配 |
| 日志与设置 | 运行日志、压缩工具检测、KK/KKS 路径、缓存目录、用户模式与开发者模式 |

## 运行环境

### 必需环境

- Windows 10 / 11 x64
- Python 3.10+，建议 3.11 或 3.12
- PySide6
- WinRAR：解包、恢复记录、防损记录相关能力需要
- 7-Zip：伪装打包和基础压缩流程需要

程序会优先使用“软件设置 → 压缩工具路径”中手动指定的 `WinRAR.exe` / `7z.exe`。未指定时会自动扫描 PATH、应用目录旁的便携工具目录，以及常见安装目录，包括：

```text
C:\Program Files\WinRAR
C:\Program Files (x86)\WinRAR
C:\Program Files\7-Zip
C:\Program Files (x86)\7-Zip
D:\Program Files、E:\Program Files、F:\Program Files 等常见工具目录
```

### 可选依赖

高级功能建议安装：

```powershell
pip install -r requirements_optional.txt
```

| 依赖 | 用途 |
| --- | --- |
| `msgpack` | 深度读取 / 写回角色卡、坐标卡、场景卡数据块 |
| `UnityPy` | 读取 Unity AssetBundle、zipmod 内部资源 |
| `cryptography` | Onion 专属 AES-GCM 加密包 |
| `openai` | 调用 OpenAI 兼容视觉 API 的实验能力 |
| `requests` / `beautifulsoup4` / `lxml` | 论坛签到助手 |

## 快速开始

```powershell
cd .\v2
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install PySide6
pip install -r requirements_optional.txt
python main.py
```

如果只使用基础解包 / 伪装打包，可以先只安装 `PySide6`。缺少可选依赖时，卡片深度解析、zipmod 深读、Onion 加密包和签到助手会受到限制。

## 配置说明

程序使用本地配置文件：

```text
OnionProtocol_config.json
```

该文件会保存个人路径、密码、签到 Cookie、主题路径和缓存位置，**不应提交到仓库或分享给他人**。首次运行后程序会自动创建 / 更新配置；也可以在“软件设置”页面中维护 KK/KKS 路径。

常见配置字段：

| 字段 | 说明 |
| --- | --- |
| `theme` | 当前主题 ID 或主题 JSON 路径 |
| `passwords` | 解包密码列表 |
| `out_unpack` | 默认解包输出目录 |
| `delete_source` | 解包完成后是否删除源文件 |
| `keep_temp` | 是否保留临时目录 |
| `clear_unpack_queue_done` | 解包成功或部分成功后是否自动清空队列 |
| `tool_paths.winrar` / `tool_paths.sevenzip` | 手动指定 WinRAR.exe / 7z.exe 路径，留空自动检测 |
| `update_check.enabled` | 是否启用软件更新检查 |
| `update_check.channel` | 更新通道，例如 `alpha` 或 `stable` |
| `update_check.manifest_url` | 远程版本清单 JSON 地址，留空则使用程序内置默认源 |
| `update_check.skipped_version` | 用户已忽略的远程版本号 |
| `pack_pwd` | 伪装 / Onion 包密码 |
| `pack_onion_encrypt` | 是否启用 Onion 专属加密伪装 |
| `pack_vol` | 分卷大小，例如 `4G` |
| `pack_dict_size` | 7-Zip 字典大小 |
| `pack_rr` | WinRAR 恢复记录比例 |
| `pack_layers` | 普通伪装打包层数 |
| `pack_use_media_name` | 伪装输出是否使用媒体素材名命名 |
| `media_pool` | 伪装素材池目录 |
| `out_pack` | 默认打包输出目录 |
| `koi_paths.kk_root` / `koi_paths.kks_root` | KK / KKS 游戏根目录 |
| `koi_paths.kk_mods` / `koi_paths.kks_mods` | KK / KKS Mods 目录 |
| `koi_paths.kk_female` / `koi_paths.kks_female` | 女性角色卡目录 |
| `koi_paths.kk_male` / `koi_paths.kks_male` | 男性角色卡目录 |
| `koi_paths.kk_coordinate` / `koi_paths.kks_coordinate` | 坐标卡目录 |
| `koi_paths.kk_scene` / `koi_paths.kks_scene` | 场景卡目录 |
| `koi_paths.mod_repository` | Mod 仓库目录 |
| `koi_paths.resource_browser_cache_dir` | 卡片 / 资源浏览器缓存目录 |
| `checkin` | 签到站点、Cookie、水帖和通知配置 |

### 软件更新检查

软件运行时当前版本统一维护在 `app/version.py`。软件启动后会延迟静默检查一次，也可以在“关于 → 软件更新”中手动检查。

把远程版本清单 JSON 放到官网、GitHub Release、Cloudflare R2 或任意可公开访问的 HTTPS 地址，然后在 `OnionProtocol_config.json` 中配置：

```json
{
  "update_check": {
    "enabled": true,
    "channel": "alpha",
    "manifest_url": "",
    "skipped_version": ""
  }
}
```

内置默认源优先使用阿里云 OSS：`https://onionprotocol-update.oss-cn-beijing.aliyuncs.com/updates/latest-alpha.json` 和 `latest-stable.json`；如果 OSS 读取失败，会自动尝试 GitHub raw 备用源。如果 `manifest_url` 填了自定义地址，则优先使用自定义地址且不自动切换内置备用源。远程清单可参考 `docs/update_manifest.example.json`。支持单通道清单，也支持一个 JSON 内按 `channels.alpha` / `channels.stable` 分通道发布。

## 页面说明

### 解包 / 打包

- 拖入或选择压缩包，按密码列表批量解包。
- 支持输出目录、删除源文件、保留临时文件、完成后清空队列。
- 伪装打包支持素材池、分卷大小、字典大小、恢复记录和层数。
- Onion 专属加密会将加密 payload 附加到媒体文件尾部，并写入轻量 footer。

### 卡片浏览器

- 扫描角色卡、坐标卡、场景卡等本地资源。
- 支持预览图、基础信息、类型筛选、依赖状态、自动标签和用户标签。
- 支持复制、移动、删除、重命名、拖放、冲突处理、操作队列和失败重试。
- 可以将选中卡片导入对应 KK/KKS 游戏目录。

### 角色卡编辑

- 读取角色卡基础信息和内部 MessagePack 数据。
- 支持基础字段编辑、预览图替换、保存写回。
- 写回前会尽量保留无法解释的原始数据块。

### 分享整理导入

- 从卡片分析 zipmod 依赖，并从游戏 Mods 或 Mod 仓库补齐。
- 支持队列模式和混合来源整理。
- 可排除 G-Pack / 公共整合包中已包含的依赖。
- 支持分享包导入和本机资源持有记录对账。

### Mod 仓库

- 扫描 KK / KKS Mods 与 Mod 仓库，建立本地 zipmod 索引。
- 通过 GUID 搜索定位 Mod，查看名称、版本、作者、来源与路径。
- 支持导出缺失清单、归档 Mod、移动未使用 Mod。

### 场景卡工具

- 解析场景卡头信息、Studio 对象树和环境信息。
- 尝试展开物件、角色、灯光、路径、镜头、文本字段。
- 提取内嵌角色卡。
- 分析为只读流程，不会修改场景卡。

### 模型 / 资源预览

- 关联角色卡依赖 zipmod 与游戏本体资源。
- 导出可预览 Mesh、Texture、Material，生成 OBJ / GLB。
- 不处理完整骨骼蒙皮，不复刻游戏 Shader，预览结果以排查和近似检查为主。

### 签到助手

- 支持 ZODGame 每日签到。
- 支持麻瓜屋签到和可选水帖。
- 可配置 ServerChan / Bark 通知。
- Cookie 属于敏感信息，只保存在本地配置中。

### 主题与设置

- 内置多套主题 JSON，支持暗色、亮色、游戏风格主题和液态玻璃效果。
- 支持背景图、透明度、标题栏、侧边栏、DPI / 最大化缩放适配。
- KK/KKS 路径、缓存目录、用户模式等集中在设置页维护。

## 项目结构

```text
.
├── app/                         # 主窗口、常量、Qt 资源、标题工具栏
├── core/                        # 核心逻辑：压缩工具、Onion 容器、签到、Koi 解析
│   ├── koi_loader/              # 卡片、场景、zipmod、Unity 资源与依赖分析
│   └── koi_preview_engine/      # 预览文档、材质图、场景装配
├── ui/                          # PySide6 UI、主题、资源浏览器、预览器
│   └── pages/                   # 解包、打包、卡片、分享、Mod 仓库、场景、签到等页面
├── workers/                     # 后台解包、打包等 QThread worker
├── tools/                       # 索引、材质映射、GUID 扫描等维护工具
├── themes/                      # 主题 JSON
├── icons/                       # 图标资源
├── installer/                   # Inno Setup 安装包脚本
├── tests/                       # 单元测试
├── main.py                      # 应用入口
├── OnionProtocol.spec           # PyInstaller 打包配置
└── requirements_optional.txt    # 高级功能可选依赖
```

## 开发命令

### 语法检查

```powershell
python -m compileall app core ui workers tools -q
```

### 运行测试

```powershell
python -m pytest tests
```

### 运行应用

```powershell
python main.py
```

### 生成 Qt 资源

修改 `app/resources.qrc` 后需要重新生成：

```powershell
pyside6-rcc app\resources.qrc -o app\resources_rc.py
```

## 打包

### 当前推荐路线

当前发布包推荐使用 Nuitka standalone + Inno Setup：

```text
.\tools\NuitkaStudio
.\project.npf
.\.venv\Scripts\python.exe
```

常用输出位置：

```text
.\dist\v2-nuitka\main.dist\OnionProtocol.exe
.\installer\OnionProtocol_Setup.exe
```

重新打包前建议先清理旧输出：

```powershell
$outRoot = '.\dist\v2-nuitka'
@('main.dist', 'main.build', 'main.onefile-build') |
  ForEach-Object { Join-Path $outRoot $_ } |
  ForEach-Object {
    if (Test-Path -LiteralPath $_) {
      Remove-Item -LiteralPath $_ -Recurse -Force
    }
  }
```

### Nuitka 注意事项

`.\project.npf` 是当前主要打包配置。换机器或重建环境时，需要重点检查 `project.customCommand` 里是否仍包含以下内容：

| 类型 | 必须包含 / 注意 |
| --- | --- |
| Qt | `--enable-plugin=pyside6` |
| 图标与资源 | `--include-data-dir=./icons=icons`、`--include-data-dir=./themes=themes`、`--include-data-dir=./locales=locales`、`--include-data-file=./icon.ico=icon.ico` |
| Onion 加密 | `--include-package=cryptography`、`--include-package=cffi`、`--include-package=pycparser` |
| 签到助手 | `--include-package=requests`、`--include-package=bs4`、`--include-package=lxml`、`--include-package=soupsieve`、`--include-package=certifi`、`--include-package-data=certifi`、`--include-package=charset_normalizer`、`--include-package=idna`、`--include-package=urllib3`、`--include-package=typing_extensions` |
| UnityPy | 不要编译进 Nuitka；使用 `--nofollow-import-to=UnityPy`，并把 `UnityPy` 作为 `vendor/UnityPy` 原始目录带入 |
| UnityPy vendor 依赖 | 同步带入 `fsspec`、`attrs` / `attr`、`lz4`、`PIL`、`texture2ddecoder`、`etcpak`、`astc_encoder`、`fmod_toolkit`、`brotli` |
| 控制台 | GUI 发布包使用 `--windows-console-mode=disable` |

UnityPy 当前采用 vendor 插件目录方案：`main.py` 启动时会把应用目录下的 `vendor` 插入 `sys.path`。这样源码运行和打包运行共用同一套 import 写法，不需要为了打包频繁改业务代码。

打包后需要确认以下文件 / 目录存在：

```text
main.dist\OnionProtocol.exe
main.dist\icon.ico
main.dist\icons
main.dist\themes
main.dist\locales
main.dist\tools\7-Zip\7z.exe
main.dist\tools\7-Zip\7z.dll
main.dist\tools\7-Zip\License.txt
main.dist\tools\plugin_metadata\OnionProtocol.PluginMetadataHost.exe
main.dist\tools\plugin_metadata\LICENSE-Mono.Cecil.txt
main.dist\tools\WinRAR\WinRAR.exe   # 私用朋友版可选
main.dist\certifi\cacert.pem
main.dist\lxml\etree.pyd
main.dist\charset_normalizer\md.pyd
main.dist\cryptography\hazmat\bindings\_rust.pyd
main.dist\_cffi_backend.pyd
main.dist\msgpack
main.dist\PIL
main.dist\vendor\UnityPy
main.dist\vendor\fsspec
main.dist\vendor\attrs
main.dist\vendor\attr
main.dist\vendor\lz4
main.dist\vendor\PIL
main.dist\vendor\texture2ddecoder
main.dist\vendor\etcpak
main.dist\vendor\astc_encoder
main.dist\vendor\fmod_toolkit
```

`OnionProtocol_config.json` 是本机用户配置，不能打进安装包。打包 exe 烟测可能会在 `main.dist` 里生成该文件，生成安装包前务必删除：

```powershell
Remove-Item '.\dist\v2-nuitka\main.dist\OnionProtocol_config.json' -Force -ErrorAction SilentlyContinue
```

发布包会内置 7-Zip 命令行组件，程序会优先使用安装目录中的 `tools\7-Zip\7z.exe`，再回退到 PATH 和系统安装目录。Nuitka standalone 打包完成后执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\stage_bundled_7zip.ps1 `
  -DistDir .\dist\v2-nuitka\main.dist
```

内置文件来自 `third_party\7zip`，至少需要包含 `7z.exe`、`7z.dll` 和 `License.txt`。7-Zip 允许二进制再分发，但安装包必须保留授权信息；公开发布包不要内置 WinRAR。

插件管理器依赖自包含 .NET 8 元数据解析器。先构建，再把它暂存进 Nuitka 输出：

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\build_plugin_metadata_host.ps1
powershell -ExecutionPolicy Bypass -File .\tools\stage_plugin_metadata_host.ps1 `
  -DistDir .\dist\v2-nuitka\main.dist
```

解析器使用 Mono.Cecil 0.11.6 静态读取程序集，不加载或执行插件代码。发布包必须同时保留 `LICENSE-Mono.Cecil.txt` 和 `SHA256SUMS.txt`。

如需制作仅限私用的朋友版，可把本机 WinRAR 最小运行集放入 `third_party\winrar`：

```text
third_party\winrar\WinRAR.exe
third_party\winrar\License.txt
third_party\winrar\readme.txt
third_party\winrar\WhatsNew.txt
```

然后执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\stage_bundled_winrar.ps1 `
  -DistDir .\dist\v2-nuitka\main.dist
```

程序会识别 `tools\WinRAR\WinRAR.exe`。WinRAR 是专有软件；公开发布包不要内置它，除非你确认有相应授权。

### 打包后烟测

建议用无界面模式做一次启动烟测：

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:ONION_HEADLESS_DIALOG_GUARD='1'
$exe='.\dist\v2-nuitka\main.dist\OnionProtocol.exe'
$p = Start-Process -FilePath $exe -WorkingDirectory (Split-Path $exe) -PassThru -WindowStyle Hidden
Start-Sleep -Seconds 10
$p.Refresh()
if ($p.HasExited) {
  "Exited early: code=$($p.ExitCode)"
} else {
  "Still running after 10s: pid=$($p.Id)"
  Stop-Process -Id $p.Id -Force
}
```

如果 10 秒内没有提前退出，通常说明启动链路、Qt 插件和核心依赖没有明显漏包。更深层的功能仍需按页面手动抽测，例如签到助手、Onion 加密包、zipmod 深读、主题切换和模型 / 资源预览。

### 依赖排查清单

新增功能后，重新打包前建议检查三件事：

1. 扫描源码新增 import，确认是否出现新的第三方库。
2. 确认依赖已安装到 `.\.venv`，不是只装在开发虚拟环境里。
3. 确认 Nuitka 配置显式包含动态导入、插件类依赖和数据文件。

目前主程序必打包或已处理的第三方依赖包括：

```text
PySide6
shiboken6
msgpack
PIL / Pillow
cryptography
cffi
pycparser
requests
beautifulsoup4 / bs4
lxml
soupsieve
certifi
charset-normalizer
idna
urllib3
typing_extensions
UnityPy vendor 及其 vendor 依赖
```

以下依赖属于可选降级项，缺少时不应导致主程序启动失败：

```text
tkinterdnd2
kkloader
```

更新检查功能位于 `app/version.py`、`core/update_checker.py`、`workers/update_check_worker.py`，当前只依赖标准库和 PySide6，不需要额外打包第三方库。

### PyInstaller

从仓库根目录构建两个 .NET 8 工具并准备固定版本的 aria2。已单独准备好的 MEGAcmd 放在 `third_party/megacmd/`，文件清单见该目录的 README。

```powershell
.\tools\build_monotorrent_host.ps1
.\tools\build_plugin_metadata_host.ps1
.\tools\stage_bundled_aria2.ps1 -Destination .\third_party\aria2
Set-Location .\v2
pip install pyinstaller
pyinstaller OnionProtocol.spec
```

生成结果通常位于 `dist/` 或 `.spec` 文件指定的目录。

### Inno Setup 安装包

安装脚本位于：

```text
installer/OnionProtocol.iss
```

脚本中可能包含开发机路径。换机器打包前，请检查输出目录、图标路径和待打包程序目录是否与本机一致。

生成安装包前再次确认：

- `installer/OnionProtocol.iss` 的 `MyDistDir` 指向当前 Nuitka `main.dist`。
- `SetupIconFile` 指向当前 `icon.ico`。
- `[Files]` 仍保留 `Excludes: "OnionProtocol_config.json"`。
- `themes`、`locales`、`icons`、`icon.ico` 已存在于 `main.dist`。
- `third_party\7zip` 中的 7-Zip 文件会安装到 `{app}\tools\7-Zip`。
- `third_party\plugin_metadata` 已构建，并会安装到 `{app}\tools\plugin_metadata`。
- 如果本机存在 `third_party\winrar\WinRAR.exe`，Inno Setup 会额外安装到 `{app}\tools\WinRAR`。

## 日志与排错

### 插件管理器使用说明

插件页只支持已在设置中配置的 KK/KKS。程序启动后会在后台依次扫描目录有效的 KK/KKS，未配置或目录无效的游戏会静默跳过；也可以点击“扫描插件”手动刷新。扫描会递归读取 `BepInEx/plugins`、`patchers` 和根目录候选 DLL。启停、安装、归档和恢复前必须退出游戏与 Studio。归档文件保存在游戏根目录的 `OnionProtocol_Backups/Plugins`，可在“操作历史”中恢复。

安装支持 DLL、DL_、ZIP、7Z 与 RAR；只允许写入 BepInEx 的 plugins、patchers 和 config。插件在线更新不由此页面提供，Modpack 在线更新仍使用“Mod 升级”。

### 崩溃日志

程序启动后会写入崩溃日志：

```text
%LOCALAPPDATA%\OnionProtocol\logs\crash.log
```

窗口闪退、卡死或未捕获异常时，优先查看该文件。

### 常见问题

| 问题 | 处理方式 |
| --- | --- |
| 未检测到 WinRAR | 安装 WinRAR，或确认 `WinRAR.exe` 位于常见安装路径 |
| 未检测到 7-Zip | 发布包通常已内置 7-Zip；开发环境请确认 `third_party\7zip` 或系统 7-Zip 可用 |
| Onion 加密包无法处理 | 安装 `cryptography` |
| 卡片 / 场景深度解析失败 | 安装 `msgpack`，并确认文件不是损坏卡 |
| zipmod / Unity 资源读取失败 | 安装 `UnityPy`，确认 zipmod 未损坏 |
| 签到助手不可用 | 安装 `requests`、`beautifulsoup4`、`lxml`，并更新 Cookie |
| 依赖检查不准确 | 重新建立 zipmod 全局索引，确认 KK/KKS 路径和 Mod 仓库路径 |
| 中文显示异常 | 确认文件以 UTF-8 保存，终端和编辑器编码一致 |

## 开发注意事项

- 不要提交 `OnionProtocol_config.json`，其中可能包含本机路径、密码和 Cookie。
- 不要提交大型索引、压缩包、构建产物、缓存目录或临时输出目录。
- `build/`、`dist/`、`.nuitka-cache/`、输出目录和资源索引通常应保持本地化。
- 文件操作大多运行在后台 worker 中，修改时注意 QThread 生命周期、取消逻辑和 UI 状态恢复。
- 场景 / 角色 / zipmod 解析多为只读分析；写回能力应保持谨慎、可回退。

## 许可证

请查看 [LICENSE](LICENSE)。
