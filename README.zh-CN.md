[English](README.md) | **简体中文**

<p align="center"><img src="docs/assets/banner.png" alt="OmniPal" width="100%"></p>

# OmniPal

把 Windows / macOS 的桌面习惯一键带到 Omarchy（Hyprland）：快捷键覆写只在运行时内存生效，不碰你现有的 Hyprland 配置；偏好与工作区布局同步完全可逆，随时一键还原或彻底卸载。外加当前工作区放射轮盘概览、Windows 11 风格可视化窗口贴靠、无标题栏 `48px` 梯田外侧图标胶囊（`omni.cascade-badges`）、Omarchy 4.5+ / 4.6 原生 Dock 协同与设置中心。

<p align="center"><img src="docs/assets/demo-cascade.gif" alt="演示：48px 浮动梯田与 omni.cascade-badges 外侧程序图标" width="85%"></p>
<p align="center"><em>48px 无标题栏浮动梯田 + <code>omni.cascade-badges</code>：点击任意外侧图标直接置顶切窗，鼠标原地不跳转。</em></p>

<p align="center"><img src="docs/assets/demo-snap.gif" alt="演示：Win11 风格贴靠布局选择器与一键梯田" width="85%"></p>
<p align="center"><em>Win11 风格贴靠布局选择器（<code>Win+Z</code>）与一键工作区梯田（<code>omni-profile snap cascade</code>）。</em></p>

## 安装

```bash
git clone https://github.com/vsex7/OmniPal.git
cd OmniPal && bash scripts/install.sh
```

最低要求 **Omarchy 4.5.0**，并兼容 **Omarchy 4.6** 的原生 Dock 和标题栏接口。安装脚本会通过 `omarchy-version` / `pacman -Q omarchy(-dev)` / `$OMARCHY_PATH/version` 检测版本（兼容 `dev` 开发版与 `4.5 == 4.5.0`）。版本过旧会拒绝安装。无法检测时会给出警告并继续安装，装好后可运行 `omni-profile doctor` 查看版本检测结果。

安装脚本会把 6 个无内部软链接的插件目录（共享资产从 `plugins/shared/` 同步为字节一致的普通文件）挂载到 `~/.config/omarchy/plugins/`，并在图形会话在线时通过官方命令 `omarchy-shell -q shell rescanPlugins`、`omarchy plugin enable` 与 `omarchy bar put omni.mode-indicator --section right` 自动启用，绝不直接编辑 `shell.json`。装好后不要移动这个目录。卸载请运行 `bash scripts/uninstall.sh`，会执行完整 Teardown 并删掉安装时加上的所有受管文件。

## 快速上手

装好后不需要记命令，四步直接用：
1. **选习惯**：首次打开会自动弹出上手指南，直接选 `Windows 11`、`macOS` 或 `Omarchy 原生` 立即生效。
2. **试动作**：按一个你最顺手的快捷键（如 `Super+D` 显示桌面、`Super+方向键` 贴靠窗口）。
3. **查键位**：随时按 `Super+Ctrl+/` 打开速查表（支持按住修饰键实时高亮，以及 `Win` / `Cmd` / `⌘` 别名搜索）。
4. **随时切回原生**：左键点顶栏模式指示器轮转模式，右键随时切回「Omarchy 原生模式」或调整窗口策略、标题栏与 Dock。

## 命令行用法

