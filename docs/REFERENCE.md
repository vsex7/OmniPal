# OmniPal 完整参考

> **肌肉记忆无缝漫游，零配置污染的跨系统快捷键适配框架**  
> 专为 **Omarchy / Hyprland** 深度定制 · 正式版本 **v2.0.0**

OmniPal 为习惯了 **Windows 11** 或 **macOS** 桌面快捷键与操作习惯的用户，在 Omarchy (Arch Linux + Hyprland + Quickshell) 上提供瞬时、无感、零污染的肌肉记忆还原方案。

---

## 🌟 核心特性

- **纯内存热加载（Zero Config Pollution）**：
  - 基于 Omarchy Hyprland Lua 引擎（`hyprctl eval`）进行底层按键绑定与解绑。
  - 极速切换延迟 **< 5ms**，无屏幕闪烁，退出 `mac` 模式等涉及 `code:10..18` 冲突键恢复的场景会按需安全执行 `hyprctl reload` 兜底。
  - **绝不写入任何文件** 至 `~/.config/hypr/`，退出（`SIGTERM`/`SIGINT`/`SIGHUP`）或卸载（`restore --teardown`）时完整恢复基线绑定（含解绑固定入口）与工作区布局。
- **三大内置习惯模式 + 自定义配置支持**：
  - **Windows 11 习惯模式 (`windows`，19 项覆盖)**：Alt+F4 关闭窗口、Win+D 显示桌面/最小化所有窗口、Win+方向键贴靠、Win+Shift+Left/Right 跨显示器移动窗口、Win+E 文件管理器、Win+Tab 概览、Super+Alt+V 剪贴板历史（保留 `Super+V` 给 Omarchy 原生通用粘贴）、`Print` 交互式截图、Win+Shift+S 区域截图、Win+Z 布局选择器等（保留 `Super+Ctrl+L` 锁屏，严守 `Super+Space` 与 `Super+I` 系统保护键位）。
  - **macOS 习惯模式 (`mac`，43 项覆盖)**：Super+Ctrl+Q 锁屏、Super+Ctrl+F 最大化、Super+M / Super+H 最小化、Super+Up 概览视图、Super+Ctrl+←/→ 切换工作区、Super+Shift+3/4 截图、Cmd+Opt+D 切换 Dock、Super+Ctrl+Space 表情选择器（覆盖原生壁纸切换器并由 `diff`/`cheatsheet` 标注来源），配合 22 项基于纯 Hyprland Lua 实现的智能应用快捷键转发（全局 `W`/`T`/`Shift+T`/`F`/`Z`/`Shift+Z`/`S`/`R`/`N`/`1`–`9` 终端自动改发 `Ctrl+Shift`；按应用作用域分流 `L` 浏览器聚焦地址栏 / 非浏览器回退工作区布局切换、`P` 浏览器与编辑器、`[`/`]` 浏览器前进后退）以及 `Super+Tab` / `Super+Shift+Tab` 同工作区窗口切换。
  - **Omarchy 原生模式 (`omarchy`，0 项覆盖)**：零拦截、零覆盖，纯粹的 Hyprland 原生平铺体验，并在速查表中直观展示 Omarchy 4.5+ / 4.6 智能体与原生能力。
  - **用户自定义与覆盖模式**：支持 `~/.config/omnipal/profiles/*.json`，可任意添加专属模式（如 Vim 风格）或按 `id` 覆盖内置预设，支持可选 `"window_mode": "tiled" | "scrolling" | "floating"`，支持自动无缝轮转。
- **全局窗口策略与 Omarchy 4.5+ / 4.6 原生布局委托**：
  - 支持 `follow-profile`（默认）/ `tiled`（平铺）/ `scrolling`（滚动）/ `floating`（浮动）四种策略。
  - `floating` 与 `scrolling` 直接委托 Omarchy 4.5+ / 4.6 原生 `o.workspace_mode`，仅在合成器 Lua 生效后按白名单同步 `~/.local/state/omarchy/workspace-layouts/<ws_id>.lua`，在 `state.json` 记录受改工作区原布局并在切回 `tiled` / `restore` / `teardown` 时遍历全部已修改工作区完整还原。
