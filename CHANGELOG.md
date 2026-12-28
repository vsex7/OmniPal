# OmniPal 更新日志 (Changelog)

所有关键变更遵循语义化版本规范 (SemVer)。

---

## [v2.0.0] - 2026-12-01

### 🛡️ 架构加固与高危修复
- **工作区布局账本持久化与防污染**：新增受管持久化账本 `~/.config/omnipal/workspace_layouts_ledger.json`（替代仅存 tmpfs `state.json`），记录工作区原布局与原文件备份，拒绝将 OmniPal 自身生成的 `.lua` 模板误记为原布局；重启后执行 `restore --teardown` 或 `uninstall.sh` 可完整还原并清理残留模板文件，还原写入全程原子替换。
- **重载后绑定恢复防污染**：`_reinject_active_bindings()` 正确传入 `own_overlay` 排除自家绑定，防止合成器配置重载后把自家 handler 误存入 native stash；`strip_overlay_from_details()` 在无法可靠识别归属时改为 fail-safe 走 `reload` 兜底，不再盲删 native 绑定。
- **全局窗口策略跨工作区生效**：守护进程监听 `workspace>>` / `workspacev2>>` 事件，当处于 `floating` / `scrolling` 等策略时自动应用到切入的新工作区并记账，还原/退出时全量恢复所有已修改工作区。
- **进程/线程并发锁与 Watcher 健壮性**：`engine_lock` 增加进程内 `threading.RLock` 并将默认超时提升至 8.0s，`atomic_write_json` 补齐 `fsync`；socket2 watcher 事件级捕获 `TimeoutError` 不再盲目断线重连；`_write_active_overlay` 与 `toggle_titlebars` 严格检查返回值，避免静默失败或误报成功；引擎构造懒加载消除只读查询副作用。
- **卸载脚本与一致性门禁加固**：`uninstall.sh` 严格校验 `OMNIPAL_RUN_DIR`（basename 必须为 `omnipal`，拒绝 `/` 与 `$HOME`）、精确校验 daemon cmdline 杜绝误杀、同步清理 `workspace_layouts_ledger.json`；`check_consistency.py` 对畸形 `actions.json` 返回明确错误而非崩溃。

### 🎨 产品体验与文案升级
- **真实切换状态反馈**：顶栏模式指示器与首次上手指南均改为「正在切换… → CLI 确认后显示已切换/撤回 → 失败展示退出码与重试」，不再提前乐观宣称已切换。
- **上手路径与文案清晰化**：`README.md` 安装后前置四步图形上手路径并区分「运行时内存热键」与「可逆偏好/布局同步」；引导文案明确顶栏右键切换、`Super+L` 在 macOS 模式下的浏览器/非浏览器分流与「在速查表内按 G」；速查表默认聚焦当前模式视图；设置中心「重启后记住我的设置」消除“磁盘零残留”表述冲突，应用规则捕获未读到活动窗口时给出清晰提示。

### ✨ 核心能力（含原 v1.9.0 草稿合并发布）
- **核心引擎模块化架构 (`engine/omnipal/`)**：将引擎按职责拆分为 `core.py`（< 800 行）、`window_ops.py`、`snap.py`、`app_rules.py`、`diagnostics.py`、`hypr_ipc.py`、`profiles.py`、`validation.py`、`daemon.py`、`paths.py`、`util.py`、`dock.py` 与 `version.py`；运行期目录（`OMNIPAL_RUN_DIR`）支持全程动态解析、零旧常量泄漏。
- **窗口标题栏记忆持久化**：解决窗口标题栏开启/关闭状态记不住的问题；通过 `omni-profile titlebars on|off|toggle` 或状态栏右键菜单切换时，自动持久化至独立的 `~/.config/omnipal/persistence.json`，在冷启动、Socket 重连与 `hyprctl reload` 时全自动精准恢复。
- **Omarchy 4.5 核心原生与智能体速查**：
  - 规避冲突：释放 Windows 模式下的 `Super+I` 留给 Omarchy 4.5 循环切换输入法，并加入受保护键位名单（`schema/protected_bindings.json`）；Windows 模式剪贴板历史改绑为 `Super+Alt+V`，保留 `Super+V` 给 Omarchy 原生通用粘贴（`profiles/windows.json` 共 19 项绑定）。
  - 速查表展示：在速查表（原生模式下或通过 `--with-omarchy`）中直接呈现 Omarchy 4.5 核心能力，涵盖 Quake 智能体终端（`Super+~`）、Superwhisper 语音听写（`Alt+Space`）、输入法切换（`Super+I`）、工作区布局循环（`Super+L`）、窗口最小化到 Dock（`Super+M`）、系统菜单（`Super+Space`）与壁纸切换（`Super+Ctrl+Space`）。
  - 原生应用保护：为 Omarchy 4.5 原生套件（`Monologue` 录音、`Omacut` 剪辑、`Signed` 签名、`Disktree` 磁盘分析）加入 `OWN_SIZE_CLASSES` 与对话框保护白名单。
- **硬件平台智能探测与模式推荐**：`engine.detect_platform_preference()` 与 `omni-profile doctor` 自动探测硬件架构（DMI 厂商与 Asahi Linux Apple Silicon 设备树），在 Apple 设备上推荐 `mac` 模式，在通用 PC 上推荐 `windows` 模式，并在诊断中给出明确建议。
- **系统经典肌肉记忆补齐**：
  - Windows 模式补齐 `Win+D`（`toggle_desktop` 支持平铺/滚动工作区经 `special:omnipal_desktop_<ws>` 最小化与还原，以及浮动工作区原生最小化）、`Win+Shift+Left/Right`（移动窗口至左/右显示器）。
  - macOS 模式补齐 `Cmd+Opt+D`（`toggle_dock`）与 `Cmd+H`（`minimize_window`）。
