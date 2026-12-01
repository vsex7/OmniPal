# OmniPal design system (Omarchy style)

Single source of truth: `plugins/shared/{I18n.js,Icons.js,OmniCli.qml,OmniTheme.qml,OverlayWindow.qml,Safety.js,Takeovers.js,qmldir}`, copied into each `plugins/omni.*` directory as byte-identical regular files via `python3 scripts/check_consistency.py --sync-shared` (zero symlinks inside `plugins/omni.*`, matching `omarchy-plugin-validate`).
No QML file may contain a hex colour, a literal `Qt.rgba(<number>…)`, `Qt.darker`/`Qt.lighter` (breaks light themes), or `"monospace"` — and translucent menu backgrounds must preserve `Commons.Color.menu.background` alpha — enforced by `tests/test_design_tokens.py`.

## Runtime theme
All 5 plugins (`omni.mode-indicator`, `omni.cheat-sheet`, `omni.settings`, `omni.snap-feedback`, `omni.overview`) consume Omarchy Shell's live theme tokens via `qs.Commons` (`Color.menu`, `Color.popups`, `Color.accent`, `Color.urgent`, `Style.*`, `Border.*`) and `qs.Ui` (`Panel`, `BarIconButton`, `KeyboardPanel`, `OverlayWindow`, `BorderSurface`, `Button`, `ToggleSwitch`, `TextField`, `ButtonGroup`), plus shared `OmniTheme.qml` and `OmniCli.qml`.

Every root plugin tracks live Omarchy palette updates natively through `qs.Commons` and reads optional UI language override from `$XDG_CONFIG_HOME/omnipal/language` (falling back to `Commons.I18n.language` when absent).

## Scales
| token | values | Omarchy origin |
|---|---|---|
| `radius` | `Style.cornerRadius` | hyprland `rounding` |
| `border` | `Border.surfaceSpec(...)` / `Border.controlSpec(...)` | Omarchy Shell border tokens |
| `space` | `Style.space(...)` / `Style.spacing.*` | Omarchy Shell spacing scale |
| `type` | `Style.font.body` (>= 12px) / `Style.font.heading` / `Style.font.subtitle` | Omarchy `[font] base-size` |
| `motion` | `OmniTheme.duration(90 / 140 / 200)` respecting `Style.reduceMotion` | Omarchy Shell motion preference |
| `icons` | Monochrome Nerd Font glyphs in `Icons.js` | No emoji in UI |

## Patterns
- Surfaces flat, using `BorderSurface` + `Style.normalFillFor` / `Style.selectedFillFor` and `Text.PlainText` for dynamic external strings.
- Key-cap chips: `BorderSurface` with `Border.controlSpec`; held modifier highlights row and key cap with `root.accent`.
