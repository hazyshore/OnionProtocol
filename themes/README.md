# Onion Protocol themes

Theme files are JSON files. Put them in this folder or in the user theme folder opened from Software Settings.

All objects are optional. Missing values automatically fall back to the default dark theme.

Bundled examples:

- `default_dark.json`
- `default_light.json`
- `amber_dark.json`
- `amber_light.json`
- `blue_dark.json`
- `cyberpunk_2077.json`
- `death_stranding.json`
- `green_dark.json`
- `green_light.json`
- `nier_automata.json`
- `persona5.json`
- `pink_dark.json`
- `pink_light.json`
- `purple_dark.json`
- `purple_light.json`
- `slate_light.json`
- `teal_dark.json`
- `teal_light.json`

```json
{
  "schema_version": 2,
  "id": "my_theme",
  "name": "My Theme",
  "description": "Short text shown after the theme name in Software Settings.",
  "author": "Your Name",
  "version": "1.0",
  "palette": {
    "bg0": "#1e1f29",
    "surface0": "#242633",
    "text0": "#f8f8f2",
    "accent0": "#ff79c6"
  },
  "semantic": {
    "app_bg": "{palette.bg0}",
    "panel_bg": "{palette.surface0}",
    "text": "{palette.text0}",
    "accent": "{palette.accent0}"
  },
  "colors": {
    "queue_panel_bg": "#222431",
    "field_bg": "#1f2029",
    "field_border": "#343746",
    "text_value": "#B4D2FF",
    "accent_hover": "{semantic.accent}"
  },
  "fonts": {
    "family": "Microsoft YaHei",
    "mono_family": "Consolas, 'Cascadia Mono', 'Microsoft YaHei'",
    "size_base": 11,
    "size_title": 15,
    "weight_bold": 800,
    "weight_title": 900
  },
  "shape": {
    "radius_sm": 6,
    "radius_md": 8,
    "radius_lg": 14,
    "border_width": 1
  }
}
```

Use 3-digit or 6-digit hex colors such as `#123` or `#112233`.
Font sizes, font weights, radii, and border widths are integer values.

Schema 2 supports color references with braces:

- `{palette.name}`
- `{semantic.name}`
- `{colors.token}`
- existing short references such as `accent.primary`

`semantic` can use final color token names such as `app_bg`, `panel_bg`, `text`, and `accent`; those values are applied before the explicit `colors` object. Values in `colors` win when both define the same final token.

Button component styles:

```json
{
  "components": {
    "button": {
      "style": "cyberpunk_hard_edge",
      "background": "#101827",
      "text": "#00f0ff",
      "border": "#31415f",
      "left_border": "#00f0ff",
      "hover_background": "#171b0c",
      "hover_text": "#fcee0a",
      "pressed_background": "#05070d",
      "pressed_text": "#ff5a4f",
      "radius": 0,
      "border_width": 1,
      "left_border_width": 3
    },
    "primary_button": {
      "style": "cyberpunk_hard_edge",
      "background": "#fcee0a",
      "text": "#05070d",
      "border": "#fcee0a",
      "left_border": "#00f0ff",
      "right_border": "#ff003c",
      "left_border_width": 4,
      "right_border_width": 4,
      "radius": 0
    }
  }
}
```

`button` controls normal content buttons. `primary_button` controls buttons with `PrimaryActionButton`, including most main action buttons. Long-press circuit animation is still drawn by code, but it uses the primary button color tokens.

Schema 2 also accepts state groups for components. The loader normalizes these groups to the flat runtime tokens used by the app:

```json
{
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
      "shape": {
        "radius": 0,
        "border_width": 1
      },
      "left_border_width": 3
    }
  }
}
```

Available color tokens:

```text
app_bg
window_border
body_bg
sidebar_bg
sidebar_border
titlebar_bg
titlebar_border
titlebar_text
titlebar_subtitle
titlebar_muted
titlebar_button
titlebar_button_hover_bg
titlebar_logo_bg
titlebar_logo_border
page_title_text
page_title_glow
page_bg
panel_bg
queue_panel_bg
panel_border
panel_border_hover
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
queue_bg
queue_bg_deep
queue_border
queue_border_deep
queue_badge_bg
queue_badge_text
queue_badge_border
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
progress_bg
progress_fill
progress_text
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
resource_browser_selected_bg
resource_browser_selected_text
resource_browser_selected_count
resource_browser_selected_outline
text
text_strong
text_soft
text_muted
text_dim
text_nav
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
dark_text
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

Available font tokens:

```text
family
mono_family
size_tiny
size_small
size_base
size_control
size_nav
size_tab
size_title
size_window_button
size_heading
size_display
size_logo
weight_normal
weight_medium
weight_semibold
weight_nav
weight_bold
weight_title
```

Available shape tokens:

```text
radius_xs
radius_sm
radius_md
radius_lg
radius_xl
radius_pill
border_width
border_width_strong
border_width_accent
```