- **解除窗口置顶**：新增 `omni-profile unpin [address] [--all]` 命令与 `doctor` 置顶窗口（Pinned）诊断，精确解除 `Super+O`（`omarchy-hyprland-window-pop`）导致的跨工作区强制置顶，防止反向置顶并校验底层返回码。
- **上手指南**：安装后第一次登录自动打开一次速查表，显示三步指南（内置硬件智能推荐与一键选择 Windows / macOS / 原生模式 / 记住三个固定快捷键 / Omarchy 原生协同与应用规则）。只显示一次（`~/.config/omnipal/onboarding.json`），之后在速查表按 G 或菜单里重新打开；`omni-profile onboarding reset` 可让它下次登录再出现。安装脚本结束时列出三个固定快捷键。
- **Omarchy 菜单「快捷键模式」**：Super+Space → Setup → 快捷键模式，可切换模式、打开设置、速查表、上手指南。通过 Omarchy 官方用户扩展 `~/.config/omarchy/extensions/omarchy-menu.jsonc` 注册，只写一个带标记的区块；`omni-profile menu install|uninstall|status`，安装/卸载脚本自动调用，导入模式后自动刷新。
- **接管的原生快捷键**：速查表列出该模式接管的 Omarchy 原生快捷键与「原来的功能」，固定入口单独标注；读不到 Hyprland 快捷键时显示灰色提示（数据来自 `omni-profile doctor --json` 的 `takeovers`）。
- **mac 模式智能快捷键转发**：支持按应用分组/类名作用域（`when_apps`）与原生动作回退（`fallback_action`）。除全局 `Super+W`、`T`、`Shift+T`、`F`、`Z`、`Shift+Z`、`S`、`R`、`N` 和 `1–9` 外，还支持 `Super+L`（浏览器聚焦地址栏、其他窗口回退循环工作区布局）、`Super+P`（浏览器/编辑器内触发打印/快速打开）与 `Super+[` / `Super+]`（浏览器前进/后退），共 22 项转发；终端里自动改发 `Ctrl+Shift`，`Ctrl+W` 删单词、`Ctrl+C` 中断不受影响。
- **Windows 模式 `Print` 对齐原生交互截图**：`Print` 切换至 `screenshot_interactive`（支持框选、回车截窗与 `Ctrl+回车` 全屏），更符合 Windows 11 截图工具直觉。
- **mac 模式应用切换**：`Super+Tab` 和 `Super+Shift+Tab` 通过纯 Hyprland Lua 闭包在当前工作区的窗口之间切换，不切走工作区、不启动外部进程。
- 转发完全在 Hyprland 的 Lua 里完成，不启动外部进程，连按不发黏。
- 可在 `~/.config/omnipal/terminals.json` 自定义终端名单，末尾 `*` 表示前缀匹配。
- 新命令 `omni-profile send <MOD> <KEY> [--class <类名>]`、`omni-profile window <focus|close|move> <address> [ws]`、`omni-profile rules toggle <类名>`、`omni-profile restore --teardown` 与 `omni-profile version`。