```bash
omni-profile switch windows   # Windows 11 习惯（Super+D 显示桌面、Super+Alt+V 剪贴板历史等）
omni-profile switch mac       # macOS 习惯（Super+Alt+D 切换 Dock、Super+H 最小化、Cmd→Ctrl 转发等）
omni-profile restore          # 回到 Omarchy 原生键位（保留固定入口）
omni-profile restore --teardown  # 完整清理：同时解绑固定入口并强制还原所有工作区布局
omni-profile cheatsheet       # 当前模式的快捷键（可加 --with-omarchy 并排查看原生特性）
omni-profile doctor           # 出问题时先跑这个（含硬件平台智能模式推荐）
omni-profile desktop          # 显示桌面 / 最小化当前工作区所有窗口，再次按下还原
omni-profile snap cascade     # 将当前工作区全部普通窗口设为浮动并按 48px 梯田排布
omni-profile window focus --no-warp -- <addr>  # 聚焦并置顶浮动窗口，保持鼠标原地不跳转
omni-profile titlebars toggle # 切换窗口标题栏（状态自动持久化记忆，重启自动恢复）
omni-profile unpin            # 解除窗口置顶/固定（Super+O）
omni-profile window-policy set follow-profile   # 窗口策略：follow-profile 跟随模式 / tiled 平铺 / scrolling 滚动 / floating 浮动
omni-profile floating-size set golden           # 浮动窗口比例：native 原生 / golden 边长黄金比 / silver 现代白银比 / area-golden 面积黄金比
omni-profile rules toggle <类名>                # 启用或停用某条按应用自动切换规则
```

日常快捷切换与策略控制都可在状态栏（`omni.mode-indicator`）完成：左键单击轮转模式；右键快捷面板提供模式切换、窗口策略、浮动窗口比例、速查表、首次使用引导、贴靠布局、概览、窗口标题栏、Dock 栏自动隐藏、还原 Omarchy 原生模式、健康诊断与打开设置入口。控制中心（`omni.settings`，`Super+Alt+I`）则聚焦配置持久化开关与按应用自动切换规则管理。在快捷面板或设置里还原回「Omarchy 原生模式」即执行 `omni-profile restore`。

### 窗口策略、浮动比例与标题栏记忆

- **窗口策略与浮动比例**：默认为「跟随模式」，每个模式文件里的 `window_mode`（`tiled` 平铺 / `scrolling` 滚动 / `floating` 浮动）决定该模式下工作区的布局。`omni-profile window-policy set tiled|scrolling|floating` 直接委托 Omarchy 4.5+ / 4.6 原生 `o.workspace_mode` 切换并按白名单同步 `~/.local/state/omarchy/workspace-layouts/<ws_id>.lua`，切回或退出时遍历恢复所有被修改的工作区；`omni-profile floating-size set native|golden|silver|area-golden` 可统一设置浮动窗口比例，新开浮动窗口按 `48px` 对角梯田排布（`-96..+96` 5 步循环），并在工作区右上角外侧显示程序图标胶囊（`omni.cascade-badges`），悬停展开标题、点击直接置顶且不跳转鼠标。开启配置持久化时窗口策略与浮动比例一并记住。
- **窗口标题栏记忆**：通过 `omni-profile titlebars on|off|toggle` 或状态栏右键菜单切换窗口标题栏开关状态；该状态与模式一并持久化记录于 `~/.config/omnipal/persistence.json`，在系统重启、守护进程重连或配置重载（`hyprctl reload`）时全自动精准恢复。

## 固定入口（所有模式通用）

无论当前是哪个模式（包括 Omarchy 原生模式），下面三个组合键都由引擎注入，模式文件不能改它们：

| 组合键 | 打开 |
|---|---|
| `Super+Ctrl+/` | 快捷键速查表（原生模式下直接展示 Omarchy 4.5+ / 4.6 原生与智能体快捷键） |
| `Super+Alt+I` | OmniPal 控制中心 |
| `Super+Alt+O` | 概览（当前工作区放射轮盘窗口切换器） |

它们都不占用 Omarchy 默认快捷键。各模式自己的别名（如 Windows 模式的 `Super+Tab` 概览、macOS 模式的 `Super+Up` 概览）照常可用（Omarchy 4.5+ / 4.6 原生预留 `Super+I` 为输入法切换，OmniPal 控制中心统一使用固定组合键 `Super+Alt+I`，并在受保护键位表中锁定 `Super+Space` 与 `Super+I` 严禁覆盖）。定义在 `schema/fixed_bindings.json`，`scripts/check_consistency.py` 会拒绝把这些组合键绑到其他动作的模式文件。

## 包含什么

