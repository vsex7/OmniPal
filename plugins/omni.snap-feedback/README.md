# omni.snap-feedback

OmniPal 窗口贴靠反馈 HUD 与 Snap Layouts 交互选择器（Quickshell 插件）。

## 特性

- **双模架构**：
  - **被动 HUD (`interactive: false`)**：无键盘焦点、鼠标穿透，显示目标区域高亮轮廓与物理像素尺寸后自动淡出（在 `Style.reduceMotion` 开启时保持常亮直至 420ms 到期收起，避免 0ms 动画隐身）。
  - **交互式 Snap Layouts (`interactive: true` / `{"zone":"layouts"}`)**：2×3 分屏模板网格，支持两阶纯键盘操作（`1~6` 选模板 → `1~N` 直接贴靠）与鼠标悬停全屏预览；模板 2、3 在 `1/3` 侧栏内划出 `2.5/3`（`83%/17%`）扩展条，悬停/点击 `0..2/3` 落至 `2/3 (67%)`，悬停/点击 `2/3..2.5/3` 高亮合并区域并落至 `2.5/3 (83%)`，悬停/点击 `2.5/3..1` 落至 `0.5/3 (17%)`。
  - **撤回上次窗口大小 (`omni-profile snap undo`)**：每次贴靠前自动在内存运行目录（`$XDG_RUNTIME_DIR/omnipal/snap_history.json`）按窗口记录上一份尺寸、位置与浮动/全屏状态（单窗口最多保留 10 步）；可通过全局快捷键（`Super+Shift+Z` / `Super+Alt+Shift+Z`）、布局选择器头部「撤回」按钮或 `U`/`Z` 键一键返回上一个窗口大小。
  - **一键梯田模式 (`omni-profile snap cascade`)**：通过布局选择器头部「梯田」按钮（位于「撤回」左侧）或 `C` 键，将当前工作区全部普通窗口统一取消最大化、切换为浮动并按当前浮动比例与 48px 对角级联重排，同时自动切换工作区策略为 `floating` 并保留各窗口撤回记录。
- **单一事实源 (SSOT)**：实时监听 `$XDG_RUNTIME_DIR/omnipal/snap_layouts.json`，打开时若模板尚未就绪则主动拉取 `omni-profile snap-layouts --json`；遇到未知 `zone` 时居中显示明确错误提示而非静默画成左半屏。
- **受控执行与安全校验**：通过 `omni-profile snap` 执行贴靠，`zone` 与十六进制窗口地址均经严格格式校验且禁止前导 `-`。
- **双语支持**：读取 `$XDG_CONFIG_HOME/omnipal/language`，缺失时跟随 `Commons.I18n.language`。

## 呼出/测试

```bash
omarchy-shell shell summon omni.snap-feedback '{"zone":"left","interactive":false}'
omarchy-shell shell summon omni.snap-feedback '{"zone":"right","interactive":false}'
omarchy-shell shell summon omni.snap-feedback '{"zone":"layouts"}'
```
