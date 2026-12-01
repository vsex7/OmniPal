# FAQ

## OmniPal 会改我的配置文件吗？
不会改你现有的 Hyprland 配置或 `shell.json`。切换模式只在 Hyprland 内存里生效。
仓库中每个 `plugins/omni.*` 插件目录内部均为零软链接常规文件（共享组件通过 `scripts/check_consistency.py --sync-shared` 同步自 `plugins/shared/`）；安装时只在 `~/.config/omarchy/plugins/` 创建指向插件目录的挂载软链接，并在图形会话在线时调用官方 `omarchy plugin enable` / `omarchy bar put` CLI 启用，同时在 `~/.local/bin/` 放置 `omni-profile` 软链接并生成 `omnipal.service` 用户守护单元。

## 怎么回到 Omarchy 原生键位？
运行期切回 `omarchy` 模式或执行 `omni-profile restore`，会还原原生键位与工作区布局并保留 3 个固定入口热键；若要彻底清除包括固定入口在内的全部 OmniPal 热键并强制还原工作区，请执行 `omni-profile restore --teardown`。

## 怎么卸载？
运行 `scripts/uninstall.sh`：会停止守护进程、执行 `omni-profile restore --teardown`、停用并移除插件挂载、`omarchy-menu.jsonc` 标记区块与全部受管状态文件（用户自定义 Profile 与应用规则会按设计保留）。

## 和 Toshy、keyd 有什么区别？
Toshy 和 keyd 在键盘层做全局输入重映射，需要额外守护进程或独立键盘配置。
OmniPal 面向 Omarchy，直接基于 Hyprland Lua 绑定运行、零第三方系统依赖（`mac` 模式的 22 项有限 `Cmd→Ctrl` / 浏览器导航转发同样以纯 Hyprland Lua 闭包实现，并在终端内自动改发 `Ctrl+Shift`），另外集成窗口贴靠、`o.workspace_mode` 布局委托与快捷键速查表。

## 自定义 profile 的命令里能用引号吗？
可以，命令会通过 `lua_str()` 安全转义后再注入 Hyprland Lua。

## 怎么跑测试？
请务必在隔离临时环境运行测试（避免污染当前桌面会话或留下 `.pyc`）：
`TMP_RUN=$(mktemp -d) && trap 'rm -rf "$TMP_RUN"' EXIT && PYTHONDONTWRITEBYTECODE=1 HOME="$TMP_RUN/home" XDG_CONFIG_HOME="$TMP_RUN/cfg" XDG_RUNTIME_DIR="$TMP_RUN/rt" OMNIPAL_RUN_DIR="$TMP_RUN/rt/omnipal" OMNIPAL_CONFIG_DIR="$TMP_RUN/cfg/omnipal" OMNIPAL_DRY_RUN=1 HYPRLAND_INSTANCE_SIGNATURE="test-sig" PATH="$PWD/tests/fakebin:$PATH" OMARCHY_REF=/usr/share/omarchy OMARCHY_SHELL=/usr/share/omarchy/shell python3 -m unittest discover -s tests`

## 窗口标题栏开关状态如何记忆？
在 v1.9.0 中，无论通过设置中心还是命令行 `omni-profile titlebars on|off|toggle` 切换标题栏，状态都会自动原子化持久写入 `~/.config/omnipal/persistence.json`，在系统冷启动、守护进程重连或执行 `hyprctl reload` 时全自动精准恢复。

## 为什么 Windows 模式下的 Super+I 不再打开控制中心？
Omarchy 4.5+ / 4.6 将 `Super+I` 用作核心的系统输入法（中/英等）循环切换。为了保证打字切换的流畅性，OmniPal 控制中心统一使用全局固定入口 `Super+Alt+I`，并将 `Super+I` 纳入系统受保护键位表（`schema/protected_bindings.json`），禁止任何模式覆盖冲突。

## 怎么查看 Omarchy 4.5+ / 4.6 原生核心特性与智能体快捷键？
- 在快捷键速查表（`Super+Ctrl+/`）中，原生模式下直接展示全部核心能力。
- 在其他模式下，可在终端运行 `omni-profile cheatsheet [mode] --with-omarchy`，即可同时并排查看该模式快捷键与 Omarchy 原生特性（如 Quake 智能体终端 `Super+~`、Superwhisper 语音输入 `Alt+Space` 等）。

## OmniPal 如何推荐适合我电脑的模式？
运行 `omni-profile doctor` 即可查看。OmniPal 引擎通过探测系统 DMI 厂商信息及 Asahi Linux Apple Silicon 设备树，自动识别是否为 Apple 硬件（推荐 `mac` 模式）或通用 PC 架构（推荐 `windows` 模式）。

## 出问题了怎么办？
请到 GitHub 提 issue，附上 `omni-profile doctor` 的输出。
