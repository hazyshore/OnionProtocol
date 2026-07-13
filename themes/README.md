# Onion Protocol 主题文件编写说明

主题文件是 JSON 文件。你可以把主题文件放在项目的 `themes/` 目录，也可以放在软件设置里打开的用户主题目录。

推荐做法：复制一个现有主题文件，改 `id`、`name`、`description`，再逐步改颜色和组件样式。

当前推荐格式是 `schema_version: 2`。旧的 `schema_version: 1` 仍然能加载，但新主题建议统一写 2。

## 已有主题

可以从这些文件复制一个作为起点：

- `default_dark.json`：默认深色主题
- `default_light.json`：蓝色浅色主题
- `amber_dark.json`
- `amber_light.json`
- `blue_dark.json`
- `cyberpunk_2077.json`
- `death_stranding.json`
- `green_dark.json`
- `green_light.json`
- `liquid_glass_aurora.json`：冰蓝极光液态玻璃主题
- `nier_automata.json`
- `persona5.json`
- `pink_dark.json`
- `pink_light.json`
- `purple_dark.json`
- `purple_light.json`
- `slate_light.json`
- `sunglasses_white.json`
- `teal_dark.json`
- `teal_light.json`

## 最小可用模板

这是一个最小但结构完整的 schema 2 主题：

```json
{
  "schema_version": 2,
  "id": "my_theme",
  "name": "我的主题",
  "description": "显示在软件设置主题名称后面的说明。",
  "author": "Your Name",
  "version": "1.0",
  "meta": {
    "preview": "",
    "tags": ["dark", "custom"]
  },
  "palette": {
    "bg0": "#10131a",
    "surface0": "#1a2030",
    "surface1": "#20283a",
    "text0": "#eef4ff",
    "text1": "#9aa8c0",
    "accent0": "#4da3ff",
    "danger0": "#ff4d6d",
    "border0": "#33405a"
  },
  "semantic": {
    "app_bg": "{palette.bg0}",
    "page_bg": "{palette.bg0}",
    "panel_bg": "{palette.surface0}",
    "queue_panel_bg": "{palette.surface1}",
    "text": "{palette.text0}",
    "text_muted": "{palette.text1}",
    "accent": "{palette.accent0}",
    "danger": "{palette.danger0}",
    "panel_border": "{palette.border0}"
  },
  "colors": {
    "field_bg": "#151b27",
    "field_border": "#40506c",
    "text_value": "#b9dcff",
    "button_bg": "#263247",
    "button_text": "#eef4ff",
    "button_border": "#52627f"
  },
  "shape": {
    "radius_sm": 6,
    "radius_md": 8,
    "radius_lg": 14,
    "border_width": 1,
    "panel_cut_corner_size": 0,
    "button_cut_corner_size": 0,
    "field_cut_corner_size": 0
  },
  "effects": {
    "card_title_glow": {
      "enabled": false,
      "color": "#000000",
      "radius": 14
    }
  },
  "components": {
    "card": {
      "background": "{semantic.panel_bg}",
      "border": "{semantic.panel_border}",
      "title_color": "{semantic.text}",
      "body_color": "{semantic.text_muted}",
      "radius": 8
    }
  }
}
```

## 字段总览

### `schema_version`

主题文件格式版本。新主题写：

```json
"schema_version": 2
```

### `id`

主题的唯一 ID。建议只用英文、小写、数字、下划线或短横线。

```json
"id": "blue_light"
```

### `name`

显示在软件设置里的主题名称。

```json
"name": "Blue Light"
```

### `description`

显示在主题名称后面的描述文字。

```json
"description": "蓝色浅色界面，强调路径与控件可读性。"
```

### `author` 和 `version`

给主题作者和主题版本用，方便以后分发和维护。

```json
"author": "Onion Protocol",
"version": "1.0"
```

### `meta`

主题附加信息。目前常用：

```json
"meta": {
  "preview": "",
  "tags": ["dark", "neon", "cut-corner"]
}
```

`tags` 不直接改变界面，只用于标记主题风格。

## 颜色系统

schema 2 推荐把颜色分三层：

1. `palette`：原始色板。
2. `semantic`：语义颜色。
3. `colors`：最终控件 token。

最终生效顺序是：

```text
默认深色主题 < semantic < colors < components
```

也就是说，`colors` 里写了同一个 token，会覆盖 `semantic` 写入的值；`components` 里写了组件颜色，会继续覆盖对应的全局 token。

