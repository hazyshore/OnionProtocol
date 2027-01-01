[洋葱协议 OnionProtocol](../README.md) · [功能与教程](../README.md#features) · [下载 V3 预览版](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.5)

# 不启动恋活游戏，怎么预览角色卡、换装和调整材质？

洋葱协议 V3 的完整预览版带有独立 Unity 播放器。无需启动游戏主程序，但渲染角色仍需读取你本机的游戏资源和相应的 Mod。

## 打开第一张卡

1. 下载 [V3 安装版](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.5/OnionProtocol.V3.Setup-3.0.0-pre.5.exe) 或 [免安装 ZIP](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.5/OnionProtocol.V3.0.0-pre.5-win-x64.zip)。使用 ZIP 时完整解压，保留 `unity-preview` 和 `tools`。
2. 在「游戏启动台」或「软件设置」指定游戏根目录，确保程序能识别游戏和资源目录。
3. 打开「卡片浏览器」，点击角色卡，在卡面大图右侧选择「3D 角色预览」。
4. 观察预览栏。若显示 `KK → KKS`，说明原卡属于 KK，当前使用 KKS 资源。跨版本预览在内存中转换，不会写回原卡。

![选择室外鞋后，从本机 Mod 中搜索并试穿](../resources/readme/onionprotocol-v3-outfit-preview.png)

## 先试穿，再决定保存什么

- 想**试穿整套衣服**时，把服装卡 PNG 拖到模型上。想恢复原样时，选「衣装 → 还原卡内衣装」。
- 想**只换一个部件**时，进入「换装 → 编辑搭配」，选择衣物、发型或饰品，再从本机 Mod 搜索候选。例如，点「室外鞋」即可只换鞋。
- **调整贴图与颜色**时，打开「材质」，在层级中选中物体，调整主色或替换贴图，用「对比原材质」检查效果。
- **保存结果**前先选格式。只想保留衣装和饰品时导出服装卡。要保留角色改动时另存角色卡，保留原件。

还可以切换光影、背景，或用 MMD 面板查看动作效果。请使用有权使用的动作文件。

## 外观和游戏里不一样？

先[查缺失 Mod](missing-mods.md)，再确认游戏方向、头模和 Shader。部分插件需要完整的 Maker 或 Studio 环境，独立预览的效果可能不同。查看[插件兼容说明](../tools/unity_preview/CHAINLOADER.md)后，只授权可信插件。

---

[常见问题](faq.md) · [反馈问题](https://github.com/hazyshore/OnionProtocol/issues/new/choose) · [返回项目首页](../README.md)
