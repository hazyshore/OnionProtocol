[洋葱协议 OnionProtocol](../README.md) · [功能与教程](../README.md#features) · [下载 V3 预览版](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.5)

# 恋活工具怎么选？洋葱协议、KKManager、KKTools 与 KK Library

选工具时，可以先想一件具体的事。你是想给游戏更新插件，还是想在导入人物卡之前试穿衣装？这两种任务用到的功能不同。

下表依据各项目的发布说明和使用文档整理。版本号标明资料范围，未做四款软件的同机实测。每行仅列出文档能确认的操作，没有列出的功能不代表该工具不支持。

| 工具与参考版本 | 适合先尝试的任务 | 可核对的操作 |
| --- | --- | --- |
| [洋葱协议 OnionProtocol V3.0.0-pre.5](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.5) | 查看角色的实际 3D 外观，再决定是否导入 | 在完整预览版中加载本机游戏资源，试穿衣装、调整材质并预览 MMD 动作。可检查卡片依赖、管理本地 Mod 和插件。[预览说明](3d-preview.md) · [版本说明](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.5) |
| [KKManager v1.12](https://github.com/IllusionMods/KKManager/releases/tag/v1.12) | 维护已安装的 ZipMod 和 BepInEx 插件 | 浏览已安装的文件及其信息，检查和安装更新，也可浏览角色卡和场景并拖入游戏。[项目说明](https://github.com/IllusionMods/KKManager/blob/v1.12/README.md) |
| [KKTools v0.9.1](https://github.com/galact-byte/KKTools/releases/tag/v0.9.1) | 整理卡片作者、编辑资料和打包分享 | 按作者分组、修正作者信息，检查缺失依赖，导出分享包，也可从场景里提取角色。[项目说明](https://github.com/galact-byte/KKTools/blob/v0.9.1/README.md) |
| [KK Library v0.1.0-beta.9.1](https://kklibrary.dev/) | 从大量 Studio 场景中筛选动画或找出场角色 | 查看场景是否有动画、播放时长和内嵌角色，检查缺失的 MOD，还能从角色卡提取衣装。[场景指南](https://kklibrary.dev/guide/scenes) · [角色卡指南](https://kklibrary.dev/guide/character-cards) · [依赖检查](https://kklibrary.dev/ja/guide/mods) |

## 已经在用 KKManager，怎么试用洋葱协议？

可以先沿用现有游戏目录，只添加一个小型卡片文件夹。建立本地索引，选一张熟悉的角色卡做[依赖检查](missing-mods.md)，再在[独立预览](3d-preview.md)中查看衣装与材质。这个流程不需要先搬动整个 Mod 仓库。

如果两个工具指向同一份 Mods 目录，请避免同时执行更新、归档或改名。完成文件操作后，再到另一个工具里刷新索引。

---

[常见问题](faq.md) · [反馈问题](https://github.com/hazyshore/OnionProtocol/issues/new/choose) · [返回项目首页](../README.md)