### `palette`

`palette` 是色板，可以随便命名。它不直接绑定控件，只是给后面引用。

```json
"palette": {
  "bg0": "#05070d",
  "surface0": "#0d1320",
  "cyan": "#00f0ff",
  "yellow": "#fcee0a",
  "red": "#ff003c"
}
```

适合放：

- 背景色
- 卡片色
- 主色
- 强调色
- 危险色
- 边框色

### `semantic`

`semantic` 是语义颜色。它可以引用 `palette`，也可以直接写颜色。

```json
"semantic": {
  "app_bg": "{palette.bg0}",
  "panel_bg": "{palette.surface0}",
  "text": "#e8f8ff",
  "text_value": "{palette.cyan}",
  "accent": "{palette.yellow}",
  "danger": "{palette.red}"
}
```

如果 `semantic` 的 key 是最终颜色 token，比如 `app_bg`、`panel_bg`、`text`、`accent`，程序会自动把它写入最终颜色表。

也可以用一些短语义名：

```json
"semantic": {
  "surface": "#242633",
  "text_primary": "#f8f8f2",
  "border": "#303448"
}
```

这些会映射到常用 token：

- `surface` -> `panel_bg`
- `surface_alt` -> `queue_panel_bg`
- `text_primary` -> `text`
- `text_secondary` -> `text_soft`
- `border` -> `panel_border`
- `border_hover` -> `panel_border_hover`
- `border_focus` -> `field_border_focus`

### `colors`

`colors` 是最终颜色 token。这里写的值会直接影响界面。

```json
"colors": {
  "app_bg": "#05070d",
  "page_bg": "#05070d",
  "panel_bg": "#0d1320",
  "field_bg": "#080d18",
  "text": "#e8f8ff",
  "text_value": "#00f0ff",
  "accent": "#fcee0a"
}
```

如果你只是想快速改主题，可以先只改 `colors`。如果你要做很多主题，建议使用 `palette` + `semantic`，以后更好维护。

## 颜色引用写法

schema 2 支持引用已有颜色：

```json
"accent": "{palette.yellow}"
```

可用引用：

- `{palette.name}`：引用 `palette` 里的颜色。
- `{semantic.name}`：引用 `semantic` 里的颜色。
- `{colors.token}`：引用最终颜色 token。
- `accent.primary`：兼容旧的短引用。

示例：

```json
{
  "palette": {
    "blue": "#2563eb"
  },
  "semantic": {
    "accent": "{palette.blue}"
  },
  "colors": {
    "field_border_focus": "{semantic.accent}",
    "primary_button_bg_start": "{semantic.accent}"
  }
}
```

颜色值支持 3 位或 6 位十六进制：

```json
"accent": "#09f"
```

等价于：

```json
"accent": "#0099ff"
```

## 形状系统

`shape` 控制圆角、边框宽度、缺角大小。

```json
"shape": {
  "radius_xs": 2,
  "radius_sm": 6,
  "radius_md": 8,
  "radius_lg": 14,
  "radius_xl": 16,
  "window_radius": 16,
  "radius_pill": 22,
  "border_width": 1,
  "border_width_strong": 2,
  "border_width_accent": 3,
  "panel_cut_corner_size": 0,
  "button_cut_corner_size": 0,
  "field_cut_corner_size": 0
}
```

常用字段：

- `radius_sm`：输入框、小控件圆角。
- `radius_md`：按钮、普通卡片圆角。
- `radius_lg`：大区域圆角。
- `window_radius`：主程序窗口外四角圆角；硬边主题可写 `0`。
- `border_width`：普通边框宽度。
- `panel_cut_corner_size`：卡片缺角大小。
- `button_cut_corner_size`：按钮缺角大小。
- `field_cut_corner_size`：输入框缺角大小。

缺角大小写 `0` 就是不启用缺角。

## 效果系统

`effects` 控制发光等视觉效果。

```json
"effects": {
  "card_title_glow": {
    "enabled": true,
    "color": "#8c2020",
    "radius": 9
  },
  "card_body_glow": {
    "enabled": false,
    "color": "#000000",
    "radius": 14
  },
  "page_title_glow": {
    "enabled": true,
    "color": "{semantic.danger}",
    "radius": 8
  },
  "nav_hover_glow": {
    "enabled": true,
    "color": "{semantic.accent}",
    "radius": 16
  },
  "nav_checked_glow": {
    "enabled": true,
    "color": "{semantic.accent}",
    "radius": 16
  }
}
```