- **硬件平台智能识别与模式推荐**：
  - `doctor` 与引擎内置 `detect_platform_preference()`，自动读取 DMI 与 Apple Silicon 设备树。
  - Apple 硬件自动推荐 `mac` 方案，PC 硬件自动推荐 `windows` 方案。
- **丰富窗口贴靠布局（Rich Snap Layouts）**：
  - 提供 `left`、`right`、`up`、`down`、`center`（60%x70% 居中展示）、`third-left` / `third-right`（1/3 屏幕分屏）、`two-thirds-left` / `two-thirds-right`（2/3 屏幕分屏）等动作。
  - 基于 Compositor 级 Lua 几何运算，自动扣除 Omarchy 顶栏 `reserved` 区域，执行延迟低于 1ms。
- **可视化贴靠布局选择器（Snap Layouts Picker）**：
  - **Windows 11 Snap Layouts 风格两级交互**：`Win+Z`（Windows 模式）/ `Super+Alt+Z`（macOS 模式）呼出布局菜单，数字键 `1-6` 选模板、方向键聚焦分区、回车贴靠、`Esc` 取消。
  - 单一事实源 `schema/snap_layouts.json`：45 个规范分区 + 6 套布局模板，经 tmpfs 缓存由插件响应式渲染，QML 零硬编码。
- **内存级状态广播（tmpfs）**：
  - 运行时状态存储于 `/run/user/$UID/omnipal/state.json`。
  - Quickshell 插件通过 `Quickshell.Io.FileView` 响应更新，无需后台密集轮询。
- **配置与标题栏持久化（Persistence，默认开启）**：
  - v1.9.0 起持久化默认开启：`switch` / `cycle` / `restore` / `window-policy set` / `titlebars` 成功后，自动把当前模式（profile）、窗口策略（window policy）与窗口标题栏开关状态（titlebars）写入唯一文件 `~/.config/omnipal/persistence.json`（支持 `OMNIPAL_CONFIG_DIR` 重定向；字段：`enabled` / `profile` / `window_policy` / `titlebars` / `updated_at`），重启或合成器配置重载时 daemon 据此恢复上次配置。应用规则自动切换与 `benchmark` 严禁改写该持久化基准；可用 `omni-profile persist disable` 关闭（写入 `enabled:false` 标记，禁用后不再记录）。
  - 持久化仅写该一个文件（纯本地，零上传）；`persist enable`（缺省记录当前模式，可指定模式名与策略/标题栏）可重新开启并快照指定模式/策略/标题栏。
- **全套 5 个 Quickshell 专属插件**：
  1. `omni.mode-indicator`：Omarchy Top Bar 托盘模式指示器与右键快捷控制面板。左键循环轮转模式、右键弹出快捷控制面板（模式一键切换、四选一窗口策略、快捷入口、系统诊断与控制）、中键打开控制中心，深度集成 `KeyboardPanel` 与焦点自动收起。
  2. `omni.cheat-sheet`：快捷键 HUD 速查层，根据单一事实源动态渲染当前有效键位（含首次上手引导与被覆盖原生功能说明），原生模式或加 `--with-omarchy` 自动展示 Omarchy 4.5+ / 4.6 Quake 智能体终端、Superwhisper 语音输入等原生能力。
  3. `omni.settings`：图形化控制中心，可视化切换模式与窗口策略，管理按应用自动切换规则，控制标题栏记忆，预览按键覆盖并提供快捷动作。
  4. `omni.snap-feedback`：分屏动效反馈 HUD，触发窗口贴靠时在屏幕边缘渲染平滑高亮过渡动画，并承载布局选择器交互。
  5. `omni.overview`：当前工作区放射轮盘概览（Radial Wheel Switcher）。仅展示当前活动工作区窗口元数据、实时搜索、聚焦/关闭以及跨工作区转移操作（窗口控制经 `omni-profile window <focus|close|move> <addr> [ws]` 收口至 Engine 执行），**严守 Hard Stop H-5，零像素截图**。
  底部 Dock 由 Omarchy 原生提供。模式快捷键和状态栏入口通过 `omni-profile dock` 调用原生 CLI。4.6 中，切换自动隐藏会把常驻或仅空工作区显示切为自动隐藏，再切回仅空工作区显示。关闭状态由 Omarchy 的 Dock 设置管理。4.5 使用原生的双态自动隐藏开关。`Monologue`、`Omacut`、`Signed` 等原生应用仍纳入自主尺寸保护。

