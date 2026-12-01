# omni.cheat-sheet — OmniPal 快捷键对照表 HUD

按下热键呼出的纯只读内存覆盖层：以 4 列对照矩阵（`快捷键 | Windows 11 | macOS | Omarchy 原生`）
与「仅当前模式」聚焦视图呈现全部快捷键，数据 100% 来自 Engine 单一事实源，插件本体不含任何键位副本。
支持分类快筛胶囊、键帽别名与符号搜索（如 `cmd` / `win` / `prtsc` / `⌘`）、悬停功能说明、
物理质感键帽（⌘ / ⊞ Win / Super）以及按住修饰键实时高亮当前模式匹配条目。

对应 `docs/features.md` 的 HUD 功能项，遵守 `AGENTS.md` §2、§4.2 与 H-1/H-6/H-7。

## 边界

- 只读：不调用 `hyprctl keyword`，不注入/解绑任何绑定，不写 `~/.config/hypr/`、`/usr/share/omarchy/`、`~/.config/omarchy/shell.json`。
- 无常驻轮询：仅在打开或按 `R` 刷新时单次拉取数据（通过请求序列号过滤过期响应），并监听 `app_rule.json` / `language` 文件变更。
- 拿不到数据时展示降级提示文案，不抛异常。
- 跨插件跳转设置页通过 `omarchy-shell shell summon omni.settings {}` 执行。

## 数据流

```
CheatSheet.qml ──Process──▶ omni-profile cheatsheet --bundle --json
                               (单次调用返回 status / modes.{windows,mac,omarchy} / platform / doctor.takeovers)
```

- 进程通过精确行哨兵（`<<<OMNI_REQ>>>`、`<<<OMNI_BUNDLE>>>`、`<<<OMNI_RC>>>`、`^NO_CLI$`）判断 CLI 状态，并在每次执行时注入 `$HOME/.local/bin` 至 `PATH` 以兼容图形会话环境。

## 文件

| 文件 | 职责 |
|---|---|
| `manifest.json` | 插件清单，`kinds: ["overlay"]`、`keepLoaded: true` |
| `CheatSheet.qml` | 展示层：`OverlayWindow` + 4 列对照矩阵 / 当前模式聚焦视图 + 分类胶囊条 + 轻量滚动条 + 接管原生快捷键折叠分组 + 悬停说明栏 + 实时修饰键高亮 |
| `KeyCell.qml` | 可复用单元格组件：拆分渲染组合键物理键帽（⌘ / ⊞ Win / Super）与修饰键实时高亮 |
| `OnboardingDialog.qml` | 首次上手指南弹窗（`G`）：含硬件平台智能推荐、一键选择 `Windows 11` / `macOS` / `Omarchy 原生` 模式与 3 个固定入口展示 |
| `CheatSheetData.js` | 纯函数：双语分类标题与模式名映射、矩阵合并与视图/分类过滤、组合键拆分与键帽转译（`formatKeyCap`）、键帽/别名搜索索引（`searchableKeyText`）、多修饰键精确匹配（`matchesComboModifiers`）、搜索高亮（`highlightMatches`） |

## 键盘与交互

- `Esc` / 点击遮罩：关闭上手指南或退出 HUD
- `/`：聚焦搜索框（支持动作名、描述、分类及键帽别名/符号如 `cmd` / `win` / `prtsc` / `⌘`；`Esc` 清空或返回列表）
- `Tab` / `Shift+Tab`：循环切换分类胶囊
- `V`：切换视图（全部模式 4 列矩阵 ↔ 仅当前模式聚焦视图）
- `T`：展开 / 折叠「接管的 Omarchy 原生快捷键」分组
- `R`：重新读取快捷键数据
- `G`：打开 / 关闭上手指南（支持跳转设置）
- `↑↓ PgUp PgDn Home End`：列表滚动（亦支持右侧轻量滚动条点击/拖拽）
- 悬停行：在底栏展示完整功能说明（聚焦视图中直接内联显示）
- 按住 `Super` / `Alt` / `Ctrl` / `Shift`：实时高亮当前模式中匹配所有按下修饰键的条目与键帽

## 呼出方式

```bash
omarchy-shell shell toggle omni.cheat-sheet '{}'
omarchy-shell shell summon omni.cheat-sheet '{"view":"current"}'
omarchy-shell shell summon omni.cheat-sheet '{"guide":true}'
```

## 降级矩阵

| 情况 | 表现 |
|---|---|
| 未安装 / 找不到 `omni-profile` | 「未找到 OmniPal 命令行工具」+ 安装提示（`omni-profile status`） |
| CLI 非零退出 | 「读取快捷键失败（退出码 N）」+ `omni-profile cheatsheet --bundle --json` |
| 输出不是合法 JSON / 缺少模式数组 | 「解析 Engine 输出失败」+ 版本一致性提示 |
| 搜索词 × 分类 / 视图过滤后无结果 | 「没有匹配的条目」+ 换词 / 点击「全部」或切换全部模式重试提示 |
| `status` 不可读但键位可读 | 表格照常显示，头部标注「Engine 状态未知」 |
