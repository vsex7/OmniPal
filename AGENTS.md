# OmniPal — AGENTS.md

本文档是给编码代理（AI Agent）与人类开发者的最高优先级工程约束文件。所有需求评估、代码生成、Bug 修复与重构必须严格遵守本文档。若仓库内其他说明文档或历史归档文档（如 `docs/ROADMAP_TO_V1.md`、`docs/allm.md`）与本文档或 `schema/*` / `profiles/*` 冲突，一律以本文档的安全与架构边界为准。

- **项目版本对应**：OmniPal v2.0.0
- **最后更新**：2026-12-01

---

## 1. 项目本质（必须牢记）

OmniPal 是一个运行在 Omarchy（Hyprland + Quickshell）上的**纯运行时内存热切换**肌肉记忆引擎，辅以必要的轻量界面。

- 核心是内存中的绑定 Overlay（基于 Hyprland Lua / IPC），而不是配置文件生成器。
- 严守零 Hyprland 配置污染，外部落盘严格受限于白名单，退出与卸载必须完整可逆。
- 目标是比 Omapala 更干净、更轻、更快，绝不把 Omapala 的重型复杂系统重做一遍。

**严禁把项目做成**：
- 重型配置管理系统或完整配置事务编译器
- 多职责耦合的庞大“上帝类” Engine
- 写 `~/.config/hypr/` 配置文件的工具
- 包含复杂窗口动态打标或使用习惯统计追踪的系统

---

## 2. 架构铁律

1. **合成器控制权唯一（绑定与窗管收口）**
   只有 Engine 可以修改 Hyprland 绑定与执行窗口调度。插件只负责展示与触发，**严禁**调用 `hyprctl keyword bind/unbind`，也**严禁**在 QML/JS 中直接拼装 `hyprctl dispatch` 或 `hyprctl eval` 操作窗口——所有模式切换、窗口策略、贴靠与窗管动作必须经由 `omni-profile` CLI 或受控 IPC 交由 Engine 执行。

2. **双态恢复契约（运行期 `restore` vs 退出/卸载 `teardown`）**
   必须严格区分以下两种恢复语义，杜绝孤儿热键与状态残留：
   - **运行期切回原生模式（`omni-profile restore` / `switch omarchy`）**：移除当前模式 Overlay，原地还原（必要时 `reload` 兜底）所有被覆盖的原生绑定（含 `code:NN` 键码绑定），按保存记录跨工作区还原窗口策略与浮窗状态，并**保留** `schema/fixed_bindings.json` 定义的固定入口热键。
   - **守护进程退出与系统卸载（收到 `SIGTERM`/`SIGINT`/`SIGHUP` 退出或执行 `uninstall.sh`）**：执行完整 **Teardown**——在完成上述全部原生绑定与工作区布局/浮窗状态还原的同时，**必须一并解绑所有 OmniPal 固定入口热键**，做到零绑定残留；且守护进程退出时的恢复严禁改写 `persistence.json` 中记录的用户上次模式。
   - **原子恢复顺序**：在合成器端绑定与窗口策略确认恢复成功**之前**，严禁提前删除 `active_overlay.json` 或清空恢复账本，确保异常失败后可安全重试。

3. **单一事实源（SSOT）**
   - 所有动作、快捷键、固定入口、系统保护键位与贴靠布局定义**只存在于** `schema/`（`actions.json`、`fixed_bindings.json`、`protected_bindings.json`、`snap_layouts.json`）与 `profiles/*.json`。
   - 修饰键别名归并（如 `WIN`/`MOD4`/`LOGO` → `SUPER`，`CONTROL` → `CTRL`）与组合键排序规范必须在一致性校验、配置导入、运行期过滤与速查表中复用同一套函数。
   - Python 引擎、CLI、QML/JS、测试与文档中**严禁**硬编码快捷键列表、模式绑定计数或独立翻译表副本；`schema/actions.json` 中的每个可执行动作必须在引擎分发层存在明确映射，并由 `scripts/check_consistency.py` 强门禁校验。