可用效果：

- `card_title_glow`：卡片标题发光。
- `card_body_glow`：卡片内容文字发光。
- `page_title_glow`：页面大标题发光。
- `nav_hover_glow`：左侧菜单 hover 发光。
- `nav_checked_glow`：左侧菜单选中发光。

如果不想发光，写：

```json
"enabled": false
```

## 组件系统

`components` 用来覆盖某一类控件。它比 `colors` 更精确。

例如，全局按钮文字是白色，但你想让普通按钮在某个主题里变成蓝色，就改：

```json
"components": {
  "button": {
    "text": "#00f0ff"
  }
}
```

当前重点组件：

- `card`：卡片。
- `button`：普通按钮。
- `primary_button`：主操作按钮，对应 `PrimaryActionButton`。
- `input`：输入框、路径框、下拉框一类输入控件。
- `sidebar`：左侧菜单。
- `window_controls`：右上角窗口控制按钮。

### 卡片 `components.card`

```json
"card": {
  "style": "hard_edge",
  "background": "#0d1320",
  "queue_background": "#060a12",
  "border": "#253149",
  "hover_border": "#00f0ff",
  "title_color": "#ff5a4f",
  "body_color": "#00f0ff",
  "cut_corner_size": 22,
  "radius": 4,
  "border_width": 1
}
```

常用字段：

- `background`：普通卡片背景。
- `queue_background`：文件队列、密码列表这类卡片背景。
- `border`：边框颜色。
- `hover_border`：hover 时边框颜色。
- `title_color`：卡片标题文字颜色。
- `body_color`：卡片内容文字颜色。
- `cut_corner_size`：缺角大小。
- `radius`：圆角。
- `border_width`：边框宽度。

#### 液态玻璃卡片

主题级“假液态玻璃”不做真实背景模糊，而是用半透明底色、斜向高光、边缘亮线和柔和阴影模拟玻璃质感。写法如下：

```json
"card": {
  "style": "liquid_glass",
  "normal": {
    "bg": "{palette.glass}",
    "queue_bg": "{palette.glass}",
    "border": "{palette.border}"
  },
  "hover": {
    "border": "{palette.blue}"
  },
  "shape": {
    "radius": 12,
    "border_width": 1,
    "cut_corner_size": 0
  },
  "glass": {
    "enabled": true,
    "tint_color": "{palette.glass}",
    "hover_tint_color": "{palette.blue_soft}",
    "highlight_color": "#ffffff",
    "shadow_color": "{palette.glow_blue}",
    "rim_color": "#ffffff",
    "alpha": 0.34,
    "highlight_alpha": 0.42,
    "shadow_alpha": 0.10,
    "rim_alpha": 0.46,
    "hover_boost": 0.08
  }
}
```

`glass` 字段说明：

- `enabled`：是否启用卡片自绘玻璃效果。
- `tint_color`：玻璃主体底色。
- `hover_tint_color`：hover 时叠加的轻微亮色。
- `highlight_color`：左上区域高光颜色。
- `shadow_color`：右下柔和阴影/染色。
- `rim_color`：边缘亮线颜色。
- `alpha`：玻璃主体不透明度。
- `highlight_alpha`：高光强度。
- `shadow_alpha`：阴影/染色强度。
- `rim_alpha`：边缘亮线强度。
- `hover_boost`：hover 时额外提亮强度。

如果想做干净的雾面玻璃，而不是发光/折射玻璃，可以把 `highlight_alpha`、`shadow_alpha`、`rim_alpha` 和 `hover_boost` 都设为 `0`，只保留 `alpha`。

### 普通按钮 `components.button`

普通按钮包括界面里的大多数普通 `QPushButton`。

```json
"button": {
  "style": "soft",
  "background": "#263247",
  "text": "#eef4ff",
  "hover_background": "#31405a",
  "hover_text": "#ffffff",
  "pressed_background": "#1d2638",
  "pressed_text": "#ffffff",
  "border": "#52627f",
  "hover_border": "#6f84aa",
  "pressed_border": "#4da3ff",
  "disabled_background": "#202633",
  "disabled_text": "#7f8aa0",
  "radius": 8,
  "border_width": 1
}
```

赛博朋克硬边按钮示例：