### 🐛 修复
- **Win+D 与原生 Dock 最小化及贴靠 HiDPI / 浮动保护**：`toggle_desktop` 还原时仅拉回仍在 `special:omnipal_desktop_<ws>` 或 `special:minimized` 的窗口并清理 `omarchy-minimized-from-*` 标签，避免误拉回已切走工作区的窗口；`snap` 在 Lua 计算阶段支持 `m.scale` HiDPI 缩放、旋转屏（`m.transform % 2 == 1`）、窗口所在显示器优先及 `hyprbars` 标题栏高度扣除；浮动工作区下执行 `snap restore` 优先还原贴靠前浮窗几何而不破坏浮动工作区状态。
- **Omarchy 4.6 兼容**：Dock 快捷键和状态栏通过原生显示策略切换自动隐藏，并兼容 4.5 的旧接口。关闭 Dock 时，显示桌面仍可收起和恢复浮窗。标题栏开关复用 4.6 原生样式和按钮，窗口策略还原保留原有浮动布局。
- **切回平铺与完整 Teardown 恢复**：窗口策略（`follow-profile` / `tiled` / `scrolling` / `floating`）全面委托 Omarchy 4.5 原生 `o.workspace_mode`，移除自造 `openwindow>>` 坐标级联与 `floated_by_omnipal.json`；仅在合成器 Lua 成功后同步 `~/.local/state/omarchy/workspace-layouts/<ws_id>.lua`；切回、`restore` 或 `teardown()`（`restore --teardown` 与守护进程信号退出）遍历恢复所有被修改的工作区，同时 `teardown()` 解绑所有固定入口且绝不改写 `persistence.json`。
- **持久化、并发锁与 `query_binds` 兜底**：损坏或非对象的 `persistence.json` 告警并返回 `enabled=False`（不再静默覆写）；`apply_app_rule` 与 `benchmark` 传 `sync_persistence=False` 不覆写持久化；`query_binds()` 返回 `None` 时标记 `native_restorable=False` 并在 `restore()` 时走 `hyprctl reload` 兜底，失败则保留 `active_overlay.json`；`combo_key` 归并 `WIN`/`LOGO`/`MOD4`/`CONTROL` 等别名，堵住保护键位与固定入口绕过；`bin/omni-profile --help` 及只读查询零文件写入副作用；`omarchy_version.py` 支持 `dev` / `omarchy-dev` 与 `4.5 == (4, 5, 0)`。
- **真机键位生效与重载稳定性修复**：`lock_screen` 默认命令对齐 Omarchy 4.6 `omarchy-system-lock`；浮动工作区下 `Super+Down`（`restore_window`）委派 `omni-profile snap restore` 避免误取消浮动；`daemon.py` 改用尾沿聚合（`0.35s`）吸收 Hyprland 双阶段 `configreloaded>>` 并同步刷新 Catalog 与去重；`_write_workspace_layout_file()` 与 `set_titlebars()` 增加幂等保护，根治 Omarchy 4.6 `{ reload = true }` 监听导致的重复清榜与重载循环。
- **浅色与半透明主题适配修复**：消除 QML 中所有 `Qt.darker` / `Qt.lighter` 调用（统一改用 `Commons.Color.muted` / `Util.alpha`），并保留 `CheatSheet.qml` 中 `Commons.Color.menu.background` 的原生透明度。
- **架构与代码瘦身**：清理孤立的 `plugins/shared/Tokens.js`、CLI 合并前兜底校验、`CheatSheet.qml` 旧版 5 次串行降级脚本与 Omarchy < 4.5 标题栏手工加载分支；抽离 `validation.py`、`snap.py`、`app_rules.py`、`KeyCell.qml`、`OnboardingDialog.qml` 与共享 `OmniCli.qml`（8 个共享资产跨 5 插件零软链接同步）。
- **速查表可读性**：mac 模式快捷键转发各自具名（如「关闭标签页（发送 Ctrl+W）」），不再重名；同一动作的多个组合键合并为一行；新增 `app` 分类中文名「应用快捷键转发」。
- **`omni-profile diff`**：读不到 Hyprland 快捷键且无快照时显示「无法判断」，不再输出「会接管 0 个原生快捷键」。
- **数据与文档漂移清理**：`omni-profile menu` 帮助里误写的菜单键 `Super+Alt+Space` 更正为 `Super+Space`；状态栏 fallback 的模式绑定数与描述同步现行 profile（Windows 19 / macOS 43）；`docs/REFERENCE.md` 补齐全部子命令、5 个插件与 `engine/omnipal/` 模块化结构；消除插件目录全部内部软链接（改为与 `plugins/shared/` 字节一致的普通文件，`check_consistency.py --sync-shared` 同步校验）；安装/卸载脚本改用官方 `omarchy plugin enable/disable`、`omarchy bar put` 与 `omarchy-shell -q shell rescanPlugins`，绝不直接改写 `shell.json`。

### 🔧 变更
- **CI 真跑参考校验**：新增 `omarchy-reference` CI 任务，检出 `omacom/omarchy` 并通过 `OMARCHY_REF` 注入测试，使 qmllint 与「固定入口空闲 / 与 Omarchy 默认键冲突解绑」等依赖参考源码的测试不再静默跳过；测试矩阵补上 Python 3.10，与文档声明的最低版本对齐。
- **Omarchy 4.5 深度协同与版本升级**：
  - 插件声明 `minOmarchy` 提高至 `4.5.0`，全面对接 Omarchy 4.5 原生桌面特性。
  - 窗口策略对接官方 `o.workspace_mode` 与顶栏/Dock 状态刷新；浮动前记录工作区原有的平铺/滚动布局，切回或 restore 时精准恢复，杜绝强行将用户的自定义布局（如 `scrolling`）冲为 `dwindle`。
  - 快捷键转发对齐 Omarchy 同款 `send_key_state` 50ms 脉冲与 `terminal` 窗口 tag 识别，杜绝快速连按卡键。
  - 释放 `mac.json` 中的 `Super+,` 给 Omarchy 4.5 核心的通知操作（2FA 验证码快速复制等）；OmniPal 控制中心固定为 `Super+Alt+I`。
  - 清理 `mac.json` 中被 Omarchy 4.5 原生实现的重复快捷键（`Super+Q` 关闭窗口、`Super+Space` 应用启动器、`Super+A` 全选转发）。
- **系统保护键位**：新增 `schema/protected_bindings.json`（如 Super+Space / Omarchy 菜单），模式文件覆盖时 `check_consistency.py` 与 `omni-profile import` 直接报错，`doctor` 点名指出违规的模式与键位；mac 模式文件管理器改 Super+Alt+E。
- **绑定级 `name`**：模式文件 binding 的可选 `name` 同时用于 Hyprland 绑定描述，`hyprctl binds` 与速查表显示一致。
- 全局窗口策略保留：跟随模式（默认）/ 平铺 / 滚动 / 浮动，`omni-profile window-policy` 查看、`window-policy set <follow-profile|tiled|scrolling|floating>` 设置；状态栏右键菜单「窗口策略」四行（标注「当前」）、设置模式页选择器、模式卡片「已覆盖：全局平铺/滚动/浮动」、doctor「⚠️ 已覆盖」提示；IPC `setWindowPolicy` / `getWindowPolicy`；随配置持久化记住（`persist enable --policy`）。不再在启动时清除已保存的 `window_policy`。
- mac 模式开启时会暂时停用与 `SUPER + 1..9` 冲突的原生 `code:10..18` 绑定；还原或退出 mac 模式时会执行 `hyprctl reload` 完整恢复，并由 `restore --teardown` / 守护进程退出一并解绑全部固定入口热键。
- mac 模式不再用 Super+数字切换工作区，改用 Super+Ctrl+←/→。

