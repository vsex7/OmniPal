# 编写和分享自定义 profile

profile 是一个 JSON 文件，描述一套快捷键习惯。内置的 `windows`、`mac`、`omarchy` 在仓库的 `profiles/` 里，自己写的放在 `~/.config/omnipal/profiles/`（可用 `OMNIPAL_USER_PROFILES_DIR` 改位置）。和内置模式同 id 的自定义 profile 会覆盖内置的。

## 最快的起步：从内置模式改

```bash
omni-profile export mac -o my-mac.json   # 导出一份作为模板
# 编辑 my-mac.json
omni-profile import my-mac.json --id my-mac
```

## 文件结构

```json
{
  "id": "my-mac",
  "name": "我的 Mac 习惯",
  "description": "在 mac 模式基础上把截图改到 Super+Shift+S",
  "version": "1.0.0",
  "window_mode": "floating",
  "display": { "icon": "◆", "brief": "MY", "color": "#d8dee9" },
  "bindings": [
    { "action": "close_window",      "mod": "SUPER",       "key": "Q" },
    { "action": "screenshot_region", "mod": "SUPER SHIFT", "key": "S" },
    { "action": "forward_shortcut",  "mod": "SUPER",       "key": "W", "forward": "CTRL W" },
    { "action": "app_launcher",      "mod": "SUPER",       "key": "space", "arg": "walker" }
  ]
}
```

- `id`：小写字母、数字、`-` 和 `_`，第一个字符必须是字母或数字，最长 32 位，不能和已有模式重名（除非导入时加 `--force`）。
- `window_mode`：可选，支持 `"tiled"`、`"scrolling"` 或 `"floating"`（当全局窗口策略为 `follow-profile` 时生效；未指定时默认平铺）。
- `display.brief`：模式指示器上显示的短名。
- `bindings`：每条把一个动作绑到一个组合键上。
  - `mod`：修饰键，空格分隔，如 `SUPER`、`SUPER SHIFT`、`SUPER CTRL`、`SUPER ALT`（导入与校验会自动把 `WIN`/`MOD4`/`LOGO` 归并为 `SUPER`，`CONTROL` 归并为 `CTRL`）。
  - `key`：Hyprland 的按键名，如 `Q`、`space`、`Left`、`comma`、`slash`。
  - `arg`：可选。对执行命令类的动作（如 `app_launcher`、`file_manager`），用它替换默认命令。
  - `forward`：仅当 `action` 为 `forward_shortcut` 时使用，指定转发给当前窗口的组合键（如 `"CTRL W"`；终端窗口会自动改发 `Ctrl+Shift`）。
  - `when_apps` / `fallback_action`：可选（仅用于 `forward_shortcut`）。`when_apps` 限制转发仅在指定应用分组（`"browser"` / `"editor"`）或类名/前缀（如 `"code"`、`"jetbrains-*"`）生效；未命中时可执行 `fallback_action`（如 `cycle_workspace_layout`），否则透传/不动作。

同一个组合键不能绑两次，导入时会被拒绝。此外：
- **系统保护键位**：`Super+Space`（Omarchy 菜单）与 `Super+I`（Omarchy 4.5+ / 4.6 输入法切换）受底层系统保护，自定义 Profile 不得占用或覆盖，否则导入会直接报错。
- **全局固定入口**：`Super+Ctrl+/`（速查表）、`Super+Alt+I`（控制中心）、`Super+Alt+O`（多任务概览）由 OmniPal 全局注入，无论哪种模式下均始终生效，自定义 Profile 不得覆盖。
- **只读展示动作（`display_only`）**：`schema/actions.json` 中标记 `"display_only": true` 的 Omarchy 4.5+ / 4.6 原生动作（如 `omarchy_quake`、`omarchy_input_method`、`omarchy_workspace_layout`）仅用于速查表展示，不可在 Profile `bindings` 中绑定。

## 可用的动作

窗口：`close_window` `maximize_window` `restore_window` `toggle_floating` `minimize_window` `toggle_desktop` `move_window_monitor_left` `move_window_monitor_right` `cycle_workspace_layout` `toggle_dock`

贴靠：`snap_left` `snap_right` `snap_top` `snap_bottom` `snap_center` `snap_third_left` `snap_third_right` `snap_third_center` `snap_two_thirds_left` `snap_two_thirds_right` `snap_top_left` `snap_top_right` `snap_bottom_left` `snap_bottom_right` `snap_layouts` `snap_undo`

应用和系统：`app_launcher` `file_manager` `lock_screen` `screenshot_region` `screenshot_fullscreen` `screenshot_interactive` `clipboard_history` `emoji_picker` `forward_shortcut`

工作区与切换：`task_view` `app_switch_next` `app_switch_prev` `workspace_next` `workspace_prev`

OmniPal：`cheat_sheet` `omni_settings`

完整说明见 `schema/actions.json`（共 47 个标准动作）。

## 分享给别人

1. `omni-profile export my-mac -o my-mac.json`，导出时会自动去掉内部字段。
2. 把文件发到 GitHub Gist 或仓库的 Discussions，附一句这套键位适合谁。
3. 对方运行 `omni-profile import my-mac.json`。

## 导入别人的 profile 前

带 `arg` 的绑定按下时会执行一条命令。导入时会把这些命令全部列出来让你确认，请逐条看清楚，看到 `curl ... | sh` 这类下载并执行的命令就不要导入。脚本里批量导入必须显式加 `--yes`。