```json
"button": {
  "style": "cyberpunk_hard_edge",
  "background": "#101827",
  "text": "#00f0ff",
  "border": "#31415f",
  "left_border": "#00f0ff",
  "hover_background": "#171b0c",
  "hover_text": "#fcee0a",
  "hover_border": "#fcee0a",
  "hover_left_border": "#fcee0a",
  "pressed_background": "#05070d",
  "pressed_text": "#ff5a4f",
  "pressed_border": "#ff5a4f",
  "pressed_left_border": "#ff5a4f",
  "left_border_width": 3,
  "font_weight": 700,
  "padding_vertical": 6,
  "padding_horizontal": 13,
  "radius": 0,
  "border_width": 1
}
```

### 主操作按钮 `components.primary_button`

主操作按钮是 `PrimaryActionButton`，通常用于“开始”“扫描”“导入”“整理”等更重要的操作。

```json
"primary_button": {
  "style": "gradient",
  "background": "#2563eb",
  "background_end": "#60a5fa",
  "text": "#ffffff",
  "hover_background": "#1d4ed8",
  "hover_background_end": "#3b82f6",
  "pressed_background": "#1e40af",
  "pressed_background_end": "#2563eb",
  "border": "#2563eb",
  "hover_border": "#1d4ed8",
  "disabled_background": "#d7e0ee",
  "disabled_text": "#7b879a",
  "radius": 8,
  "border_width": 1
}
```

赛博朋克硬边主按钮示例：

```json
"primary_button": {
  "style": "cyberpunk_hard_edge",
  "background": "#fcee0a",
  "background_end": "#fcee0a",
  "text": "#05070d",
  "hover_background": "#fff75a",
  "hover_background_end": "#fcee0a",
  "pressed_background": "#c8bd00",
  "pressed_background_end": "#b9ae00",
  "border": "#fcee0a",
  "hover_border": "#00f0ff",
  "pressed_border": "#ff003c",
  "left_border": "#00f0ff",
  "right_border": "#ff003c",
  "left_border_width": 4,
  "right_border_width": 4,
  "font_weight": 900,
  "radius": 0,
  "border_width": 1
}
```

长按按钮的电子纹路动画仍然由代码绘制，但会读取主按钮颜色 token。

### 输入框 `components.input`

```json
"input": {
  "background": "#080d18",
  "background_alt": "#0b1020",
  "hover_background": "#101827",
  "focus_background": "#101827",
  "text": "#00f0ff",
  "border": "#33415f",
  "hover_border": "#00f0ff",
  "focus_border": "#fcee0a",
  "placeholder": "#6f87a6",
  "cut_corner_size": 0,
  "radius": 3,
  "border_width": 1
}
```

常用字段：

- `background`：普通背景。
- `background_alt`：备用背景。
- `hover_background`：hover 背景。
- `focus_background`：获得焦点背景。
- `text`：输入文字颜色。
- `border`：边框。
- `hover_border`：hover 边框。
- `focus_border`：焦点边框。
- `placeholder`：占位文字颜色。

### 左侧菜单 `components.sidebar`

```json
"sidebar": {
  "background": "#0a0d16",
  "border": "#1a2235",
  "text": "#dbefff",
  "hover_text": "#00f0ff",
  "selected_text": "#fcee0a",
  "selected_hover_text": "#fcee0a",
  "hover_background": "#111827",
  "selected_background": "#162033",
  "selected_hover_background": "#1c2942",
  "selected_border": "#00f0ff",
  "hover_icon": "#00f0ff",
  "selected_icon": "#fcee0a"
}
```

### 窗口控制按钮 `components.window_controls`

控制右上角最小化、最大化、关闭按钮。

```json
"window_controls": {
  "text": "#7de7ff",
  "border": "#090d18",
  "hover_background": "#101827",
  "hover_text": "#00f0ff",
  "hover_border": "#00f0ff",
  "pressed_background": "#171500",
  "pressed_text": "#fcee0a",
  "pressed_border": "#fcee0a",
  "close_hover_background": "#ff003c",
  "close_hover_text": "#05070d",
  "close_hover_border": "#fcee0a",
  "close_pressed_background": "#7a0818",
  "close_pressed_text": "#fcee0a",
  "close_pressed_border": "#ff003c"
}
```

## 组件状态组写法

schema 2 支持更清晰的状态组写法。比如普通按钮可以这样写：

