[洋葱协议 OnionProtocol](../README.md) · [功能与教程](../README.md#features) · [下载 V3 预览版](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.4)

# 恋活怎么查缺 Mod？从一张人物卡定位缺失的 ZipMod

角色载入后发型变了、衣服不见了，先检查卡片记录了哪些 Mod，再看游戏实际能读取哪些文件。下面以一张角色卡 PNG 为例。

1. 打开「软件设置」，核对 KK 或 KKS 的游戏目录、游戏 Mods 和外部 Mod 仓库路径。
2. 到「Mod 仓库」点击「建立全局索引」。手动移动或替换过大量文件后，建议重新建立索引。
3. 在「卡片浏览器」选中卡片，选择「发送到队列 → 发送至检查队列」。也可以直接把 PNG 拖进「Mod 缺失补全」。
4. 点击「检查卡片」，选中一条记录查看依赖详情。**GUID** 是 Mod 的标识，可用于查找文件名已经改变的资源。

![角色卡详情中列出已安装的依赖和重复 GUID](../resources/readme/onionprotocol-v3-card-details.png)

## 看懂结果

| 看到的状态 | 下一步 |
| --- | --- |
| 已安装 | 如果外观仍有差异，核对游戏版本、着色器和插件依赖。 |
| 仓库可补 | 外部仓库已有候选文件。核对后用「从本地仓库补齐」，再复查。 |
| 重复 GUID | 点击重复提示比较来源、版本和槽位。先判断哪份适用，再决定是否归档。 |
| 仓库未找到 | 确认扫描范围，导出仍缺失的 GUID 清单，或在已启用的云端服务中查询。 |

缺失报告只覆盖能从这张卡中识别的依赖。遇到 BepInEx 插件报错，可把卡片发送到插件检查，另行核对插件版本和依赖。

[一次处理整个文件夹](batch-mods.md) · [重复 Mod 怎么选](mod-cleanup.md)

---

[常见问题](faq.md) · [反馈问题](https://github.com/hazyshore/OnionProtocol/issues/new/choose) · [返回项目首页](../README.md)
