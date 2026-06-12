# OnionProtocol

OnionProtocol（洋葱协议）是一个面向 Windows 的桌面工具集，主要用于压缩包自动解包、伪装打包，以及 Koikatsu / Koikatsu Sunshine（KK/KKS）卡片、场景、zipmod 与资源索引的整理、分析和分享备份。

项目当前以 PySide6 构建图形界面，核心能力集中在本地文件处理、压缩工具调用、卡片资源读取、离线索引与资源浏览器管理。

> 当前版本：`2.0.6 Alpha`
> 平台定位：Windows x64 优先
> 注意：这是内部测试/开发版本，部分 UI 文案或注释仍可能存在历史编码问题。

## 主要功能

- 自动解包：批量处理压缩包，支持密码列表、输出目录、保留临时文件、删除源文件等选项。
- 伪装打包：基于 7-Zip / WinRAR 进行素材池伪装打包，支持分卷、密码、恢复记录、多层打包等配置。
- 工具环境检测：启动时检测 WinRAR 与 7-Zip 路径和版本，给出兼容性提示。
- 卡片浏览器：扫描、浏览、搜索、筛选与管理 KK/KKS 卡片资源。
- 文件管理增强：支持复制、移动、删除、重命名、批量重命名、拖放、冲突处理、操作队列、失败重试与操作历史。
- 角色卡编辑：读取角色卡信息、修改基础字段、替换预览图、保存或转换。
- 分享备份导入：整理角色卡、mod 依赖与分享包，支持导入、对账、排除 G-Pack 基线、混合来源整理。
- Mod 仓库：建立 zipmod 索引、按 GUID 搜索、查看依赖状态、整理未使用 mod。
- 场景卡工具：分析场景卡依赖、导出报告、提取资源线索。
- 模型与资源预览：提供角色/资源预览相关管线，部分高级 3D 预览依赖可选包。
- 日志与设置：集中查看运行日志，管理 KK/KKS 路径、索引路径、缓存目录等配置。

## 运行环境

### 必需

- Windows 10 / 11
- Python 3.10+（建议 3.11 或 3.12）
- PySide6
- WinRAR：解包和恢复记录相关能力需要
- 7-Zip：伪装打包与部分压缩流程需要

项目会自动扫描常见安装路径，例如：

- `C:\Program Files\WinRAR`
- `C:\Program Files (x86)\WinRAR`
- `C:\Program Files\7-Zip`
- `C:\Program Files (x86)\7-Zip`
- 部分 `D:\Program Files` 与常见工具目录

### 可选

高级 KK/KKS 资源读取和 3D 预览可安装：

```powershell
pip install -r requirements_optional.txt
```

可选依赖包括：

- `msgpack`：读取/写入角色卡、坐标卡、场景卡中的 MessagePack 数据块。
- `UnityPy`：读取 Unity AssetBundle / zipmod 内部资源。
- `pyvista`、`pyvistaqt`、`vtk`：启用更完整的原生 3D 预览路线。

## 快速开始

在项目根目录执行：

```powershell
# Run from the repository root
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install PySide6
pip install -r requirements_optional.txt
python main.py
```

如果只需要基础解包/打包界面，可以先只安装 `PySide6`。高级卡片解析、zipmod 深读和 3D 预览缺少可选依赖时会受到限制。

## 配置文件

首次运行或手动配置时，可以参考：

```text
OnionProtocol_config.example.json
```

复制为：

```text
OnionProtocol_config.json
```

常用字段说明：

| 字段 | 说明 |
| --- | --- |
| `passwords` | 解包密码列表 |
| `out_unpack` | 默认解包输出目录 |
| `delete_source` | 解包完成后是否删除源压缩包 |
| `keep_temp` | 是否保留临时目录 |
| `pack_pwd` | 打包密码 |
| `pack_vol` | 分卷大小，例如 `4G` |
| `pack_rr` | WinRAR 恢复记录比例，例如 `5%` |
| `pack_layers` | 伪装打包层数 |
| `media_pool` | 伪装素材池目录 |
| `out_pack` | 默认打包输出目录 |
| `koi_paths.kk_root` | Koikatsu 根目录 |
| `koi_paths.kks_root` | Koikatsu Sunshine 根目录 |
| `koi_paths.kk_mods` / `koi_paths.kks_mods` | 对应游戏的 mods 目录 |
| `koi_paths.kk_female` / `koi_paths.kks_female` | 女性角色卡目录 |
| `koi_paths.kk_male` / `koi_paths.kks_male` | 男性角色卡目录 |
| `koi_paths.kk_coordinate` / `koi_paths.kks_coordinate` | 坐标卡目录 |
| `koi_paths.kk_scene` / `koi_paths.kks_scene` | 场景卡目录 |
| `koi_paths.g_pack_baseline_json` | G-Pack 基线 JSON，用于分享/对账排除 |
| `koi_paths.mod_repository` | Mod 仓库目录 |
| `koi_paths.zipmod_index_dir` | zipmod 索引缓存目录 |
| `koi_paths.resource_browser_cache_dir` | 资源浏览器缓存目录 |

`OnionProtocol_config.json` 包含个人路径与偏好，通常不应提交到仓库。

## 使用说明

### 解包

1. 打开“解包 / 打包”页的解包区域。
2. 添加待解包文件。
3. 按需填写密码列表，每行一个密码。
4. 选择输出目录。
5. 根据需要启用“删除源文件”或“保留临时文件”。
6. 点击开始解包。

程序会估算临时目录和输出目录所在磁盘空间；空间不足时会提示确认。

### 伪装打包

