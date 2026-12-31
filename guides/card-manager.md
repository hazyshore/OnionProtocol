[洋葱协议 OnionProtocol](../README.md) · [功能与教程](../README.md#features) · [下载 V3 预览版](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.4)

# 恋活角色卡管理 · 如何把散落的 KK / KKS 人物卡放在一起找？

用洋葱协议的「卡片浏览器」添加多个目录，就能在一个列表里查找角色卡、服装卡和场景卡。可以先保留原来的文件夹结构。

![浏览器左侧按游戏和目录分类，右侧可按修改时间排列缩略图](../resources/readme/onionprotocol-v3-card-browser.png)

## 从两个目录开始

1. 在「卡片浏览器」添加一个常用目录，例如游戏的 `UserData/chara/female`。扫描会包含子目录。
2. 再添加下载目录。用左侧文件夹树切换来源，或回到「全部卡片」跨目录搜索。
3. 先选 KK 或 KKS，再把类型限定为角色卡。记得角色昵称时可以直接搜索，不记得文件名时可按修改时间排序，调大缩略图。
4. 打开大图后，用左右方向键切换卡片，按 `T` 打标签，按 `1` 到 `5` 评分。可以新建一个标签页保留另一组筛选条件。

## 怎样避免整理时误删卡片？

看起来相同的卡面可能携带不同的角色数据。先用查重功能按文件大小和 SHA-256 分组，再核对保留位置。批量改名时先检查预览里有没有重名。

如果列表比预期少，清除游戏、类型、标签和评分筛选，确认是否包含子目录，再查看扫描进度。需要导入游戏时，建议先[检查卡片的 Mod 依赖](missing-mods.md)。

---

[常见问题](faq.md) · [反馈问题](https://github.com/hazyshore/OnionProtocol/issues/new/choose) · [返回项目首页](../README.md)
