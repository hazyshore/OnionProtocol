[洋葱协议 OnionProtocol](../README.md) · [功能与教程](../README.md#features) · [下载 V3 预览版](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.4)

# KK 和 KKS 角色卡怎么互转？

只想看看另一版本的角色时，使用[跨版本预览](3d-preview.md)即可。如果需要给目标游戏保存一张实际的角色卡，再使用「角色卡编辑」。

![角色卡编辑页面中的转换、另存和编辑队列入口](../resources/readme/onionprotocol-v3-card-editor.png)

## 想保留原文件，优先用批量转换

1. 从「卡片浏览器」选中一张或多张角色卡，发送至编辑队列。
2. 打开「角色卡编辑 → 编辑队列」，核对列表。批量转换会处理**整个队列**，先移除本次不需要的卡。
3. 按目标游戏选择「批量转 KK」或「批量转 KKS」。选择输出父文件夹，再决定是否复制已是目标类型的卡、是否保留来源文件夹结构。
4. 点击「开始转换」。程序会新建任务文件夹保存结果，队列里的原卡保持原样。结束后查看转换、复制、跳过和失败数量，必要时核对 `conversion_record.csv`。

## 只转换当前卡片

单张「转换 KK/KKS」会显示转换方案，**确认后备份并覆盖当前卡片，未保存的编辑会重置**。需要保留原卡时，先另存一份，再确认编辑器当前打开的是副本。

转换格式不会安装目标游戏缺少的发型、服装或插件。导入前，建议在目标游戏环境下[重新检查 Mod](missing-mods.md)并用一张样本预览效果。

---

[常见问题](faq.md) · [反馈问题](https://github.com/hazyshore/OnionProtocol/issues/new/choose) · [返回项目首页](../README.md)
