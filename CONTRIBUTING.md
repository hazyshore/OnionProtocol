# 参与洋葱协议

欢迎反馈问题、补充兼容性信息、修订翻译或提交代码。只要能描述清楚遇到了什么，就可以参与。请先阅读[社区行为准则](CODE_OF_CONDUCT.md)。

## 选择反馈入口

先在 [Issues](https://github.com/hazyshore/OnionProtocol/issues?q=is%3Aissue) 搜索错误关键词、插件名或 Mod GUID，已关闭的讨论也可能有解决办法。遇到相同问题时，直接在原帖补充版本和复现差异。

| 想反馈的内容 | 使用的表单 |
| --- | --- |
| 软件崩溃、卡住、文件操作异常或结果错误 | [故障报告](https://github.com/hazyshore/OnionProtocol/issues/new?template=01-bug.yml) |
| 特定卡片、Mod、插件或跨版本预览出现异常 | [兼容性反馈](https://github.com/hazyshore/OnionProtocol/issues/new?template=02-compatibility.yml) |
| 希望新增能力或简化现有步骤 | [功能建议](https://github.com/hazyshore/OnionProtocol/issues/new?template=03-feature.yml) |
| 安装、配置或操作上遇到困难 | [使用求助](https://github.com/hazyshore/OnionProtocol/issues/new?template=04-question.yml) |
| 界面翻译、使用说明或构建文档有误 | [文档与翻译](https://github.com/hazyshore/OnionProtocol/issues/new?template=05-documentation.yml) |

### 提供能复现问题的信息

1. 从「关于」记录完整版本号。源码运行时请附上 `git rev-parse --short HEAD` 的输出，方便区分同为开发版的不同构建。
2. 写下从哪个页面开始、点击了什么、预期出现什么、实际发生了什么。若涉及写入、移动或删除，请在文件副本上测试。已经发生数据损失时，请停止重复操作，先保留现场。
3. 从「运行日志」复制出错前后的几行。复现预览问题时，请注明卡片类型、原卡所属游戏，以及预览栏显示的加载方向，例如 `KK → KKS`。

**公开内容请先脱敏。** 用 `<游戏目录>`、`<用户名>` 代替真实路径中的私人信息，移除会员 Key、令牌、网盘提取码、签名链接和无关截图。通常只需提供文件类型、版本和 GUID。请勿上传游戏本体、未授权的卡片、Mod 包或插件 DLL。

如怀疑存在可被利用的安全漏洞，请勿公开利用步骤或敏感样本。可从软件「关于 → 加入 QQ 群」私信管理员，先说明影响范围并商定私下沟通方式。

## 提交 Pull Request

1. Fork [hazyshore/OnionProtocol](https://github.com/hazyshore/OnionProtocol)，从最新的 `main` 创建工作分支。涉及大规模重构、文件格式或默认行为的修改，建议先开 Issue 讨论影响范围。
2. 一次集中解决一个问题。功能修改与大批量格式化尽量分开。修改生成文件时，请一并说明源文件和生成方法。
3. 运行与改动相关的检查。修复缺陷时，尽量补一个能在旧版本复现问题的测试。涉及卡片和 Mod 文件处理时，也请检查取消、重名和写入失败后的原文件状态。
4. 向本仓库的 `main` 提交 PR。说明改动原因、验证步骤、结果和未覆盖的环境。有关联 Issue 时使用 `#编号` 引用。界面修改可附脱敏的前后截图。

### 本地开发和验证

桌面端使用 Go、Wails 和内嵌前端。Windows x64 环境需要 Go 1.24.6 或更高版本及 WebView2 Runtime。先退出正在运行的 V3，再运行仓库根目录的 `Start-V3-Preview.cmd`。已有实例会被直接唤起，可能看不到刚改的界面。

在仓库根目录用 PowerShell 选择适合本次改动的命令。只改文档时，核对链接、示例和 Markdown 预览即可。

| 改动范围 | 建议检查 |
| --- | --- |
| Go 后端、桌面入口和资源嵌入 | 先设置 `$env:CGO_ENABLED = '0'`，再运行 `go test -tags production ./...` |
| 前端交互 | 安装 Python Playwright 和 Chromium 后，选择 `frontend/tests/` 下的相关脚本，例如 `python frontend/tests/card_network.py` |
| 角色渲染与材质 | `node --test tools/model-*.test.mjs` |
| 角色读取器与动作解析 | `python -m unittest discover -s tools/unity_preview/offline -p 'test_*.py'` 和 `python -m unittest discover -s tools/unity_preview -p 'test_motion_reader.py'` |
| 本地化 | 对照 [语言目录说明](locales/README.md) 和 [术语表](locales/GLOSSARY.md)，核对键名、占位符和界面显示 |

完整 Unity 预览版的依赖和构建步骤见 [README](README.md#build)。缺少特定游戏或硬件时，请在 PR 里写明未验证的部分。

### 提交前检查

- 用 `git status --short` 和 `git diff --cached` 检查提交范围，用 `git diff --cached --check` 检查空白问题。排除本机配置、缓存、密钥、真实用户数据和无关构建产物。
- 只提交有权贡献的内容。引入第三方代码、字体、模型或图标时，请提供原始来源、版本、许可和必要的署名文件。
- 桌面客户端原创代码和文档采用 [MITNC-1.1](LICENSE) 源码公开许可。机器人插件及其他单独声明许可的组件沿用各自条款。请确认你的贡献可按对应组件的许可分发。