4. **宿主机落盘白名单与持久化隔离**
   严禁写入 `~/.config/hypr/` 下任何文件（H-1 铁律）。除内存运行时目录 `$XDG_RUNTIME_DIR/omnipal/`（或 `$OMNIPAL_RUN_DIR`）外，宿主机**仅允许**写入以下白名单路径，且每项必须对应明确的恢复/卸载清理责任：
   - `~/.config/omnipal/`（或 `$OMNIPAL_CONFIG_DIR`）：
     - **受管状态文件（`uninstall.sh` 必须全部清理）**：
       - `persistence.json`：默认记忆用户主动选择的 `profile`、`window_policy` 与 `titlebars`，支持 `omni-profile persist disable` 显式关闭。**应用规则自动切换（App Rules）与 `benchmark` 严禁改写持久化基准**；文件损坏或读取异常时必须告警并保持安全降级，严禁静默覆写翻转为开启。
       - `workspace_layouts_ledger.json`：持久化记录被窗口策略修改前的工作区原始布局与原文件备份，防止重启后 tmpfs 清空导致原布局账本丢失或被污染；`restore --teardown` 与 `uninstall.sh` 负责按账本还原并清理该文件。
       - `onboarding.json`、`menu.json`、`language`、`policy-audit.log*`。
     - **用户自有配置（`uninstall.sh` 默认保留，目录仅在为空时移除）**：`profiles/*.json`、`app_rules.json`、`terminals.json`。
   - `~/.config/omarchy/extensions/omarchy-menu.jsonc`：仅允许写入带 `BLOCK_BEGIN`/`BLOCK_END` 标记的独立区块，`menu uninstall` 与卸载脚本负责精确剥离。
   - `~/.local/state/omarchy/workspace-layouts/<ws_id>.lua`：仅在窗口策略覆盖工作区布局（`floating`/`scrolling`）且合成器 Lua 生效后按白名单同步，必须记录原布局并在切回、退出或卸载时**遍历所有已修改工作区**完整还原。
   - 安装部署软链接与服务单元（由 `install.sh` 创建、`uninstall.sh` 结合 `~/.local/share/omnipal/created-dirs` 逆序安全清理）：`~/.local/bin/omni-profile`、`~/.config/omarchy/plugins/omni.*`、`~/.config/systemd/user/omnipal.service`。
   - 宿主插件注册：`install.sh` / `uninstall.sh` 严禁直接改写 `~/.config/omarchy/shell.json` 文本；在图形会话在线时，允许通过官方命令 `omarchy-shell -q shell rescanPlugins`、`omarchy plugin enable/disable`、`omarchy bar put omni.mode-indicator --section right` 完成受控启用与卸载清理。
   - **除上述白名单外，严禁向宿主机任何其他路径写入文件。**

5. **多进程并发锁与信号安全**
   - 跨 CLI 与 Daemon 的共享状态读写改（`state.json`、`active_overlay.json`、`persistence.json`、`app_rules.json` 等）必须持有进程间 `engine_lock`，在锁内重读最新磁盘状态后再通过进程唯一临时文件原子替换（`os.replace`），严禁无锁 Read-Modify-Write、原地 `O_TRUNC` 截断写或共用固定 `.tmp` 文件名。
   - Daemon 单实例必须使用 `fcntl.flock` 文件锁；进程启动进入耗时逻辑前必须先注册信号处理器，且信号处理器内**只允许置位退出事件（`Event.set()`）**，严禁在信号中断上下文内执行 `print`、持锁、子进程调用或直接 `sys.exit()`。

---

## 3. 技术边界与禁止事项（Hard Stop）

以下事项**严禁实现或变相绕过**，除非用户明确要求并同步修订本文档：

| 编号 | 禁止项 | 强制边界说明 |
|------|--------|--------------|
| H-1 | 写入用户 Hyprland 配置 | 严禁创建或修改 `~/.config/hypr/` 下的 `bindings.lua` 或任何配置文件 |
| H-2 | 拦截通用应用内快捷键 | 严禁全局劫持 Ctrl+C/V/Z 等应用快捷键；唯一批准例外（v1.9.0）：`mac` 模式有限 `Cmd→Ctrl` 转发，必须采用纯 Hyprland Lua 闭包实现、零外部进程，且终端窗口自动改发 `Ctrl+Shift` 以保护 `Ctrl+W` 删词与 `Ctrl+C` 中断语义 |
| H-3 | 外部全局输入重映射依赖 | 严禁引入 `keyd`、`kanata`、`ydotool` 等外部输入守护依赖（保持纯 Python 标准库 + Hyprland Lua） |
| H-4 | 实时鼠标拖拽吸附 | 窗口贴靠仅允许通过键盘快捷键或布局选择器触发 |
| H-5 | 窗口像素缩略图抓取 | `omni.overview` 仅允许使用合成器窗口元数据与系统图标，严禁 `screencopy`/截图抓取像素；底部 Dock 直接协同 Omarchy 4.5+ / 4.6 原生 Dock，禁止自建 Dock 插件 |
| H-6 | 修改 `/usr/share/omarchy/` | 系统 Omarchy 目录仅作只读参考，严禁写入 |
| H-7 | 直接或静默修改 `shell.json` | 引擎、守护进程与安装脚本严禁直接改写 `~/.config/omarchy/shell.json` 文本；`install.sh` / `uninstall.sh` 仅可在图形会话在线时调用官方 `omarchy plugin enable/disable` 与 `omarchy bar put` CLI 受控启停插件 |
| H-8 | 重型多职责守护逻辑 | Engine 必须保持轻量与模块解耦，严禁演化为多职责“上帝类” |