```json
"components": {
  "button": {
    "style": "cyberpunk_hard_edge",
    "normal": {
      "bg": "{semantic.panel_bg}",
      "text": "{palette.cyan}",
      "border": "#31415f",
      "left_border": "{palette.cyan}"
    },
    "hover": {
      "bg": "#171b0c",
      "text": "{palette.yellow}",
      "border": "{palette.yellow}",
      "left_border": "{palette.yellow}"
    },
    "pressed": {
      "bg": "#05070d",
      "text": "#ff5a4f",
      "border": "#ff5a4f"
    },
    "disabled": {
      "bg": "#111827",
      "text": "#5c6476",
      "border": "#263854"
    },
    "shape": {
      "radius": 0,
      "border_width": 1
    },
    "left_border_width": 3
  }
}
```

程序会把它转换成运行时使用的扁平字段：

- `normal.bg` -> `background`
- `normal.text` -> `text`
- `normal.border` -> `border`
- `hover.bg` -> `hover_background`
- `hover.text` -> `hover_text`
- `hover.border` -> `hover_border`
- `pressed.bg` -> `pressed_background`
- `pressed.text` -> `pressed_text`
- `disabled.bg` -> `disabled_background`
- `disabled.text` -> `disabled_text`
- `shape.radius` -> `radius`
- `shape.border_width` -> `border_width`

新主题建议使用状态组写法，可读性更好。

## 字体字段

主题系统目前仍然支持 `fonts`，但一般不建议主题修改字号。主题最好只负责颜色、边框、圆角、缺角、阴影、发光等视觉样式。

如果确实要写字体，可以参考：

```json
"fonts": {
  "family": "Microsoft YaHei",
  "mono_family": "Consolas, 'Cascadia Mono', 'Microsoft YaHei'",
  "weight_normal": 500,
  "weight_medium": 600,
  "weight_semibold": 700,
  "weight_nav": 760,
  "weight_bold": 800,
  "weight_title": 900
}
```

不建议在普通主题里改这些字号字段：

- `size_tiny`
- `size_small`
- `size_base`
- `size_control`
- `size_nav`
- `size_tab`
- `size_title`
- `size_window_button`
- `size_heading`
- `size_display`
- `size_logo`

## 主题包：壁纸与内置字体

主题除了写成单个 `.json` 文件，还可以做成"主题包"，把壁纸图片和字体文件一起打包。加载器同时支持三种形式：

1. **单文件 `.json`**：放在 `themes/` 或用户主题目录，和以前完全一样。
2. **文件夹式**（开发/本地用）：一个文件夹里放 `theme.json` 加资源子目录，例如：

   ```text
   my_theme/
   ├── theme.json
   ├── wallpapers/
   │   └── bg.jpg
   └── fonts/
       └── MyFont.ttf
   ```

3. **`.optheme` 压缩包**（分享用）：把上面那个文件夹打成 zip 再改后缀为 `.optheme`。加载时会自动解压到缓存目录复用，所以图片和字体能被正常读取。

文件夹和 `.optheme` 里的 `theme.json` 字段写法与单文件主题完全一致，只是多了 `background` 块和字体文件声明，并且这两类资源用**相对路径**（相对于包根目录）。

### `background`：整窗壁纸

`background` 是可选块。不写它（或老主题没有它）时，行为和以前一样，没有壁纸。

```json
"background": {
  "image": "wallpapers/bg.jpg",
  "fit": "cover",
  "overlay_color": "#05070d",
  "overlay_opacity": 0.35,
  "surface_alpha": 0.10,
  "titlebar_alpha": 0.70,
  "panel_alpha": 0.55,
  "field_alpha": 0.82,
  "display_alpha": 0.72,
  "card_alpha": 0.60
}
```

字段说明：

- `image`：壁纸图片相对路径（相对包根目录）。文件不存在时自动忽略壁纸，不报致命错误。
- `fit`：缩放方式，目前固定 `cover`（铺满裁切，按比例放大后居中裁切，不变形）。
- `overlay_color`：壁纸上的蒙版颜色，留空时默认用 `app_bg`。
- `overlay_opacity`：蒙版不透明度（0–1）。值越大壁纸越暗，文字越清楚。
- `surface_alpha`：最外层窗口与正文容器背景的不透明度。`0` 表示完全透出壁纸。
- 页面容器背景（`page_bg`，也就是卡片之间那层底色）在壁纸激活时会固定为透明，不需要每个主题单独处理。
- `titlebar_alpha`：主标题栏背景的不透明度。不写时默认为 `1.0`，保持不透明；适合壁纸主题单独做半透明标题栏。
- `panel_alpha`：卡片、侧边栏、队列面板背景的不透明度。如 `0.55` 是半透明毛玻璃感。
- `field_alpha`：输入框、路径框、下拉框、搜索框这类可输入区域的不透明度。不写时默认为 `1.0`，保持不透明。
- `display_alpha`：日志、报告、队列、表格、信息面板这类大面积显示区域的不透明度。不写时默认为 `1.0`，保持不透明。
- `card_alpha`：缺角卡片（自绘背景）的不透明度。