---

## 🚀 快速上手

### 1. 一键安装部署

```bash
git clone https://github.com/vsex7/OmniPal.git
cd OmniPal
bash scripts/install.sh
```

安装程序会自动执行：
- 校验 JSON Schema、按键定义与所有 5 个 Quickshell 插件完整性（每个 `plugins/omni.*` 目录内为零软链接自洽常规文件，通过 `scripts/check_consistency.py --sync-shared` 从 `plugins/shared/` 同步）
- 创建 CLI 软链接至 `~/.local/bin/omni-profile`
- 挂载全套 5 个 Quickshell 插件至 `~/.config/omarchy/plugins/`，并在图形会话在线时通过官方 `omarchy-shell -q shell rescanPlugins`、`omarchy plugin enable` 与 `omarchy bar put omni.mode-indicator --section right` 注册启用（严禁改写 `shell.json`）
- 配置可选的 systemd 用户常驻单元 `omnipal.service`

### 2. 命令行使用

```bash
# 列出所有可用模式（内置与用户自定义）
omni-profile list

# 查看当前生效模式与按键数量
omni-profile status

# 切换至 Windows 11 习惯模式
omni-profile switch windows

# 切换至 macOS 习惯模式
omni-profile switch mac

# 轮转切换模式 (Omarchy -> Windows -> macOS -> 用户自定义 -> Omarchy)
omni-profile cycle

# 查看当前模式的快捷键速查表（终端高亮输出；--with-omarchy 可并排查看 Omarchy 4.5+ / 4.6 原生与智能体快捷键）
omni-profile cheatsheet
omni-profile cheatsheet windows --with-omarchy

# 切换显示桌面 / 最小化当前工作区所有窗口（对齐 Windows 的 Win+D，再次按下恢复）
omni-profile desktop

# 窗口标题栏控制与记忆（支持 on / off / toggle / status，状态自动持久化记忆并跨重启恢复）
omni-profile titlebars toggle
omni-profile titlebars on
omni-profile titlebars off
omni-profile titlebars status

# 查看原生 Dock 的显示状态，或切换自动隐藏
omni-profile dock status
omni-profile dock toggle

# 窗口智能贴靠与撤回（支持 left/right/up/down/center/restore/undo/layouts 等）
omni-profile snap center
omni-profile snap undo

# 列出规范贴靠布局编目（6 模板 × 45 分区，--json 机器可读输出）
omni-profile snap-layouts

# 执行系统健康诊断与一致性校验（含硬件厂商探测与模式智能推荐）
omni-profile doctor

# 解除置顶固定窗口（支持当前焦点窗口、指定窗口地址或 --all 解除全部）
omni-profile unpin
omni-profile unpin --all

# 执行微秒级性能基准测试
omni-profile benchmark

# 查看配置持久化状态（默认开启；禁用后写入 enabled:false 标记）
omni-profile persist status

# 启用/重新启用持久化（缺省记录当前模式，可指定模式名；非法模式将被拒绝）
omni-profile persist enable mac
omni-profile persist enable mac --policy floating   # 同时记住窗口策略（follow-profile / tiled / scrolling / floating）
omni-profile persist enable mac --titlebars on      # 同时记住标题栏状态（on / off）

# 窗口策略与浮动比例：查看或全局覆盖工作区布局与新浮窗默认尺寸
omni-profile window-policy
omni-profile window-policy set follow-profile
omni-profile floating-size status
omni-profile floating-size set golden             # native / golden / silver / area-golden

# 关闭持久化（写入 enabled:false 标记，不再自动记录模式与策略）
omni-profile persist disable

# 查看版本号
omni-profile version

# 瞬间还原至 Omarchy 原生快捷键（保留 3 个固定入口热键）
omni-profile restore

# 彻底卸载级退出还原：清除模式覆盖、解绑全部固定入口并强制还原工作区布局
omni-profile restore --teardown

# 受控窗口动作（由 omni.overview 等插件调用，经 Engine 执行）
omni-profile window focus <addr>
omni-profile window close <addr>
omni-profile window move <addr> <ws_id>

# 把一组快捷键转发给当前窗口（终端自动改为 Ctrl+Shift，如 omni-profile send CTRL W）
omni-profile send <修饰键> <按键> [--class <窗口类名>]

# 列出某个模式会接管哪些 Omarchy 原生快捷键（及它们原来的功能，--json 机器可读输出）
omni-profile diff <模式>

# 按应用自动切换模式的规则管理（详见 docs/APP_RULES.md）
omni-profile rules list
omni-profile rules add <应用类名> <模式>
omni-profile rules toggle <应用类名>
omni-profile rules remove <应用类名>
omni-profile rules test <应用类名>

# 导出 / 导入自定义模式（导入含自定义命令的模式时需确认，或加 -y）
omni-profile export <模式>
omni-profile import <文件> [-y]

# 在 Omarchy 菜单（Super+Space）的 Setup 下注册/移除「快捷键模式」、查看状态
omni-profile menu install|uninstall|status

# 首次上手指南：查看状态 / 下次登录再显示 / 标记已显示（插件调用）
omni-profile onboarding status|reset|claim

# 前台运行守护进程（监听 Hyprland 事件、配置重载后自动恢复模式；通常由 systemd 服务启动）
omni-profile daemon
```

