[洋葱协议 OnionProtocol](../README.md) · [功能与教程](../README.md#features) · [下载 V3 预览版](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.4)

# 洋葱协议常见问题 · 恋活 KK / KKS 工具箱

## 恋活有什么工具能同时管理人物卡、Mod 和插件？

洋葱协议（OnionProtocol，也写作 Onion Protocol）是一款 Windows x64 桌面工具。可以在同一个程序里查看 KK、KKS 卡片，检查缺失的 ZipMod，试穿衣装，提取 Studio 角色，并管理 BepInEx 插件。想按任务选工具，可看[四款工具对比](compare.md)。

## 下载哪个文件？为什么 GitHub 的 Latest 和 README 版本不同？

[V2.3.0](https://github.com/hazyshore/OnionProtocol/releases/tag/v2.3.0) 是稳定版，[V3.0.0-pre.4](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.4) 是预览版。想使用本文介绍的独立 3D 预览，选择 V3 的 [安装程序](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.4/OnionProtocol.V3.Setup-3.0.0-pre.4.exe) 或 [免安装 ZIP](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.4/OnionProtocol.V3.0.0-pre.4-win-x64.zip)。GitHub 自动生成的 Source code 压缩包不包含编译好的桌面程序。

使用 ZIP 时先把整个压缩包解压到新目录，再运行 `OnionProtocol.V3.exe`。V3 需要 WebView2 Runtime。Pre.4 没有代码签名，可下载[校验清单](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.4/SHA256SUMS.txt)，在下载目录用 PowerShell 运行下面的命令，按文件名核对结果。

```powershell
Get-FileHash -Algorithm SHA256 .\OnionProtocol.V3.0.0-pre.4-win-x64.zip
```

## 软件包含游戏、角色卡或整合包吗？

不包含。截图里的卡片和 Mod 属于演示环境。请使用自己有权使用的资源，分享时遵守原作者的分发条件。

## 只有 KKS，可以预览 KK 人物卡吗？

可以。完整 V3 预览版可以使用本机另一款游戏的资源。看到 `KK → KKS` 表示用 KKS 资源显示 KK 卡，期间原卡不会被改写。若要另存目标游戏格式，请看[角色卡转换教程](card-conversion.md)。

## 为什么角色与卡面看起来不同？

卡面是一张图片，3D 预览则用本机资源重建模型。先[检查缺失和重复的 Mod](missing-mods.md)，再确认当前游戏方向、头模和着色器。若只在游戏里显示正常，可能涉及 Maker、Studio 或专用插件。可提交[兼容性反馈](https://github.com/hazyshore/OnionProtocol/issues/new?template=02-compatibility.yml)。

## 查缺 Mod 要会员吗？为什么下载了还显示缺失？

本地索引、依赖检查和从本机仓库复制可补项不需要云端会员 Key。云端下载需要有效会员 Key、可用额度及已收录的资源。保存到外部仓库或卡片目录后，游戏不一定能直接读取。先看下载记录中的实际位置，再[复查这一批卡](batch-mods.md)。

## 扫描未引用的 Mod 后能全部删掉吗？

不建议。扫描只能覆盖所选范围和可解析的卡片。先检查遗漏目录和「无法判断」项，再分批归档、回到游戏验证。详见[重复项与未引用 Mod 整理](mod-cleanup.md)。

## 为什么我的界面没有卡片关联网络？

主分支包含预览版发布后加入的功能。卡片关联网络根据共同使用的 Mod 展示卡片之间的关系。下载前可查看[各版本的更新记录](https://github.com/hazyshore/OnionProtocol/releases)。需要体验主分支功能时，可参考[源码构建说明](../README.md#build)。

## 如何反馈问题？

打开[问题表单](https://github.com/hazyshore/OnionProtocol/issues/new/choose)，填写洋葱协议版本、游戏环境和复现步骤。附上错误前后的几行日志即可。请移除会员 Key、用户名、私人路径和带签名的下载地址，无需上传原卡或插件文件。

---

[反馈问题](https://github.com/hazyshore/OnionProtocol/issues/new/choose) · [返回项目首页](../README.md)