所有 `*_opacity` / `*_alpha` 都会被夹到 `[0, 1]`。壁纸激活时，上面那些背景 token 会自动从纯色转成半透明 `rgba`，让壁纸透出来；没有壁纸时这些 token 保持原样。

### 页面背景 token、转场与动态

除了旧的单个 `background`，主题也可以定义可复用的页面背景 token。旧 `background` 会继续作为全局回退；某个页面没有配置背景时，会自动回退到旧 `background`。

```json
{
  "background_tokens": {
    "calm_blue": {
      "image": "wallpapers/blue.jpg",
      "overlay_color": "{colors.app_bg}",
      "overlay_opacity": 0.38,
      "surface_alpha": 0.06,
      "titlebar_alpha": 0.62,
      "panel_alpha": 0.58,
      "field_alpha": 0.86,
      "display_alpha": 0.74,
      "card_alpha": 0.62,
      "transition": "slide_soft",
      "motion": "mouse_float"
    }
  },
  "background_transitions": {
    "slide_soft": {
      "type": "slide_fade",
      "duration_ms": 420,
      "direction": "from_right",
      "distance": 42,
      "easing": "out_cubic"
    }
  },
  "background_motions": {
    "mouse_float": {
      "type": "mouse_parallax",
      "amount": 16,
      "smooth": 0.12,
      "zoom_safe_area": 1.06
    }
  },
  "page_backgrounds": {
    "unpack_pack": "calm_blue",
    "settings": {
      "token": "calm_blue",
      "image": "wallpapers/settings.jpg",
      "overlay_opacity": 0.52
    }
  }
}
```

支持的转场：

- `crossfade`：交叉淡入淡出。
- `slide_fade`：位移 + 淡入淡出。
- `zoom_fade`：轻微缩放 + 淡入淡出。

支持的动态：

- `mouse_parallax`：跟随鼠标轻微浮动。
- `slow_drift`：无交互时缓慢漂移。

数值会自动限制在安全范围内：`duration_ms` 80-2000，`distance` 0-160，`amount` 0-60，`zoom_safe_area` 1.0-1.2。

可用页面 key：

```text
unpack_pack
card_browser
koi_editor
koi_share
koi_zipmod
koi_mod_maker
koi_scene
checkin
log
settings
about
```

### 包内自带字体

主题包可以携带 `.ttf` / `.otf` 字体文件，运行时用 `QFontDatabase` 注册，这样**不依赖用户系统是否已安装该字体**。在 `fonts` 块里用文件声明：

```json
"fonts": {
  "family_file": "fonts/MyFont.ttf",
  "mono_family_file": "fonts/MyMono.ttf"
}
```

说明：

- `family_file` / `mono_family_file` 是字体文件相对路径（相对包根目录）。
- 注册成功后，程序会读取字体文件里的**真实 family 名**回填到 `fonts.family` / `fonts.mono_family`，所以一般不用再手写 `family`。
- 字体文件声明只影响 family，**不会改字号**（主题依然禁止改字号）。
- 文件缺失或注册失败时只记日志、自动回退到系统字体，不会崩。
- 切换主题时会回收上一个主题注册的字体，避免冲突。

## 富文本角色与文字特效

主题可以定义富文本角色和文字特效。第一版主要用于页面标题、页面副标题、标题栏页面标题和标题栏页面副标题，不会全局替换普通文字。