- **三套习惯模式**：
  - **Windows**（`profiles/windows.json`，19 项覆盖）：`Alt+F4` 关闭窗口、`Super+D` 显示桌面、`Super+方向键` 贴靠、`Super+Shift+Left/Right` 跨显示器移动窗口、`Super+E` 文件管理器、`Super+Alt+V` 剪贴板历史（保留 `Super+V` 给 Omarchy 原生通用粘贴）、`Print` 交互式截图、`Super+Z` 贴靠布局选择器、`Super+Tab` 概览。
  - **macOS**（`profiles/mac.json`，43 项覆盖）：`Super+Ctrl+Q` 锁屏、`Super+Ctrl+F` 最大化/全屏、`Super+Shift+3/4` 截图、`Super+Alt+D` 切换 Dock 自动隐藏、`Super+M` / `Super+H` 最小化窗口、`Super+Ctrl+Space` Emoji 选择器、`Super+Tab` / `Super+Shift+Tab` 当前工作区内切窗、22 项基于纯 Hyprland Lua 脉冲的智能 `Cmd→Ctrl` / 浏览器导航转发（全局 `W`/`T`/`Shift+T`/`F`/`Z`/`Shift+Z`/`S`/`R`/`N`/`1`–`9` 终端自动改发 `Ctrl+Shift`；按窗口分流 `L` 浏览器地址栏 / 非浏览器切工作区布局、`P` 浏览器与编辑器、`[`/`]` 浏览器前进后退）。
  - **Omarchy 原生模式**（`profiles/omarchy.json`，0 项覆盖）：完全还原系统原生键位，零覆盖。
- **Omarchy 4.5+ / 4.6 智能体与原生协同**：
  - 快捷键速查表（`Super+Ctrl+/` 或 `omni-profile cheatsheet --with-omarchy`）深度集成 Omarchy 4.5+ / 4.6 核心能力展示：Quake 智能体终端（`Super+~`）、Superwhisper 语音输入（`Alt+Space`）、输入法切换（`Super+I`）、工作区布局循环（`Super+L`）、窗口最小化到 Dock（`Super+M`）、系统菜单（`Super+Space`）、壁纸切换器（`Super+Ctrl+Space`）等。
  - 原生应用自主尺寸保护：`Monologue`、`Omacut`、`Signed`、`Disktree` 等原生应用纳入 `OWN_SIZE_CLASSES` 白名单。
- **硬件平台智能探测**：`omni-profile doctor` 自动探测系统硬件平台（DMI 厂商与 Apple Silicon 设备树），在 Apple 设备推荐 `mac` 模式，在通用 PC 推荐 `windows` 模式。
- **窗口贴靠**：`schema/snap_layouts.json` 定义 45 个贴靠分区与 6 套布局模板，`Super+Z`（Windows）/ `Super+Alt+Z`（macOS）呼出可视化布局选择器；支持 `omni-profile snap cascade` 一键梯田排布与 `snap undo` 撤回尺寸。
- **6 个 Quickshell 插件**：顶栏模式指示器（`omni.mode-indicator`）、快捷键速查表（`omni.cheat-sheet`）、控制中心（`omni.settings`）、贴靠反馈与布局选择器（`omni.snap-feedback`）、当前工作区放射轮盘概览（`omni.overview`，经 `omni-profile window focus|close|move` 调度）、浮动梯田外侧程序图标胶囊（`omni.cascade-badges`，`WlrLayer.Bottom` 渲染，点击聚焦置顶且不跳转鼠标）；底部 Dock 由 Omarchy 4.5+ / 4.6 原生提供并协同。
- **自定义模式**：在 `~/.config/omnipal/profiles/` 放 JSON，或用 `omni-profile import` 导入别人分享的。

## 更多

- [按应用自动切换模式](docs/APP_RULES.md)
- [自定义 profile 编写指南](docs/PROFILE_GUIDE.md)
- [完整功能与命令参考](docs/REFERENCE.md)
- [已知限制与故障排除](docs/KNOWN_ISSUES.md)
- [常见问题](docs/FAQ.md)
- [术语表](docs/GLOSSARY.md)
- [更新日志](CHANGELOG.md)

需要 Omarchy 或 Hyprland。遇到问题请[提 issue](https://github.com/vsex7/OmniPal/issues)，附上 `OMNIPAL_DEBUG=1 omni-profile doctor` 的输出。