### 3. Quickshell 交互呼出

```bash
# 呼出模式控制中心
omarchy-shell shell toggle omni.settings

# 呼出快捷键速查表 HUD
omarchy-shell shell toggle omni.cheat-sheet

# 呼出多任务概览（Windows 下按 Super+Tab，macOS 下按 Super+Up 亦可直达）
omarchy-shell shell toggle omni.overview

# 测试分屏高亮反馈
omarchy-shell shell summon omni.snap-feedback '{"zone":"left"}'

# 呼出可视化贴靠布局选择器（等同 Win+Z / Super+Alt+Z 快捷键）
omarchy-shell shell summon omni.snap-feedback '{"zone":"layouts"}'
```

---

## 🏗️ 目录结构与单一事实源

```
OmniPal/
├── schema/
│   ├── actions.json          # 动作编目（单一事实源，包含 47 个标准动作定义）
│   ├── fixed_bindings.json   # 3 个全局固定快捷键（Super+Ctrl+/、Super+Alt+I、Super+Alt+O）
│   ├── protected_bindings.json # 系统保护快捷键（Super+Space、Super+I，严禁模式覆盖）
│   └── snap_layouts.json     # 贴靠分区与布局模板编目（45 分区 + 6 模板单一事实源）
├── profiles/
│   ├── omarchy.json          # 原生模式（0 覆盖）
│   ├── windows.json          # Windows 11 习惯模式（19 覆盖）
│   └── mac.json              # macOS 习惯模式（43 覆盖）
├── engine/
│   ├── engine.py             # PEP 562 向后兼容转发层
│   ├── omarchy_version.py    # Omarchy 版本探测与兼容校验
│   ├── onboarding.py         # 首次上手引导状态管理
│   └── omnipal/              # 模块化核心运行时引擎
│       ├── core.py           # 按键 Overlay 状态机与模式切换协调 (< 800 行)
│       ├── window_ops.py     # 窗口策略（委托 o.workspace_mode）、标题栏与受控窗口动作
│       ├── snap.py           # 窗口贴靠执行、布局选择器负载与 LIFO 撤回栈
│       ├── app_rules.py      # 按应用自动切换规则匹配与焦点事件响应
│       ├── diagnostics.py    # doctor、benchmark 与插件安装自检
│       ├── hypr_ipc.py       # 唯一收口 hyprctl / Socket / Lua 通信层
│       ├── profiles.py       # Schema / Profile 加载、别名规范化与转发编译
│       ├── validation.py     # Schema、Profile、贴靠布局与共享插件资产静态校验
│       ├── daemon.py         # Socket2 监听、重载尾沿聚合与信号安全守护进程
│       ├── dock.py           # Omarchy 原生 Dock 可见性读取与切换桥接
│       ├── paths.py          # 运行期与配置路径动态解析
│       ├── util.py           # 进程间锁、原子写入与公共工具
│       └── version.py        # 引擎版本号单一来源
├── bin/
│   └── omni-profile          # 用户主 CLI 工具
├── plugins/
│   ├── shared/               # 公共模板源（I18n.js、Icons.js、OmniCli.qml、OmniTheme.qml、OverlayWindow.qml、Safety.js、Takeovers.js、qmldir）
│   ├── omni.mode-indicator/  # 顶栏模式指示器与右键快捷控制面板
│   ├── omni.cheat-sheet/     # 快捷键 HUD 速查表（含 KeyCell.qml 与 OnboardingDialog.qml）
│   ├── omni.settings/        # 持久化与按应用规则控制中心面板
│   ├── omni.snap-feedback/   # 窗口贴靠视觉反馈 HUD 与布局选择器
│   └── omni.overview/        # 当前工作区放射轮盘概览（零截图设计）
├── scripts/
│   ├── install.sh            # 安装部署脚本
│   ├── uninstall.sh          # 干净卸载与还原脚本
│   ├── check_consistency.py  # 模式、按键与插件共享副本校验/同步工具
│   ├── qmllint.sh            # QML 静态检查脚本
│   └── release-check.sh      # 发布门禁验证脚本
├── tests/
│   ├── fakebin/              # 隔离测试替身（hyprctl 等）
│   └── test_*.py             # 隔离自动化单元测试套件
└── docs/                     # 架构规范与功能说明文档
```