```json
{
  "rich_text_roles": {
    "page_title_plain": {
      "color": "text_strong",
      "font_weight": "weight_title"
    },
    "page_title_emphasis": {
      "color": "accent_alt",
      "font_weight": "weight_title",
      "effect": "soft_neon"
    }
  },
  "text_effects": {
    "soft_neon": {
      "fill": "accent_alt",
      "outline": {"color": "app_bg", "width": 1},
      "glow": {"color": "accent_alt", "radius": 14, "layers": 2, "alpha": 0.62},
      "gradient": {"from": "text_strong", "to": "accent_alt", "direction": "horizontal"},
      "animation": {"type": "breath", "intensity": 0.18, "speed": 1.0}
    }
  },
  "rich_text": {
    "page.unpack_pack.title": [
      {"text": "解包 / ", "role": "page_title_plain"},
      {"text": "打包", "role": "page_title_emphasis"}
    ],
    "page.unpack_pack.subtitle": [
      {"text": "解包、伪装打包与分卷处理", "role": "page_title_plain"}
    ]
  }
}
```

`rich_text` 的 key 规则：

```text
page.<页面key>.title
page.<页面key>.subtitle
```

片段字段：

- `text`：显示文本，会自动转义，不会当作 HTML。
- `role`：引用 `rich_text_roles`。
- `color`、`font_weight`、`effect`：可直接覆盖 role。
- `italic`、`underline`：布尔值。

文字特效字段：

- `outline`：描边。
- `glow`：多层发光。
- `gradient`：渐变填充。
- `animation`：支持 `breath`、`shine`、轻量 `glitch`。当前 `glitch` 强度会限制到 0.35。

建议用语义化 role，例如 `page_title_emphasis`，不要把 role 命名为 `blue_text`。这样以后做多语言时，同一段“强调文本”可以在不同语言里换位置、换译文，但继续引用同一个视觉角色。

### 在设置页加载主题包

设置页的"加载文件"按钮已支持 `.json` 和 `.optheme`。把主题包（文件夹或 `.optheme`）放进 `themes/` 或用户主题目录后，点"刷新"也会出现在下拉列表里。

## 常用颜色 token 速查

### 应用背景与标题栏

```text
app_bg
window_border
body_bg
page_bg
titlebar_bg
titlebar_border
titlebar_text
titlebar_subtitle
titlebar_muted
titlebar_button
titlebar_button_border
titlebar_button_hover_bg
titlebar_button_hover_text
titlebar_button_hover_border
titlebar_button_pressed_bg
titlebar_button_pressed_text
titlebar_button_pressed_border
titlebar_close_hover_bg
titlebar_close_hover_text
titlebar_close_hover_border
titlebar_close_pressed_bg
titlebar_close_pressed_text
titlebar_close_pressed_border
titlebar_logo_bg
titlebar_logo_border
```

### 卡片、面板、队列

```text
panel_bg
queue_panel_bg
panel_border
panel_border_hover
queue_bg
queue_bg_deep
queue_border
queue_border_deep
queue_badge_bg
queue_badge_text
queue_badge_border
```

### 输入框、选择、下拉框

```text
field_bg
field_bg_alt
field_hover_bg
field_focus_bg
field_disabled_bg
field_border
field_border_hover
field_border_focus
selection_bg
selection_text
placeholder_text
disabled_text
combo_popup_bg
combo_popup_text
combo_selected_bg
combo_selected_text
combo_open_bg
combo_open_text
combo_open_border
combo_arrow_bg
combo_arrow_hover_bg
combo_arrow_open_bg
combo_arrow_border
```

### 按钮

```text
button_bg
button_bg_hover
button_bg_pressed
button_text
button_hover_text
button_pressed_text
button_border
button_border_hover
button_disabled_bg
button_disabled_text
primary_button_text
primary_button_bg_start
primary_button_bg_end
primary_button_hover_start
primary_button_hover_end
primary_button_pressed_start
primary_button_pressed_end
primary_button_border
primary_button_border_hover
primary_button_disabled_bg
primary_button_disabled_text
primary_button_hint_text
primary_button_progress_start
primary_button_progress_mid
primary_button_progress_end
```

### 复选框、进度条

```text
progress_bg
progress_fill
progress_text
slider_track
slider_fill
slider_handle
slider_handle_hover
slider_handle_border
checkbox_text
checkbox_disabled_text
checkbox_indicator_bg
checkbox_indicator_border
checkbox_indicator_hover_bg
checkbox_indicator_hover_border
checkbox_checked_bg
checkbox_checked_border
checkbox_checked_hover_bg
checkbox_checked_hover_border
```

### 左侧菜单

