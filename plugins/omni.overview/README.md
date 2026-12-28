# OmniPal Overview (`omni.overview`)

单工作区环形窗口切换器与空间迁移视界（GTA 5 武器轮盘风格）。

## 功能特性

- **极坐标武器轮盘渲染**：基于 `Canvas` 与 `OverlayWindow` 渲染当前活动工作区的真实窗口扇区，中心 Hero 面板显示图标、标题、工作区、布局与 PID/分辨率；窄屏（`<1400px`）自动缩放轮盘半径防止与右侧传送目标重叠。
- **零像素抓取 (Zero Pixel Screenshots)**：严格遵循 `AGENTS.md` H-5 铁律，仅消费 `hyprctl -j` 元数据与 `Quickshell.iconPath` 图标，不抓取窗口像素缩略图。
- **受控窗管调度**：所有窗口聚焦、关闭与跨工作区迁移均通过 `omni-profile window focus|close|move -- <addr>` 交由 Engine 统一执行（先校验 `^0x[0-9a-fA-F]+$`）。
- **拖放迁移传送门 (`BlackHole`)**：长按窗口扇区拖拽至右侧传送框，即可将窗口静默迁移至目标工作区。
- **全键盘流操作**：
  - 直接打字：支持英文与中文等 Unicode 窗口标题/类名实时模糊搜索（排除 `Ctrl` / `Meta` / `Alt` 组合键）
  - `Tab` / `Shift+Tab` / 方向键 / `Alt+h/j/k/l`：在窗口扇区间循环选择
  - `Enter`：聚焦选定窗口并退出概览
  - `Esc`：取消待确认关闭 → 清空搜索 → 退出概览
  - `Delete` / `Alt+x`：关闭选中窗口——首次按下提示「再按一次关闭」，~2 秒内再按才执行关闭（无撤销）
  - `Alt+m`：把选中窗口移至目标工作区
  - `Alt+1-9`：直达第 1–9 个窗口（纯数字键进入搜索）
  - `Backspace`：删除搜索字符
- **高 DPI 多屏适配**：自动读取当前 `focused` 显示器逻辑尺寸。

## 快捷键

- 固定入口：`Super + Alt + O`
- Windows 模式：`Super + Tab`
- macOS 模式：`Super + Up`
- 命令行唤出：`omarchy-shell shell toggle omni.overview`