### 🗑️ 移除
- **omni.mac-dock 插件**：移除自带的底部 Dock 插件（净删约 500 行代码），直接复用 Omarchy 4.5 原生 Quickshell 底部 Dock；安装/卸载与 doctor 自动清理旧版遗留链接；schema 中保留 toggle_dock 动作兼容用户自定义旧配置。
- CLI：删除已弃用的 `window-mode` 子命令与 `window-policy tiled|tile|floating|float|follow-profile|follow|follow_profile` 简写；规范写法 `window-policy set <follow-profile|tiled|floating>` 保留。
- 本地使用统计：删除 `stats` 子命令、引擎中的统计收集与 `stats.json` 读写、设置中的「统计」页与「重置统计数据」确认。
- 状态栏右键菜单删除「切换下一模式」（左键单击即轮转）。
- **KDE 模式**：删除内置 `profiles/kde.json`，只保留 Windows、macOS、Omarchy 原生模式三种；设置模式卡片、状态栏菜单、Omarchy 菜单「快捷键模式」、速查表、上手指南、图标与配色同步移除。迁移：守护进程启动或执行任意 `omni-profile` 命令时，若 `state.json` / `persistence.json` 中的模式为 kde，回退到 windows；`app_rules.json` 中指向 kde 的规则被删除（`default_mode` 为 kde 时改为 windows），并输出一行日志；已注册的 Omarchy 菜单若仍有 kde 子项会自动重写。`omni-profile switch kde` 报错并列出可用模式。

### 🪟 窗口策略与稳定性（合并自 backup/local-main-0914）
- 动态窗口策略（tiled / floating / follow-profile，PiP、对话框、scratchpad 等特殊窗口单独处理），随持久化记忆。
- 引擎进程间锁、原子写 JSON、绑定前先解绑，消除重复的合成器处理器；基线快捷键快照与精确还原。
- Windows 模式注册 `app_launcher`（Super+Space / Win+S），Win+Tab 呼出概览。

### 🛡️ 恢复、测试与发布门禁加固
- Restore 在 Hyprland Lua 执行或 Window Policy reload 失败时保留 `active_overlay.json`、当前模式与 floating 标记，允许 daemon 或 CLI 安全重试。
- Window Policy reload 失败时回滚请求并返回非零状态，不再把未生效策略报告为成功。
- 自动测试启用 `OMNIPAL_DRY_RUN`，隔离真实 Hyprland 绑定、贴靠 HUD 和 Shell 刷新；benchmark 通过 `try/finally` 恢复原始模式与策略。
- 发布门禁统一读取代码版本，检查 `git diff --check` 和干净工作树，并将含冷启动的单次切换/恢复预算收紧到 10ms。
- 保证 `Super + Space` 在 Windows 模式下正确分发并彻底杜绝底层重复快捷键叠加。

### 📚 文档对齐
- README、CHANGELOG、功能文档、AGENTS 与代码统一为 v1.9.0、5 个插件（零软链接共享副本）、47 个动作定义、45 个贴靠分区（6 套模板）、Windows 19 / macOS 43 项覆盖（含 22 项智能转发）及模块化 `engine/omnipal/` 架构。
- 明确“零污染”边界为不写 Hyprland 配置与 `shell.json`；当前持久化默认开启，可执行 `omni-profile persist disable` 关闭。

### ✅ 真机验证状态
- 已在真实 Omarchy 4.6 + Hyprland 会话下完成 `mac`（43/43）与 `windows`（19/19）键位实测及状态完整还原。

---

## [v1.8.0] - 2026-10-14

### ✨ 新功能
- **按应用自动切换**：为窗口类名配置规则，聚焦到对应应用时自动切换模式，离开后恢复；手动切换的模式会成为新的基础模式。
- `omni-profile rules add/test --current [--delay N]`：倒计时后直接取当前窗口建规则；`rules list --json`、`rules toggle <class>`。
- `omni-profile rules export / import`：导出导入应用规则，默认按类名合并，`--replace` 整体替换，指向缺失模式的规则会跳过。
- `omni-profile export / import`：导出导入自定义 profile。
- 新增 KDE 模式。
- `omni-profile doctor`：一键自检环境、引擎状态和配置。
- 设置面板新增“应用规则”页：全局开关、默认模式、规则启停和删除、“填入当前应用”。
- 速查表搜索结果高亮匹配文字，状态行显示当前命中的应用规则。
- Windows 模式补充 Win+Ctrl+←/→ 切工作区、Win+S 启动器、Print 全屏截图；Mac 模式补充 Cmd+Opt+Space 文件管理器、Ctrl+Cmd+Space 表情面板。

### 🎨 设计
- 全新视觉：炭黑、米白加琥珀强调色，统一由 `plugins/shared/Tokens.js` 管理，各插件同步副本（`scripts/sync_tokens.py`），去掉 QML 里的硬编码颜色。
- 新 Logo、横幅和演示动图，README 精简，新增 `docs/PROFILE_GUIDE.md`、`docs/APP_RULES.md`、`docs/REFERENCE.md`。

### 🧪 工程
- 测试增至 69 个。

---

## [v1.7.1] - 2026-10-14

### 🔒 安全
- 拼进 `hyprctl eval` 的字符串（绑定名、命令参数、窗口地址）统一经过 `lua_str()` 转义，命令里带引号、反斜杠或换行不会再弄坏整批绑定，也无法注入 Lua。