```text
sidebar_bg
sidebar_border
nav_bg_hover
nav_bg_checked
nav_bg_checked_hover
nav_border_checked
nav_text_hover
nav_text_checked
nav_text_checked_hover
nav_icon_hover
nav_icon_checked
nav_glow_hover
nav_glow_checked
text_nav
```

### 文字

```text
text
text_strong
text_soft
text_muted
text_dim
text_value
text_value_soft
path_text
text_title
report_text
card_title_text
card_body_text
card_title_glow
card_body_glow
form_label_text
dark_text
```

### 强调色与状态色

```text
accent
accent_hover
accent_soft
accent_soft_hover
accent_alt
accent_alt_2
success
success_text
warning
danger
```

### 标签页、表格、弹窗、滚动条

```text
tab_pane_bg
tab_bg
tab_hover_bg
tab_border
table_bg
table_bg_alt
table_text
table_border
table_grid
table_header_bg
table_header_text
table_header_border
table_selection_bg
table_selection_text
table_corner_bg
dialog_bg
dialog_panel_bg
dialog_text
dialog_text_muted
dialog_border
scrollbar_bg
scrollbar_handle
```

### 资源浏览器

```text
resource_browser_selected_bg
resource_browser_selected_text
resource_browser_selected_count
resource_browser_selected_outline
resource_browser_thumb_border
resource_browser_thumb_hover_border
resource_browser_thumb_selected_border
```

缩略图边框建议：

- `resource_browser_thumb_border` 不要和 `resource_browser_thumb_selected_border` 使用同一个颜色。
- `resource_browser_thumb_hover_border` 和 `resource_browser_thumb_selected_border` 应保持区分，避免 hover 与选中状态看起来一样。
- `resource_browser_thumb_border` 不要和页面背景、卡片背景、选中底色相同。
- `resource_browser_thumb_selected_border` 要和背景、选中底色保持明显区分。

## 可用形状 token

```text
radius_xs
radius_sm
radius_md
radius_lg
radius_xl
window_radius
radius_pill
radius_slider_track
radius_slider_handle
radius_scrollbar
border_width
border_width_strong
border_width_accent
panel_cut_corner_size
button_cut_corner_size
field_cut_corner_size
```

## 做一个新主题的推荐流程

1. 复制一个最接近目标风格的主题文件。
2. 改 `id`、`name`、`description`、`author`、`version`。
3. 先改 `palette`，确定整体色板。
4. 再改 `semantic`，把色板分配到背景、文字、强调色、边框。
5. 用 `colors` 补齐具体控件。
6. 用 `components.card`、`components.button`、`components.input` 等处理特殊组件。
7. 如果主题有强风格，比如赛博朋克、游戏 HUD、拟物材质，再加 `effects` 和 `shape`。
8. 启动软件，在设置页切换主题，检查按钮、路径框、下拉框、弹窗、表格、资源浏览器。

## 常见问题

### 主题没出现在设置页

检查：

- 文件后缀是不是 `.json` 或 `.optheme`，或文件夹里是否有 `theme.json`。
- JSON 语法有没有错误。
- `id` 是否为空。
- 文件是否放在 `themes/` 或用户主题目录。

### 某个颜色没有变化

可能原因：

- 改错 token。
- 组件级 `components` 覆盖了全局 `colors`。
- 某个控件还有单独的 QSS 或代码绘制逻辑。

处理方式：

1. 先查这个控件属于 `card`、`button`、`primary_button`、`input`、`sidebar` 还是 `window_controls`。
2. 如果是普通颜色，优先改 `colors`。
3. 如果只想改某类控件，改 `components`。

### 引用颜色失败

引用要写完整：

```json
"accent": "{palette.yellow}"
```

不要写成：

```json
"accent": "palette.yellow"
```

虽然部分旧短引用仍能兼容，但新主题建议统一加 `{}`。

### 浅色主题看不清

浅色主题最容易出问题的是：

- `button_text`
- `button_hover_text`
- `disabled_text`
- `placeholder_text`
- `combo_selected_text`
- `table_text`
- `dialog_text`
- `path_text`

这些文字颜色要比背景明显更深。

### 深色主题切回后样式没恢复

通常是某个控件被代码单独 `setStyleSheet()` 写死了。需要检查对应页面或控件代码，让它也读取主题 token。

## 验证命令

改完主题系统或主题文件后，可以运行：

```powershell
python -m compileall app ui tests
python -m unittest discover -s tests
```

只改 JSON 主题文件时，通常重点是启动软件实际切换主题检查视觉效果。
