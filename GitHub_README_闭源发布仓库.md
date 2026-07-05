# OnionProtocol

<div align="center">

**洋葱协议 · KK/KKS 角色卡、Mod 与分享包管理工具**

[![Platform](https://img.shields.io/badge/platform-Windows%2010%20%2F%2011%20x64-2f80ed)](#运行环境)
[![Release](https://img.shields.io/github/v/release/hazyshore/OnionProtocol?label=release)](https://github.com/hazyshore/OnionProtocol/releases/latest)
[![License](https://img.shields.io/badge/source-closed-orange)](#关于闭源)

</div>

OnionProtocol 是一个面向 **Koikatsu / Koikatsu Sunshine（KK/KKS）** 的 Windows 桌面工具箱，用来整理角色卡、场景卡、zipmod、本地 Mod 仓库、分享包和缺失依赖。

它的核心目标是把常见流程串起来：

```text
扫描卡片 -> 检查缺失 Mod -> 本地/云端补齐 -> 生成分享包 -> 导入分享包 -> 多人对账互补 Mod
```

## 关于闭源

本仓库是 OnionProtocol 的**公开发布与更新仓库**，用于提供安装包、版本清单、更新说明和使用入口。

当前 OnionProtocol **不开放源代码**。仓库中不会包含完整源码、构建脚本或私有服务端实现。如果你只想下载使用，请前往 [Releases](https://github.com/hazyshore/OnionProtocol/releases/latest) 获取最新版安装包。

## 下载

请从右侧或下方入口下载最新版：

- [Latest Release](https://github.com/hazyshore/OnionProtocol/releases/latest)
- [All Releases](https://github.com/hazyshore/OnionProtocol/releases)

下载 `OnionProtocol_Setup_*.exe` 后双击安装即可。首次启动后建议先配置 KK/KKS 游戏目录、Mod 仓库目录和压缩工具路径。

## 主要功能

### 卡片浏览器

- 扫描 KK/KKS 角色卡、服装/坐标卡、场景卡。
- 缩略图网格预览，支持搜索、筛选、标签、颜色标记。
- 支持复制、移动、删除、重命名、拖放整理。
- 可将卡片发送到 Mod 检查队列或分享队列。
- 可将选中卡片导入到对应游戏目录。

### 缺失 Mod 检查与补齐

- 从角色卡中提取 zipmod / UAR 依赖 GUID。
- 检查游戏 Mods、本地 Mod 仓库是否已存在依赖。
- 仓库可补的 Mod 可以复制到游戏 Mods 或卡片所在目录。
- 支持导出缺失清单，方便发给朋友互补。
- 支持 G 大整合 / 公共整合包基线排除，减少重复打包。

### Mod 仓库

- 扫描 KK Mods、KKS Mods 和自定义 Mod 仓库。
- 建立 GUID、名称、版本、作者、路径索引。
- 支持 GUID 搜索、索引状态查看、重复 GUID 检查。
- 支持导入别人发来的缺失清单，并从本机索引导出可提供的 zipmod。
- 支持按作者名整理 Mod、归档未引用 Mod 等维护功能。

### 分享整理导入

- 从卡片浏览器生成分享队列。
- 生成包含卡片和依赖 Mod 的分享包。
- 支持按角色分组、集中分类、仅分类不压缩。
- 导入别人分享包前可预览卡片、Mod、目标游戏和导入路径。
- 支持整理混合文件夹，自动区分角色卡、场景卡、服装卡、zipmod 和压缩包。

### 多人 Mod 离线对账

- 生成本机 `.opledger` Mod 持有账本。
- 导入朋友账本后分析“我缺什么、别人缺什么、哪些 Mod 只有某个人有”。
- 可按接收方导出缺失 Mod。
- 生成分享包时可自动跳过对方已有的 Mod。

### 角色卡编辑

- 读取角色卡基础信息和内部 MessagePack 数据。
- 可编辑姓名、昵称、注释、性格、生日等低风险字段。
- 支持替换外层 PNG 预览图。
- 支持另存、覆盖前备份和 KK/KKS 轻量转换。

### 场景卡工具

- 解析 KK/KKS Studio 场景卡头信息。
- 分析对象树、内嵌角色线索、疑似依赖。
- 支持提取场景内嵌角色。
- 可导出场景 JSON 和依赖 TXT。

### 解包、打包与 Onion 加密

- 支持 zip、rar、7z、分卷包、媒体伪装包等常见压缩结构。
- 支持密码列表、批量解包、队列管理。
- 支持伪装打包：素材池、分卷、恢复记录、压缩字典、伪装层数。
- 支持 Onion 专属加密包，将加密 payload 隐藏到媒体文件后。

### 主题、签到与辅助能力

- 内置多套亮色、暗色和游戏风格主题。
- 支持主题 JSON、主题文件夹和 `.optheme` 主题包。
- 支持 ZODGame、麻瓜屋签到和通知配置。
- 云端 Mod 补齐、QQ/Koishi OCR 查询、GUID/Shader 查询等能力按服务部署情况开放。

## 推荐第一次使用顺序

1. 打开软件设置，配置 KK / KKS 游戏根目录。
2. 确认 WinRAR 和 7-Zip 路径可用。
3. 设置 Mod 仓库目录，例如备用 zipmod 文件夹或整合包 Mods。
4. 设置资源浏览器缓存目录，推荐放在 SSD。
5. 进入 Mod 仓库，建立全局索引。
6. 进入卡片浏览器，扫描角色卡或场景卡文件夹。
7. 选中卡片发送到检查队列，检查缺失 Mod。
8. 本地能补的先补齐，本地找不到的再导出清单、找朋友互补或查询云端。
9. 需要分享时，把卡片发送到分享队列并生成分享包。

## 运行环境

- Windows 10 / 11 x64
- Koikatsu / Koikatsu Sunshine（KK/KKS）
- 建议安装或随软件携带 WinRAR、7-Zip

部分高级功能依赖本机环境、游戏目录、可选组件、网络服务或账号权限。资源解析、模型预览、云端补齐、OCR 和论坛签到等功能可能因环境不同而表现不同。

## 安全与隐私

- 软件配置会保存在本机，请不要公开分享包含 Cookie、会员 Key、路径或个人信息的配置文件。
- 导入、移动、删除、归档 Mod 前，建议先备份重要目录。
- 下载 Mod、分享包或安装包时，请确认来源可信。
- 如果系统提示未知发布者，请确认安装包来自本仓库 Releases 或可信发布渠道。

## 仓库内容

这个公开仓库通常只包含：

- `updates/`：软件更新清单。
- `Releases`：Windows 安装包与版本更新说明。
- `README.md`：项目介绍与下载说明。

源码、私有云端服务、构建脚本和内部开发文件不会在此仓库公开。

## 反馈

如果遇到问题，可以在发布页或项目反馈入口提供：

- 软件版本号。
- Windows 版本。
- 使用的是 KK 还是 KKS。
- 操作步骤。
- 错误截图或日志片段。

请不要公开上传包含 Cookie、会员 Key、个人路径、私有下载链接或付费内容的日志和配置文件。