---

## 🛡️ 严格设计约束与安全保证

根据 `AGENTS.md` 架构铁律与 Hard Stop 边界：
1. **[H-1] 零配置篡改**：运行态绝不向 `~/.config/hypr/` 写入任何配置文件；持久化默认开启，仅写 `~/.config/omnipal/persistence.json`（纯本地，零上传），可用 `omni-profile persist disable` 关闭。
2. **[H-5] 零像素截图**：`omni.overview` 与所有插件均通过 `hyprctl` 元数据渲染，避免截屏权限与 GPU 显存浪费。
3. **[SSOT] 单一事实源**：键位与动作定义全部收敛于 `schema/*.json` 与 `profiles/*.json`，QML 插件内绝无按键硬编码。
4. **[H-7] Shell 配置文件隔离**：绝不改写 `~/.config/omarchy/shell.json` 文本；`install.sh` 仅挂载插件目录并在图形会话在线时调用官方 `omarchy plugin enable` / `omarchy bar put` CLI。
5. **双态原子恢复**：运行期 `restore` 还原原生绑定与工作区布局并保留固定入口；守护进程收到 `SIGINT`/`SIGTERM`/`SIGHUP` 退出或执行 `restore --teardown` / 卸载时一并解绑全部固定入口，做到零残留。

---

## 🧹 卸载

想要完全卸载 OmniPal 并还原一切：

```bash
bash scripts/uninstall.sh
```

卸载程序会：
1. 停止 `omnipal.service` / 运行中的守护进程，并执行 `omni-profile restore --teardown` 清除全部热键（含固定入口）且强制还原已修改工作区布局
2. 从 `~/.config/omarchy/extensions/omarchy-menu.jsonc` 精确剥离 OmniPal 标记区块
3. 移除 `~/.local/bin/omni-profile`
4. 调用 `omarchy plugin disable` 停用并移除 `~/.config/omarchy/plugins/omni.*` 软链接，通知 shell 重新扫描
5. 清理 `/run/user/$UID/omnipal` 运行时临时目录
6. 清理白名单受管状态文件（`persistence.json`、`onboarding.json`、`menu.json`、`language`、`policy-audit.log*` 等），保留用户自有配置（`profiles/*.json`、`app_rules.json`、`terminals.json`），目录为空时安全移除

保证系统零受管残留，还原至完全初始状态。
