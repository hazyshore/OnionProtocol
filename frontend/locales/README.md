# V3 桌面端多语言

主窗口、独立卡片窗口和 Go 原生对话框使用随程序嵌入的本地资源。语言偏好保存在 V3 的软件设置中。选择 system 时，程序在启动和选择时解析系统语言。独立窗口在重新获得焦点时同步。缺少翻译时依次使用英文、简体中文和控件的原始文案。

## 新增或修改文案

1. 在 zh-CN 下选择对应模块，添加语义明确的点分键。新模块需要登记在 [i18n.js](../i18n.js) 的 modules 中。保持六个语言目录的模块、键和参数一致。
2. 在其他语言中翻译完整句子。保留命名参数，允许按目标语言调整参数顺序。文件路径、角色名、GUID、用户输入和第三方数据只作为参数传入。
3. 静态标签使用 data-i18n。子节点由渲染器管理时，把该属性放在独立的文本元素上。提示、无障碍名称和占位符分别使用 data-i18n-title、data-i18n-aria-label 和 data-i18n-placeholder。
4. 动态标签使用 window.onionI18n.bind。需要拼装非 DOM 消息时使用 t。收到 onion:locale 事件后，按需重绘包含动态文案的控件，保留选区、草稿和任务状态。不要用显示文本充当保存值或判断条件。
5. 对完全由用户或插件提供的内容使用 data-onion-literal。控件的 value、文件名和用户数据不参与翻译。数字和日期展示可使用带 document.documentElement.lang 的 Intl 格式化器，存储格式保持不变。

```html
<button data-i18n="launcher.gl_save">保存设置</button>
```

```js
window.onionI18n.bind(label, "launcher.monitor", {number: 2}, "显示器 {number}");
```

## 旧模块兼容

各目标语言的 legacy.json 为仍输出简体中文的旧模块和原生对话框提供兼容查找。旧模板用 {v0}、{v1} 表示参数。简体中文直接使用原始文案。页面切换语言时，兼容层从节点记录的原文重新匹配。迁移旧控件时优先使用独立的语义键，避免增加依赖拼接结果的匹配规则。

仓库根目录的 locales 保留给旧版本和翻译复用工具。修改该目录不会直接更新 V3 的运行时资源。

## 验证

在项目根目录执行以下命令。静态检查使用 Python 3.10 以上和 Node 24，浏览器测试使用 Python Playwright 和 Chromium。

```powershell
python -X utf8 tools/check_locales.py
python -X utf8 frontend/tests/localization.py
go test ./internal/desktop -run 'TestResolveLanguage|TestLiveLanguageAndDialog|TestSoftwareNativeDialogLocale'
```

静态检查覆盖模块、重复键、空值、占位符、页面引用和旧文案提取结果。浏览器测试使用模拟数据验证主界面、语言切换及草稿保留。翻译质量、动态拼接和长文本布局还需要结合实际功能验证。
