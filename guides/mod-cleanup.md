[洋葱协议 OnionProtocol](../README.md) · [功能与教程](../README.md#features) · [下载 V3 预览版](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.5)

# 恋活 Mod 太多，怎样整理重复和未引用的 ZipMod？

先分清两个问题。**重复 GUID** 表示多个文件声明了同一标识。**未引用** 表示在本次扫描范围内，工具没有找到使用它的卡片。两者都不足以单独判定文件可以删除。

![Mod 仓库提供全局索引、来源筛选、启用状态、归档和文件详情](../resources/readme/onionprotocol-v3-mod-library.png)

## 核对重复版本

1. 关闭游戏和 Studio，备份重要文件。到「软件设置」检查 Mods、外部仓库和保护目录。
2. 在「Mod 仓库」建立全局索引，打开「查看索引与兼容性」。按 GUID 搜索并核对每个候选的来源、版本与文件位置。
3. 对比内容和槽位。一个旧版本也可能提供新版没有的内容。不能确认时，保留文件，先用相关卡片测试。
4. 需要整理时先归档少量候选，保留恢复记录。再次检查受影响的卡片，确认衣装、角色和场景正常后再扩大范围。

## 检查未引用文件

把平时使用的角色卡、服装卡、场景卡及其他存放位置纳入检查范围，再点「扫描未引用 Mod」。只检查某一套卡时，其他目录、尚未保存的角色或插件仍可能用到这些资源。

不要把「无法判断」当作「没有引用」。优先保留官方包、受保护目录和依赖不明的文件。出现缺项时，从对应批次的归档记录恢复，再重建索引。

[检查缺失 Mod](missing-mods.md) · [批量复查](batch-mods.md)

---

[常见问题](faq.md) · [反馈问题](https://github.com/hazyshore/OnionProtocol/issues/new/choose) · [返回项目首页](../README.md)