---

## 4. 目录职责与模块化边界

### 4.1 核心分层与模块约束

- `bin/omni-profile`：轻量 CLI 参数解析与命令分发入口。
  - `--help` 及只读查询子命令（`status`、`list`、`diff`、`cheatsheet` 等）严禁在参数解析前触发文件写入、快照生成或配置迁移副作用。
  - 严禁反向 `import scripts.*`（共享校验逻辑应下沉至 `engine/omnipal/`）。
- `engine/omnipal/`：模块化核心实现（`engine/engine.py` 仅保留精简 PEP 562 兼容转发层），严格按职责拆分为 `paths.py`、`util.py`、`hypr_ipc.py`、`profiles.py`、`validation.py`、`app_rules.py`、`window_ops.py`、`snap.py`、`diagnostics.py`、`core.py`、`daemon.py`：
  - `core.py`：聚焦按键 Overlay 状态机与模式切换协调（严格控制 `< 800` 行，禁止向单一类继续堆塞外围职责）。
  - `hypr_ipc.py`：唯一收口 `hyprctl` 子进程执行、Socket 探测与 Lua Registry Stash/Unstash 的通信层。所有 `hyprctl` 调用必须显式设置 `timeout`，所有拼入 Lua 的外部数据（含窗口地址、类名、工作区 ID、命令参数）必须经过严格的格式校验或 `lua_str()` 转义。
  - `paths.py`：运行期与配置路径解析。内部模块必须通过 `paths.<NAME>` 模块属性或路径函数动态读取，**严禁**使用 `from engine.omnipal.paths import STATE_FILE` 按值拷贝常量导致运行期目录重定向（`OMNIPAL_RUN_DIR`）分裂。
  - `profiles.py` / `validation.py` / `app_rules.py` / `util.py` / `daemon.py`：分别负责 Schema/Profile 加载与转发编译、静态/导入一致性校验、按应用自动切换规则、锁与原子写工具、Socket2 事件监听守护（按字节缓冲按行切分后再做 UTF-8 解码，并用上下文管理器确保 Socket FD 不泄漏）。
  - `window_ops.py` / `snap.py` / `diagnostics.py`：分别负责窗口策略/标题栏/桌面最小化/窗管动作、窗口贴靠与撤回历史栈、`doctor`/`benchmark`/安装校验。**窗口浮动与滚动布局必须直接委托 Omarchy 4.5+ / 4.6 原生 `o.workspace_mode`，严禁重造 `openwindow>>` 坐标级联或 `floated_by_omnipal.json`。**操作 `hyprbars` / `omarchy-hyprland-titlebars` 时（含 `enabled = true` 与 `enabled = false`），Lua 必须先校验 `type(hl.plugin) == "table" and hl.plugin.hyprbars`，避免插件尚未加载时在开机阶段触发 `unknown config key 'plugin.hyprbars.enabled'`。
- `schema/` + `profiles/`：全仓唯一静态事实源。
- `plugins/`：Quickshell 界面层（`omni.mode-indicator`、`omni.cheat-sheet`、`omni.settings`、`omni.snap-feedback`、`omni.overview`）与 `plugins/shared/` 共享层。
- `scripts/` + `tests/`：安装（`install.sh`）、卸载（`uninstall.sh`）、一致性检查（`check_consistency.py`）、QML 静态检查（`qmllint.sh`）、发布门禁（`release-check.sh`）与自动化测试套件。

### 4.2 Quickshell 插件与共享层规范