### 🐛 修复
- 运行目录改为优先读取 `XDG_RUNTIME_DIR`，引擎、卸载脚本和模式指示器插件保持一致（指示器原来写死了 `/run/user/1000`）。
- 切换失败时回滚到切换前的模式，而不是掉回原生键位，并防止回滚递归。
- systemd 服务加上 `ConditionPathExists` 和重启次数上限；仓库放在临时目录时安装会给出警告。
- 原先静默吞掉的异常改为在 `OMNIPAL_DEBUG=1` 时输出到 stderr。
- 卸载会删除安装时新建、且已为空的目录。
- 缺少 `hyprctl` 时，安装脚本说明 OmniPal 只支持 Omarchy / Hyprland。
- `omni-profile doctor` 显示的版本号改为与发布版本一致。

### 🎨 界面
- 新的炭黑、米白、琥珀视觉：新 Logo 和横幅（`docs/assets/`）。
- 插件颜色统一走设计 token：`plugins/shared/Tokens.js` 为唯一源头，用 `scripts/sync_tokens.py` 同步到各插件，一致性校验检查副本是否同步。

### 🧪 工程
- 新增 GitHub Actions，在 Python 3.11 / 3.12 / 3.13 上跑测试；没有 Hyprland 时测试自动使用 `hyprctl` 替身。
- 新增转义和回滚测试，共 53 个测试。
- 新增 `docs/FAQ.md`。

---

## [v1.7.0] - 2026-09-15

### ⌨️ omni.cheat-sheet 交互与视觉大升级 — Milestone 5
- **Profile 快速预览胶囊**：头部 🪟 Windows 11 / 🍎 macOS / ⊡ Omarchy 原生胶囊组，点击经 `fetch.sh` 无缝切换查看对应模式速查；Engine 当前生效模式以绿点标记，预览≠生效状态一目了然（沿用 `{"mode":…}` payload 契约与非法 id 回退）。
- **分类筛选胶囊条**：`extractCategories(rows)` 提取全部出现分类并实时计数（「全部 19」「窗口吸附 6」徽章），与搜索词双维组合精准过滤（`filterRows(rawRows, query, selectedCategory)`）；分类不足两项自动收起，不占布局高度。
- **物理质感键帽**：`formatKeyCap(part, mode)` 纯显示层转译——mac 模式渲染 `⌘ ⌥ ⌃ ⇧ ↵ ⎋ ⌫ ⇥ ␣ ←↓↑→`，windows 模式渲染 `⊞ Win / ↵ Enter / ⇥ Tab / Esc`，omarchy/通用回退 `Super / Alt / Ctrl / Shift`；键帽带纵向渐变、顶部高光与底部阴影凹槽的立体质感；未知按键原样回退、绝不丢条目（本文件仍不含任何键位副本，铁律 3 无违例）。
- **实时按键高亮反馈**：`keyCatcher` 在 press/release 同步修饰键掩码，`isModifierActive(keyCombo, pressedModifiers)` 判定关联条目——按住 Super/Alt/Ctrl/Shift 时，包含该修饰键的行泛起主题色底、对应键帽边框呼吸闪烁，松手即复原，把速查 HUD 变成键盘肌肉记忆训练器。
- **键盘流优化**：`Esc` 关闭 · `/` 聚焦搜索 · `Tab` / `Shift+Tab` 分类胶囊循环（自动跳过被搜索词清零的分类、越界回「全部」）· `R` 刷新 · `↑↓ PgUp PgDn Home End` 滚动；过滤无结果新增「没有匹配的条目」降级文案，原始数据保留、清空即恢复。
- **验证**：`qmllint` 零语法错误；纯函数以真实 `omni-profile cheatsheet --json` 输出经差分测试（30 组键帽映射、分类计数守恒、查询×分类联合过滤、修饰键别名 `MOD4/WIN/CMD/OPTION/CONTROL` 与数组/对象双形态）；`check_consistency.py` 100% 通过；全程零写配置、零键位硬编码（H-1 / 铁律 3）。

---

## [v1.6.0] - 2026-09-15

