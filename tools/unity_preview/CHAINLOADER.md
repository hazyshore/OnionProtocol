# 独立预览的 BepInEx 兼容层

运行 [Start-V3-Preview.cmd](../../Start-V3-Preview.cmd)，选中 KK 或 KKS 的角色卡，进入「插件 → Unity 插件」。面板可见时每 5 秒检查一次文件路径、大小和修改时间。有变化时重新读取元数据。「新增或更新」只列出本次打开角色期间新发现的文件。首次进入时已经安装的插件在「全部用途」里。文件时间和大小均未变化时可用「重新扫描」。

勾选「本次」后应用。勾选「默认」可让下次开卡自动加载同一文件。替换 DLL 后必须重新勾选，原文件的授权不会转移。依赖、分组和默认值由预览器管理。插件以当前用户权限运行，独立进程并非安全沙箱，请仅选择可信文件。游戏里的插件开关和配置文件不随预览选项变化。

## 加载流程

1. 桌面端静态读取本机插件，按每个 BepInEx 入口的进程限制和最低版本检查依赖。KK 匹配桌面版 Koikatu、Koikatsu 和 Koikatsu Party，KKS 匹配 KoikatsuSunshine。只为用户选中的文件及随选择勾选的依赖准备副本。路径、游戏版本、文件摘要共同决定勾选标识。
2. 播放器重新校验副本，使用本机 BepInEx 5 的 Chainloader.Initialize、PluginInfos、ManagerObject、配置和日志。保留原版配置目录隔离。PreviewChainloader.cs 改编自 [BepInEx v5.4.23.5 的 Chainloader.Start](https://github.com/BepInEx/BepInEx/blob/57f1fb859bd4d0264cd2a59074d0e96c6a492a33/BepInEx/Bootstrap/Chainloader.cs)，含 [Utility.TopologicalSort](https://github.com/BepInEx/BepInEx/blob/57f1fb859bd4d0264cd2a59074d0e96c6a492a33/BepInEx/Utility.cs) 源码，另对照 [v5.4.22](https://github.com/BepInEx/BepInEx/tree/f5644f5d7f901281bee99c7359c5986d992f50d7)。版权归 Bepis，随附 [MIT 许可](UnityPreview/Assets/Resources/BepInEx-LICENSE.txt)。目录遍历改为已校验清单，按入口去重、检查冲突和依赖，隔离循环。没有启动游戏的预加载器，也没有执行原版 Start 的全目录扫描。
3. 已有的专用适配向注册表提供所支持模块的标识和版本。部分只有 API、没有运行中的插件实例。需要访问完整插件实例的扩展仍可能失败。CharacterEvents 使用当前卡片的 ChaControl、真实扩展数据和衣装，注册控制器，发送重载和衣装事件。游戏控制器容器保持非激活状态，未模拟实际游玩、存档、Maker 或 Studio 生命周期。
4. 游戏基础库按固定摘要校验。KK 使用 Mono.Cecil 将已验证的 Assembly-CSharp 内存副本中旧版 Texture2D 图片方法迁移至 ImageConversion。索引由 offline/index_image_calls.ps1 针对固定版本生成。预览器不会修改游戏目录。

## 不同版本的插件

已验证的 BepInEx 5 和专用组件可直接使用。其他版本会列在「插件 → Unity 插件 → 待确认信任」中。逐项核对文件名、程序集版本和路径，悬停查看完整 SHA-256。只勾选来源可信的组件，点击「应用更改」后会保存授权并重新载入预览。全选插件和联动分组不会授予组件信任。可在「组件信任」里取消单项授权或撤销此游戏的全部组件授权。

授权仅对当前游戏类型、文件绝对路径和内容有效。替换或移动未经预验证的 DLL 后需重新确认。专用组件优先使用标准路径，找不到时会在插件目录中查找唯一同名 DLL。核心库仍从 core 读取。无需额外下载兼容包。缺少游戏基础库、BepInEx 主版本不符、同名冲突或接口不兼容时，授权也无法让组件正常工作。

播放器按实际方法参数选择 BepInEx 5 初始化方式、KKAPI 事件、MaterialEditor 材质属性和 ColorCorrector 泛光接口。材质和动态骨骼依赖角色 API，色彩校正可独立启动。核心库故障仍会影响依赖该环境的插件。单个入口的异常会记录在该入口下，原生崩溃或进程退出可能中断整次预览。

## 如何理解结果

- 「可尝试启动」通过了部分静态检查。运行期仍可能缺少游戏对象、外部资源或依赖。
- 「程序集已载入」仅表示库可用。「入口已启动」表示在启动观察时间内没有发现该入口失败。鼠标悬停可查看每个入口的状态。
- 「部分启动」保留该 DLL 的可用入口。例如 OverlayMods 运行两个角色模块，跳过两个 Maker GUI。
- 「异常」包括进程不适用、预加载补丁、原生库、缺少依赖或版本不匹配，以及本次启动失败。角色事件通过也不能单独证明插件视觉效果、长期行为、界面或回写与游戏相同。

## 离线回归

- 运行 Go 的 TestUnityLocalInventoryAudit，指定 ONION_PLUGIN_AUDIT 输出目录、ONION_KK_BEPINEX 和 ONION_KKS_BEPINEX 安装目录、ONION_METADATA_HOST 元数据工具。只生成目录清单。
- 用 test_embed.py 的 --plugins --local-fixture --bepinex-core <BepInEx.dll> 和 --player-dir 运行独立窗口测试。检查初始扫描后加入的 DLL、依赖自动勾选、禁用和重新开卡。
- offline/test_preview_chain.py 使用本地导出的 card1 场景和临时生成的测试插件。可传 --legacy-kk 检查旧版适配，或逐项传 --trust TOKEN 测试已人工核对的本机文件。覆盖真实注册表、Harmony 回调、依赖版本、循环、冲突、进程过滤、控制器和事件顺序。
- offline/preview_plugin_matrix.py 使用审计清单和显式指定的可信文件名或文件键。每个用例在新的独立播放器中运行，可以用逗号组合插件。报告保留进程启动结果与事件记录。请勿批量执行来源未确认的插件。
