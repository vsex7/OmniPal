# omni.settings

OmniPal 控制中心面板（Quickshell 插件，聚焦配置持久化与按应用自动切换规则）。

## 特性

- **可选配置持久化**：原生 `ToggleSwitch` 经共享 `OmniCli.qml` 调用 `omni-profile persist status|enable|disable` 读写（同时展示当前持久化的模式、策略与更新时间）；模式切换、窗口策略、浮动比例与标题栏快捷控制位于顶栏右键菜单 `omni.mode-indicator`。
- **按应用自动切换（App Rules）**：管理 `app_rules.json`——总开关、默认回退模式、精确/前缀/正则规则增删与启停、「填入当前应用」（`hyprctl activewindow -j`），并对窗口类名做合法性校验与 `--` 参数隔离。
- **底部固定入口提示**：通过 `omni-profile cheatsheet --json` 动态提取 `schema/fixed_bindings.json` 中的全局固定入口组合键。
- **双语与系统跟随**：支持 `en / zh` 切换并写入 `$XDG_CONFIG_HOME/omnipal/language`（缺失时跟随 `Commons.I18n.language`）。
- **状态感知**：实时监听 `$XDG_RUNTIME_DIR/omnipal/state.json` 与 `app_rule.json`，展示当前模式、生效绑定数、窗口策略与当前聚焦窗口规则匹配结果。
- **键盘直达**：
  - `Esc`: 输入框聚焦时退回面板焦点，再次按下退出控制中心面板

## 呼出方式

```bash
omarchy-shell shell toggle omni.settings
```