### 🎛️ 界面升级：三 Tab 控制中心与 Dock 物理动效 — Milestone 4
- **omni.settings 三分类控制中心**：面板重构为 🎯 模式方案 / ⚙️ 高级选项 / 📊 使用洞察三分类导航，滑动指示胶囊与淡入缩放切页动效；模式页从 `omni-profile list --json` 动态枚举内置与用户自定义模式，卡片网格高亮活动模式（边框强化 + “当前激活”标签）、悬停阴影升起，展示生效按键数与配置来源，点击即内存热切换；新增数字键 `1~N` 直达切换与 `Tab` 循环切页。
- **持久化可视化控制**：iOS/macOS 风格滑动开关子进程直调 `omni-profile persist status --json / enable / disable`，操作后自动回读状态；文案明确“开启后重启自动载入首选模式；关闭时保证磁盘零配置文件残留”，默认零污染契约不变（H-1）。
- **使用洞察可视化**：`omni-profile stats --json` 呈现概览摘要（累计总操作数 / 上次更新 / 上次重置）、模式切换排行与常用吸附区域 Top 榜（按模式着色的进度条），`stats --reset` 一键重置后实时刷新；仅展示聚合计数，零按键内容记录。
- **快捷操作入口**：高级选项页集成“呼出 Snap 布局菜单”（以 `{"zone":"layouts"}` 载荷召唤 `omni.snap-feedback`，无 shell 时回退 `omarchy-shell` 通道）与“恢复 Omarchy 原生”还原卡片（`omni-profile restore`）。
- **omni.mac-dock 鱼眼波浪放大**：鼠标 X 坐标驱动高斯衰减连续缩放波（中心 1.35×、相邻按距离递减、自底边向上生长），跨格间隙 90ms 宽限期防抖，离开 Dock 时 `SpringAnimation` 弹簧衰减回落基线。
- **多窗口实例角标与轮转聚焦**：`rebuildItems()` 按应用 class 聚合窗口总数、地址列表与标题列表，实例数 > 1 时右上角胶囊角标；左键按顺序轮转聚焦窗口；右键弹出上下文动作卡片（聚焦前台 / 轮转下一窗口 / 新开实例 / 关闭该应用，多实例经 `hyprctl --batch` 批量 `dispatch closewindow`），`Esc` 或点击外部自动收起。
- **物理弹跳反馈**：点击激活 / 启动应用触发纵向 -13px 起跳 + OutElastic 阻尼回落弹跳，上下文卡片动作与主点击路径反馈一致；动作后 400ms 轻量回刷窗口列表。
- **规范与验证**：Dock 纯窗口元数据渲染（H-5）；设置面板从不直接修改绑定，所有写操作经 `omni-profile` 唯一修改权通道（§2 铁律）；`qmllint` 两面板零语法 / 零未知信号错误，`check_consistency.py` 100% 通过。

---

## [v1.5.0] - 2026-09-15

### 📊 本地使用统计 (Local Usage Statistics) — Milestone 3
- **隐私优先、纯本地**：使用数据仅写入 `~/.config/omnipal/stats.json`（支持 `OMNIPAL_CONFIG_DIR` 隔离），只记录模式/吸附区域/动作的聚合计数，**零按键内容记录、零网络上传**；绝不触碰 `~/.config/hypr/`（Hard Stop H-1）。
- **零开销容错**：`record_switch` / `record_snap` / `record_action` 全部异常静默吞掉，统计读写失败绝不阻塞或影响 `switch_mode` 与 `snap`；真机基准 Windows 切换 5.7ms / macOS 切换 4.8ms，持续满足 < 10ms 门禁。
- **引擎层统计 API**：
  - `stats_file_path()` 统一统计路径解析，遵循 `OMNIPAL_CONFIG_DIR` → `XDG_CONFIG_HOME` → `~/.config/omnipal` 优先级；
  - `get_stats()` 返回规范结构 `{switches, snaps, actions, last_updated, last_reset}`，文件缺失或损坏时安全回退全空结构；
  - `reset_stats()` 原子重置全部计数并记录 `last_reset`；
  - `switch_mode` 成功后自动累计对应模式计数；`snap` 每次触发按区域（`left` / `right` / `layouts` / `center` 等）自增。
- **CLI 统计命令**：`omni-profile stats [--json]` 输出模式切换频次排行、常用吸附区域 Top 榜与动作触发排行；`omni-profile stats --reset` 一键清空。
- **干净卸载承诺**：`scripts/uninstall.sh` 清理步骤扩展覆盖 `stats.json`（支持 `OMNIPAL_CONFIG_DIR` 重定向），配置目录为空时一并安全移除。
- **测试覆盖**：新增 `TestUsageStatistics`（6 项）：初始空结构零文件创建、switch/snap 自增、动作计数、reset、`OMNIPAL_CONFIG_DIR` 读写隔离，以及“统计目标不可写时 switch/snap 完全不受影响”的零影响保证；全套 31 项测试 100% 通过。

---

## [v1.4.0] - 2026-09-15

### 💾 可选配置持久化 (Opt-in Profile Persistence) — Milestone 2
- **默认零污染铁律不变（Hard Stop H-1）**：持久化默认关闭，运行时仍是纯内存热切换；仅在用户显式执行 `omni-profile persist enable` 后，才写入唯一文件 `~/.config/omnipal/persistence.json`，绝不触碰 `~/.config/hypr/`。
- **配置目录统一解析 (`resolve_config_dir()`)**：优先 `OMNIPAL_CONFIG_DIR` 环境变量（测试隔离），其次 `XDG_CONFIG_HOME`，默认 `~/.config/omnipal`。
- **引擎层持久化 API**：
  - `get_persistence_status()` 返回规范结构 `{enabled, profile, path, updated_at}`；
  - `set_persistence(enabled, profile)` 原子写入（tmp + rename）：profile 缺省时取当前激活模式（仍为空则回退 `windows`），非法/未知模式一律拒绝写入；关闭时彻底清理持久化文件；
  - `get_persisted_profile()` 供守护进程与启动项检测已启用的持久化模式。
- **切换自动同步**：`switch_mode` 成功后，若持久化已启用则自动将最新模式镜像更新至 `persistence.json`；未启用时保持零文件写入。
- **CLI 子命令**：新增 `omni-profile persist status [--json]` / `omni-profile persist enable [profile]` / `omni-profile persist disable`，人类可读输出与规范 JSON 双模式。
- **干净卸载承诺**：`scripts/uninstall.sh` 新增持久化清理步骤，删除 `persistence.json`（支持 `OMNIPAL_CONFIG_DIR` 重定向），配置目录为空时一并安全移除。
- **测试覆盖**：新增 `TestPersistenceManager`（`TemporaryDirectory` + `OMNIPAL_CONFIG_DIR` 隔离），覆盖默认禁用、enable/disable 往返、非法模式阻断、`switch_mode` 自动同步与环境变量读写隔离；全套 25 项测试 100% 通过。

