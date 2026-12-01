# omni.mode-indicator

OmniPal 状态栏托盘模式指示器与右键快捷控制面板。

## 功能特性

- **托盘常驻指示器 (BarWidget)**：
  - 实时显示当前激活的快捷键模式（`Windows` / `macOS` / `Omarchy` 及用户自定义模式）
  - 使用单色 Nerd Font 字形图标（`Icons.js`）与名称区分模式，配色统一跟随 `qs.Commons` 主题令牌
  - 毫秒级监听 `$XDG_RUNTIME_DIR/omnipal/state.json`，零常驻轮询；Engine 离线时按 2s→30s 指数退避重连
- **多功能鼠标交互**：
  - **左键单击**：快速轮转切换模式（`omni-profile cycle`）
  - **右键单击**：呼出/收起快捷控制面板（基于 Omarchy 原生 `KeyboardPanel` + `PanelKeyCatcher`）
  - **中键单击**：直接打开 OmniPal 设置中心（`omarchy-shell shell toggle omni.settings`）
  - **悬浮提示 (Tooltip)**：显示当前模式详情、生效快捷键数量、窗口策略与操作提示
- **右键快捷控制面板**：
  1. **Hero 概览区**：当前模式图标、模式全名、语言切换胶囊 (`en`/`zh`)、模式简写胶囊、生效绑定计数与 Compositor 连通状态
  2. **模式快速切换 (PROFILES)**：动态列出所有可用预设与自定义模式，支持点击与 ~5s 内按 `U` 撤销；应用规则自动切换时标注「自动」与「离开后回到」
  3. **窗口策略与浮动比例**：`跟随模式` / `平铺` / `滚动` / `浮动` 四行（非跟随模式时标题右侧标注「已覆盖 · 生效: ...」），以及「浮动窗口比例」（`native` 原生 / `golden` 边长黄金比 / `silver` 现代白银比 / `area-golden` 面积黄金比）分段选择器
  4. **快捷入口**：速查表、首次使用引导、贴靠布局、概览、窗口标题栏开关、Dock 栏自动隐藏开关（统一复用共享 `OmniCli.qml` 串行探测真实状态）
  5. **系统**：还原 Omarchy 原生模式（2s 内二次点击确认，~5s 内可按 `U` 撤销）、健康诊断
  6. **打开设置**：打开完整控制中心 `omni.settings`
- **优雅降级**：
  - Engine 未运行时显示暂停字形，面板内明确提示停止状态
  - 支持外部点击与 `Esc` 通过 Omarchy 原生 `KeyboardPanel` 协调器自动关闭

## 架构与数据源

- **单一事实源 (SSOT)**：
  - 模式列表来源于 `omni-profile list --json`（离线时使用与 `profiles/*.json` 同步的 `Model.fallbackProfiles()`）
  - 窗口策略与当前模式来源于 `state.json` tmpfs 广播
  - 翻译词典统一来自共享 `I18n.js`，`language` 文件缺失时默认跟随 `Commons.I18n.language`
- **IPC 调用接口 (`omni.mode-indicator`)**：
  ```bash
  omarchy-shell omni.mode-indicator cycle                  # 正向轮转
  omarchy-shell omni.mode-indicator cycleReverse           # 反向轮转
  omarchy-shell omni.mode-indicator togglePanel            # 呼出/收起右键面板
  omarchy-shell omni.mode-indicator openPanel              # 打开右键面板
  omarchy-shell omni.mode-indicator closePanel             # 关闭右键面板
  omarchy-shell omni.mode-indicator getMode                # 获取当前模式标识
  omarchy-shell omni.mode-indicator switchMode mac         # 切换至指定模式
  omarchy-shell omni.mode-indicator getWindowPolicy        # 获取当前窗口策略 (follow-profile / tiled / scrolling / floating)
  omarchy-shell omni.mode-indicator getEffectiveWindowMode # 获取实际生效窗口模式
  omarchy-shell omni.mode-indicator setWindowPolicy floating # 设置窗口策略
  omarchy-shell omni.mode-indicator getFloatingSize          # 获取当前浮动窗口比例 (native / golden / silver / area-golden)
  omarchy-shell omni.mode-indicator setFloatingSize golden   # 设置浮动窗口比例
  omarchy-shell omni.mode-indicator toggleLanguage         # 切换界面语言 (en / zh)
  omarchy-shell omni.mode-indicator getLanguage            # 获取当前界面语言
  ```

## 铁律遵守 (Hard Stops)

- 严守 H-1：不写入 `~/.config/hypr/`，所有操作经由 `omni-profile` CLI 参数数组执行（零 `bash -c` 拼接）
- 严守 H-5：零像素截屏，仅展示字形图标与元数据
- 严守 SSOT：不维护独立快捷键或翻译副本