1. 打开“解包 / 打包”页的打包区域。
2. 添加待打包文件夹。
3. 选择素材池目录。
4. 设置密码、分卷大小、恢复记录和层数。
5. 选择输出目录。
6. 点击开始打包。

恢复记录相关能力依赖 WinRAR；基础压缩流程依赖 7-Zip。

### 卡片浏览器

卡片浏览器用于集中管理本地卡片与资源文件，支持：

- 按文件夹扫描卡片。
- 查看卡片预览和基础信息。
- 多选、搜索、筛选、自动标签和用户标签。
- 复制、移动、剪切、粘贴、删除、重命名。
- 文件夹树拖放与外部文件拖入。
- 冲突策略：自动重命名、跳过、覆盖。
- 操作队列、最近操作、失败项重试和错误详情导出。

删除操作在 Windows 下优先移入回收站。撤销功能是基于已完成操作构造反向操作，不是完整事务系统。

### 分享与对账

分享备份页用于处理卡片与 mod 依赖：

- 从卡片分析依赖 mod。
- 根据本地已安装 mod 或仓库 mod 组织分享包。
- 使用 G-Pack 基线排除公共包。
- 导入分享包到目标卡片/mod 目录。
- 生成或读取对账索引，比较双方资源差异。

对账和依赖分析的准确度依赖 zipmod 索引、游戏目录配置以及可选解析依赖。

### Mod 仓库

Mod 仓库页用于管理 zipmod 索引：

- 扫描全局或指定目录 zipmod。
- 按 GUID 搜索定位资源。
- 查看缓存状态。
- 按作者或使用情况整理 mod。
- 移动未使用 mod。

大量 zipmod 首次扫描可能耗时较长，建议将索引缓存目录放在稳定路径。

## 项目结构

```text
.
├── app/                         # 主窗口、常量、图标资源和 Qt 资源入口
├── core/                        # 核心业务逻辑
│   ├── koi_loader/              # KK/KKS 卡片、场景、zipmod、资源读取与依赖分析
│   └── koi_preview_engine/      # 预览文档、材质映射、场景装配和诊断管线
├── ui/                          # PySide6 UI 组件、页面、资源浏览器和预览器
│   ├── pages/                   # 解包、打包、设置、Koi 工具等页面
│   ├── preview_dock_editor/     # 预览编辑器面板
│   └── preview_scene_view/      # 场景/模型预览视图
├── workers/                     # 后台解包、打包等 QThread worker
├── tools/                       # 索引生成、材质映射、GUID 扫描等开发/维护工具
├── installer/                   # Inno Setup 安装包脚本
├── icons/                       # SVG 图标
├── main.py                      # 应用入口
├── OnionProtocol.spec           # PyInstaller 打包配置
├── OnionProtocol_config.example.json
└── requirements_optional.txt
```

## 开发命令

### 语法检查

```powershell
python -m compileall app core ui workers tools -q
```

### 单文件编译检查

```powershell
python -m py_compile main.py
```

### 运行应用

```powershell
python main.py
```

### 生成 Qt 资源

如果修改了 `app/resources.qrc`，需要重新生成 `app/resources_rc.py`：

```powershell
pyside6-rcc app\resources.qrc -o app\resources_rc.py
```

## 打包

### PyInstaller

项目包含 `OnionProtocol.spec`，可执行：

```powershell
pip install pyinstaller
pyinstaller OnionProtocol.spec
```

生成结果通常在 `dist/` 或 spec 指定的输出目录中。

### 安装包

`installer/OnionProtocol.iss` 是 Inno Setup 脚本。脚本当前引用了本机路径：

```text
.\dist\v2-nuitka\main.dist
.\icon.ico
.\installer
```

在其他机器上打包前，需要按本机实际目录调整这些路径。

安装包脚本会排除 `OnionProtocol_config.json`，避免把个人配置打进发行包。

## 日志与排错

### 崩溃日志

程序启动时会启用崩溃日志，默认写入：

```text
%LOCALAPPDATA%\OnionProtocol\logs\crash.log
```

如果出现窗口闪退、卡死或未捕获异常，优先查看该文件。

### 常见问题

| 问题 | 处理方式 |
| --- | --- |
| 启动提示未检测到 WinRAR | 安装 WinRAR，或确认 `WinRAR.exe` 位于常见安装路径 |
| 启动提示未检测到 7-Zip | 安装 7-Zip，或确认 `7z.exe` 位于常见安装路径 |
| 卡片/zipmod 深度解析失败 | 安装 `requirements_optional.txt` 中的可选依赖 |
| 3D 预览不可用 | 安装 `pyvista`、`pyvistaqt`、`vtk`，并确认显卡/驱动支持 |
| 大量文件操作后列表未刷新 | 在卡片浏览器中手动刷新或重新选择目标文件夹 |
| 打包/解包空间不足 | 更换临时目录或输出目录所在磁盘，确保有足够剩余空间 |
| 中文显示异常 | 确认文件以 UTF-8 保存；历史源码中仍有部分乱码文案待修复 |

## 开发注意事项

- 不要提交个人配置文件 `OnionProtocol_config.json`。
- 不要提交大型本地索引、压缩包、构建产物或临时输出目录。
- `tfm _reference/` 是参考源码目录，通常不要纳入提交。
- 文件操作大多通过后台 worker 执行，修改时注意 QThread 生命周期和取消逻辑。
- 删除撤销目前不是自动还原回收站项目，只会提示用户从回收站恢复。
- 资源浏览器的收藏夹/最近位置当前主要是运行时状态，持久化仍可继续完善。
- 冲突处理主要覆盖顶层冲突，深层文件夹内部冲突仍按任务级策略处理。

## 许可证

请查看 [LICENSE](LICENSE)。