---

## [v1.3.0] - 2026-09-15

### 📐 可视化窗口吸附布局与选择器 (Snap Layouts Picker)
- **Windows 11 Snap Layouts 风格两级交互**：`omni.snap-feedback` 升级为可视化吸附布局选择器——第一级横向并列展示布局模板，第二级在选中模板内高亮聚焦分区。数字键 `1-6` 直选模板、方向键切换模板/分区、回车执行吸附、`Esc` 取消，全程纯键盘流。
- **单一事实源布局编目 (`schema/snap_layouts.json`)**：收录 30 个规范吸附分区（半屏、四象限、1/3 与 2/3 分屏、居中浮窗、最大化/还原等）与 6 套布局模板（左右对半、主从分屏、三列均分、居中聚焦、四象限、反向主从），QML 零硬编码副本，符合 AGENTS.md 单一事实源铁律。
- **tmpfs 布局缓存分发**：引擎启动时把 zones/templates 写入 `/run/user/$UID/omnipal/snap_layouts.json`，插件经 `Quickshell.Io.FileView` 响应式加载，热切换零轮询。
- **CLI 编目查看**：新增 `omni-profile snap-layouts [--json]`，终端可枚举全部模板与分区几何。
- **吸附动作注册与还原安全**：`snap_layouts` 动作在 `windows` / `mac` 模式注册为运行时快捷键，Restore 路径完整清理，0 残留。

### 🌌 空间多工作区任务视图 (Spatial Workspace Overview)
- **`omni.overview` 空间化重构**：工作区以 16:9 画布卡片自动多行多列平铺（`Model.js calculateGrid`），窗口按显示器有效分辨率等比映射真实相对位置（`scaleWindowGeometry`），直观还原物理桌面空间排布。
- **矢量元数据渲染**：严守 Hard Stop H-5，零像素截图，基于 `hyprctl --batch` 一次批量取数（workspaces / clients / monitors / activewindow），零进程分叉、极轻量。
- **跨桌面键盘调度**：`Tab`/方向键轮转窗口、`1-9` 直达桌面、`Shift+1-9` 跨桌面瞬移、`Enter` 聚焦、`Del` 关闭、`Esc` 退出。

### ⌨️ 快捷键编目扩充
- 动作编目扩展至 32 项：新增 `snap_layouts`（布局选择器）、`snap_top` / `snap_bottom` 上下半屏、`snap_third_center` 中列三分屏、四象限 `snap_top_left` / `snap_top_right` / `snap_bottom_left` / `snap_bottom_right` 等。
- `windows` 模式：`Win+Z` 呼出吸附布局选择器；`mac` 模式：`Super+Alt+Z` 呼出选择器，`Super+Alt+↑ / ↓` 直达 `snap_top` / `snap_bottom`。

### 🛡️ 一致性校验器全面覆盖 snap_layouts.json
- `scripts/check_consistency.py` 新增布局编目深度校验：文件存在性与 JSON 合法性；每个 zone 的 `xr/yr/wr/hr` 必须落于 `[0.0, 1.0]` 且 `xr+wr <= 1.01`、`yr+hr <= 1.01`，`icon` / `label` 非空；每个 template 的 `id` 与 `key` 全局唯一、`title` / `hint` 非空、`slots` 数组非空；每个 slot 的 `id`、`label` 与坐标比例逐项合法。
- 任一异常即输出精确定位信息（zone/模板/槽位序号 + 字段）并以非零退出码阻断，发布门禁 Gate 1 与单元测试同步拦截。

---

## [v1.2.0] - 2026-09-15

### 🎛️ 托盘指示器与右键快捷面板 (System Tray & Context Menu Panel)
- **全面升级 `omni.mode-indicator`**：
  - 托盘常驻图标：集成字形图标与缩写标签，左键轮转模式、右键展开快捷面板、中键打开设置。
  - 右键快捷控制面板：基于 Omarchy `PopupCard` 容器规范深度定制，支持点击外部区域自动收起（`HyprlandFocusGrab`），与状态栏弹窗互斥协调（`bar.requestPopout`）。
  - 四大功能区块：
    - **Hero 概览区**：当前活动模式专属图标、全名、状态健康指示灯及生效快捷键计数。
    - **模式快速切换区 (PROFILES)**：基于单一事实源 `omni-profile list --json` 动态枚举所有内置与自定义模式，当前活动项带对勾高亮，支持一键热切换。
    - **快捷功能入口 (ACTIONS)**：快速呼出速查表 (`omni.cheat-sheet`)、控制中心 (`omni.settings`)、任务视图 (`omni.overview`) 及窗口吸附反馈 (`omni.snap-feedback`)。
    - **系统与控制 (SYSTEM)**：支持正反向模式轮转、系统原生按键还原（0 残留）、健康诊断 (`omni-profile doctor`)。
- **配置显示元数据标准 (SSOT Display Metadata)**：
  - `profiles/*.json` 引入可选 `"display": {"icon": "...", "brief": "...", "color": "..."}`，彻底消除前端硬编码。
  - `engine.py` 与 `scripts/check_consistency.py` 全面支持与校验 `display` 元数据。
  - `Model.js` 纯函数模块提供基于 ID 哈希的优雅图标、缩写与主色调降级演算。
- **反向模式轮转 (`omni-profile cycle --reverse`)**：
  - 引擎与 CLI 工具扩展 `--reverse` 参数，支持逆向模式快速切换。

---

