# OmniPal 已知限制与运行环境说明 (Known Issues & Limitations)

本文档列出 OmniPal v2.0.0 的设计边界、软硬件依赖要求及已知限制。

---

## 一、运行环境与系统依赖

| 组件 | 最低要求 | 说明 |
|:---|:---|:---|
| **操作系统** | Arch Linux / Omarchy | 目前深度针对 Omarchy 发行版架构优化 |
| **合成器 (WM)** | Hyprland >= 0.56.2 | 必须支持 Lua 脚本引擎 (`hyprctl eval`) 与 Omarchy `o.workspace_mode` |
| **显示服务** | Wayland 原生 | 不支持 X11 / Xwayland 独立窗管 |
| **Shell 框架** | Quickshell (Omarchy Shell >= 4.5.0) | 用于宿主运行 5 个 Quickshell 插件 |
| **Python 运行时** | Python >= 3.10 | 标准库即可，无任何三方 pip 依赖 |

---

## 二、架构设计与行为边界

### 1. Hyprland 配置零写入与原生布局委托（Zero Hyprland Config Pollution）
- **设计原则**：严格遵守 Hard Stop H-1，OmniPal **永远不写入** `~/.config/hypr/` 中的任何文件。
- **窗口策略委托 (`o.workspace_mode`)**：`floating` 与 `scrolling` 策略直接委托 Omarchy 4.5+ / 4.6 原生 `o.workspace_mode`，仅在合成器 Lua 生效后按白名单同步 `~/.local/state/omarchy/workspace-layouts/<ws_id>.lua`，记录原布局并在切回 `tiled` / `restore` / `restore --teardown` 时遍历全部已修改工作区完整还原。
- **独立状态文件**：tmpfs 状态与默认持久化分别位于 `/run/user/$UID/omnipal/` 与 `~/.config/omnipal/`，卸载时清理 OmniPal 受管文件。
- **冷启动与退出恢复**：运行期 `omni-profile restore` 保留 3 个固定入口热键；守护进程收到 `SIGTERM`/`SIGINT`/`SIGHUP` 退出或执行 `omni-profile restore --teardown` 时，会连同全部固定入口一并解绑并还原工作区布局，做到零残留。
- **自愈与保持**：建议启用 systemd 用户服务 `systemctl --user enable --now omnipal.service` 或运行 `omni-profile daemon`，通过 UNIX Socket 监听 Hyprland 重载事件并自动恢复生效模式。

### 2. 按键叠加与冲突机制（Takeover vs Coexistence）
- **Hyprland 行为**：Hyprland 在同一快捷键上允许叠加分发器；当 `mac` 模式覆盖 `SUPER + 1..9` 时，会暂存并替换底层 `code:10..18` 键码绑定，退出 `mac` 模式或执行 `restore` 时通过 `hyprctl reload` 兜底精准恢复。
- **OmniPal 对策**：
  - 核心按键与跨工作区恢复均收口在 `engine/omnipal/` 单一引擎内，`restore` / `teardown` 在合成器确认恢复成功前绝不提前销毁 `active_overlay.json` 账本。
  - 用户可随时运行 `omni-profile doctor` 诊断当前生效热键、插件包完整性（`plugins/omni.*` 零软链接共享副本）与底层合成器的匹配状态。

### 3. 多显示器与缩放适配
- 插件（当前工作区放射轮盘概览 `omni.overview`、窗口贴靠反馈 HUD）依赖 Quickshell 提供的屏幕几何信息，在极端动态热插拔或多显示器异构缩放（Mixed DPI）场景下，窗口层可能有一过性的位置重新定位过程。

---

## 三、故障排除指南 (Troubleshooting)

1. **按键没有生效或退出 `mac` 后切桌面异常？**
   - 运行 `omni-profile doctor` 检查 Hyprland Socket2 连通性、当前生效状态与插件一致性。
   - 若存在异常中断残留，执行 `omni-profile restore`（保留固定入口）或 `omni-profile restore --teardown`（彻底解绑并还原工作区布局）。
2. **插件无法显示、顶栏指示器未出现或 `doctor` 提示软链接错误？**
   - 确保执行过 `bash scripts/install.sh`（将 5 个插件挂载到 `~/.config/omarchy/plugins/`）；安装后不要编辑 `shell.json`。
   - 若安装时未处于图形会话，登录后请手动运行官方注册命令：
     `omarchy-shell -q shell rescanPlugins && for p in omni.cheat-sheet omni.overview omni.settings omni.snap-feedback; do omarchy plugin enable "$p"; done && omarchy bar put omni.mode-indicator --section right`
   - 每个 `plugins/omni.*` 目录内禁止出现任何软链接（`omarchy-plugin-validate` 门禁要求）。若修改了 `plugins/shared/`，请运行 `python3 scripts/check_consistency.py --sync-shared` 同步字节一致的常规副本，切勿手工创建软链接。