- 插件 ID 统一为 `omni.<name>`，必须包含合法 `manifest.json`（版本号与引擎 `__version__` 严格一致）。
- **共享资产与插件自洽机制**：`omarchy-plugin-validate` 严禁插件目录内含任何软链接；`plugins/shared/` 作为仓库唯一模板源维护公共样式、图标、国际化（`I18n.js`）与基础容器，各 `plugins/omni.*` 目录内必须存放与 `plugins/shared/` 字节完全一致的普通文件（零软链接，严禁手工魔改单插件内副本，由 `scripts/check_consistency.py --sync-shared` 统一同步并校验）。
- **宿主沙盒、安全渲染、样式 Token 与 CLI 调用边界**：
  - QML 字体 Token 必须对齐当前 Omarchy Shell `Commons/Style.qml`（Omarchy 4.6 使用 `Style.font.caption` / `bodySmall` / `body` 等；严禁使用已移除的 `Style.font.xs`）。
  - 所有渲染动态外部文本（窗口标题、类名、规则名、搜索词等）的 QML `Text` 元素必须显式设置 `textFormat: Text.PlainText`，防止富文本/标签注入。
  - 在 Omarchy Shell 权限模型下，`overlay` 类型插件调用 `root.shell.summon` 仅能操作自身 `pluginId`；**跨插件唤醒**必须统一使用 `Quickshell.execDetached(["omarchy-shell", "shell", "summon", "<target_id>", payload])`。
  - 调用 CLI 时必须兼容 `~/.local/bin/omni-profile` 路径兜底（应对图形会话 `PATH` 不含 `~/.local/bin` 的场景），向 CLI 传递窗口类名等动态参数时必须加 `--` 或禁止前导 `-` 以防选项注入。
  - Engine 未运行或异常退出时必须优雅降级，严禁高频无限双定时器轮询或抛出导致 Shell 崩溃的异常。

---

## 5. 开发、测试与宿主机安全隔离铁律

1. **严禁污染开发者宿主机真实桌面（最高安全红线）**
   OmniPal 直接操控桌面热键与窗口状态。编码代理在执行单元测试、`benchmark`、`doctor` 或命令行验证时，**必须强制启用环境隔离**：
   - 设置 `PYTHONDONTWRITEBYTECODE=1`（禁止在仓库留下 `.pyc`）；
   - 将 `HOME`、`XDG_CONFIG_HOME`、`XDG_RUNTIME_DIR`、`OMNIPAL_RUN_DIR`、`OMNIPAL_CONFIG_DIR` 指向临时目录（`mktemp -d`，用完清理）；
   - 启用 `OMNIPAL_DRY_RUN=1` 或在 `PATH` 最前注入 `tests/fakebin` 并覆盖 `HYPRLAND_INSTANCE_SIGNATURE`。
   - 未经用户明确要求，**严禁**对宿主机真实会话直接运行 `install.sh`、`uninstall.sh` 或不带隔离的 `omni-profile switch/restore/benchmark`。

2. **交付前硬验证闭环（Verify Before Done）**
   任何代码、Schema 或 QML 修改完成后，交付前必须实跑并通过以下全部门禁（以实际退出码与输出为准）：
   - 一致性门禁：`PYTHONDONTWRITEBYTECODE=1 python3 scripts/check_consistency.py`
   - 插件包校验：`/usr/share/omarchy/bin/omarchy-plugin-validate plugins/omni.*`（逐个目录通过，零软链接）
   - QML 静态检查：`bash scripts/qmllint.sh`
   - 全量隔离测试：`OMARCHY_REF=/usr/share/omarchy OMARCHY_SHELL=/usr/share/omarchy/shell` + 隔离临时目录运行 `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests`
   - 性能与路径门禁：隔离临时目录运行 `omni-profile benchmark --json`（切换/还原均须 `<= 10ms`），且仓库内严禁遗留硬编码用户主目录路径（`/home/<user>`）
   - 工作树卫生检查：`git diff --check` 与 `git status -sb`（严禁遗留 `.tmp`、备份文件或无关改动）

3. **测试质量与禁堆补丁原则**
   - 所有测试文件的 `if __name__ == "__main__": unittest.main()` 必须位于文件最末尾，防止直接运行脚本漏跑用例。
   - 核心绑定切换、Restore/Teardown、信号退出与异常回滚必须具备真实状态与行为断言，禁止仅用源码字符串正则匹配充当假阳性测试。
   - 同一报错连续 2 次修复无效时，严禁继续叠补丁、硬编码特判或用空 `except` 吞异常，必须停下重新定位根因。

---

## 6. 决策优先级（冲突时按此顺序）

1. 宿主机安全与完整可恢复性（Restore / Teardown 原子闭环）
2. 零 Hyprland 配置污染与白名单边界
3. 进程并发安全与切换无闪烁体验
4. 单一事实源与模块简洁度（可读性、可删除性）
5. 界面完整性与扩展功能数量

---

## 7. 一句话红线

> 宁可少做功能，也绝不把项目做成一个沉重、越界写文件、难卸载、状态分裂的系统。

---

**文档结束**

本文件随架构与安全边界变更同步维护；任何新增外部落盘路径或改变默认持久化/恢复语义的改动，必须先获用户批准并更新本文档对应条款。