## [v1.1.0] - 2026-09-14

### 👤 用户自定义与模式覆盖 (User Custom Profiles)
- **用户配置目录支持**：支持从 `~/.config/omnipal/profiles/*.json`（支持 `OMNIPAL_USER_PROFILES_DIR` 环境变量覆盖）自动加载自定义配置模式。
- **配置覆盖与新模式扩展**：同名 `id` 自动优先覆盖系统内置预设，新 `id` 自动注册为可切换与可循环模式。
- **配置文件编目查看**：新增 `omni-profile list [--json]` 命令，输出所有模式元数据、来源渠道（project/user）及覆盖标记。
- **动态模式轮转**：`cycle_mode` 与顶栏指示器动态感知所有用户模式，顺序为 `omarchy -> windows -> mac -> [自定义模式按字典序] -> omarchy`。
- **顶栏指示器适配**：`omni.mode-indicator` 针对未知自定义模式提供优雅图标降级（`◇`）与前缀大写缩写。
- **校验工具增强**：`scripts/check_consistency.py` 与自动化单元测试全面覆盖用户配置文件的合法性验证与错误阻断。

### 🪟 丰富窗口吸附布局 (Rich Snap Layouts)
- **五种全新窗口吸附动作**：
  - `snap_center` (`omni-profile snap center`)：窗口居中展示（屏幕有效区域 60% 宽、70% 高度浮动展示）。
  - `snap_third_left` (`omni-profile snap third-left`)：窗口吸附并缩放至左侧 1/3。
  - `snap_third_right` (`omni-profile snap third-right`)：窗口吸附并缩放至右侧 1/3。
  - `snap_two_thirds_left` (`omni-profile snap two-thirds-left`)：窗口吸附并缩放至左侧 2/3。
  - `snap_two_thirds_right` (`omni-profile snap two-thirds-right`)：窗口吸附并缩放至右侧 2/3。
- **纯 Compositor 级 Lua 几何计算**：基于 Hyprland Lua 原生 `hl.dsp.window.resize` 与 `hl.dsp.window.move`，实时感知显示器 `reserved` 保留区域（避开 Omarchy 26px 顶栏），零延迟执行，坚守 Hard Stop H-1（零文件写入）。
- **HUD 吸附视觉反馈同步**：`omni.snap-feedback` 新增对居中、1/3 与 2/3 区域的高亮动效几何演算，平滑半透明过渡。

---

## [v1.0.0] - 2026-09-14

### 🚀 核心架构与运行时 (Phase 0)
- **纯内存热加载引擎**：通过 Omarchy Hyprland Lua 引擎 (`hyprctl eval`) 实施按键动态注入与解绑，热切换延迟低于 5ms。
- **单源标准 Schema (`schema/actions.json`)**：统一归一化 19 项窗口、分屏、导航、应用及系统主控动作。
- **三大习惯模式 Profile**：
  - `windows`：Windows 11 习惯模式（Alt+F4、Win+方向键、Win+E、Ctrl+Shift+Esc 等）。
  - `mac`：macOS 习惯模式（Super+Q、Super+Space、Super+Shift+3/4、Super+Up 等）。
  - `omarchy`：原生无拦截平铺模式。
- **原子状态广播**：运行时状态位于 `/run/user/$UID/omnipal/state.json` (tmpfs)，实现 Quickshell 与 CLI 的零轮询通信。
- **信号安全恢复机制**：捕获 SIGINT/SIGTERM/SIGHUP 与 atexit，异常退出自动回退至基线。

### 🧩 Quickshell 专属插件 (Phase 1 & Phase 2)
- **`omni.mode-indicator`**：Top Bar 状态栏指示器，展示当前习惯模式与状态，支持左/中/右键交互。
- **`omni.cheat-sheet`**：快捷键 HUD 速查层，支持按分类检索与实时模糊搜索。
- **`omni.settings`**：图形化设置与配置面板，支持模式切换、状态监测与一键还原。
- **`omni.snap-feedback`**：分屏视觉高亮反馈 HUD，支持半透明动画与 400ms 自动平滑淡出。
- **`omni.overview`**：基于 `hyprctl clients` 的零截图任务视图，符合 Hard Stop H-2，支持工作区筛选与 Del 关闭。
- **`omni.mac-dock`**：居中悬浮 Dock 栏，支持已运行窗口聚合与一键聚焦。

### 🛡️ 深度打磨与稳定性加固 (Phase P)
- **Hyprland Socket2 动态解析与自愈守护**：实时监听 `configreloaded>>`，重载配置后自动重新覆盖活动快捷键。
- **失败回滚 (Rollback on Error)**：`switch_mode` 若遇底层执行异常，自动回滚至基线，杜绝半应用状态。
- **系统诊断工具 (`omni-profile doctor`)**：一键检查 Daemon、Socket2 连通性、Live Binds 匹配度与 Schema 一致性。
- **去本机化规范**：移除所有硬编码绝对路径，规范化安装脚本与文档。

### 📊 质量门禁与工程化验证 (Phase Q)
- **一键发布门禁脚本 (`scripts/release-check.sh`)**：涵盖一致性、单元测试、基准延迟门禁与静态合规。
- **详尽基准测试报告 (`docs/BENCHMARK.md`)**：提供 10 轮测试数据与毫秒级图表。
- **已知限制说明书 (`docs/KNOWN_ISSUES.md`)**：说明环境依赖与边界。
- **验收报告 (`docs/ACCEPTANCE_REPORT.md`)**：全项完成真机清单验收。
