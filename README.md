**English** | [简体中文](README.zh-CN.md)

<p align="center"><img src="docs/assets/banner.png" alt="OmniPal" width="100%"></p>

# OmniPal

Bring **Windows 11** and **macOS** muscle memory to **Omarchy** (Hyprland + Quickshell) with **zero Hyprland config pollution**: keybind overrides live purely in compositor runtime memory, workspace layouts are tracked and atomically restored, and uninstalling leaves your system spotless.

Includes a Windows 11-style **Snap Layouts** picker with an undo stack, a zero-screenshot **radial window overview**, **48px terraced floating cascades** with frameless **`omni.cascade-badges`** app-icon pills, per-app auto-switching rules, and native Omarchy 4.5+ / 4.6 Dock & titlebar integration.

<p align="center"><img src="docs/assets/demo-cascade.gif" alt="Demo: 48px floating cascade and omni.cascade-badges app icons" width="85%"></p>
<p align="center"><em>48px frameless floating cascade with <code>omni.cascade-badges</code> — click any app icon to focus &amp; raise without warping the cursor.</em></p>

<p align="center"><img src="docs/assets/demo-snap.gif" alt="Demo: Win11 Snap Layouts picker and one-click workspace cascade" width="85%"></p>
<p align="center"><em>Win11-style Snap Layouts picker (<code>Win+Z</code>) and one-click workspace cascade (<code>omni-profile snap cascade</code>).</em></p>

## Why OmniPal?

Omarchy 4.6 ships an opinionated tiling-first workflow with native Dock, scrolling/floating workspace modes, and a searchable keybinding menu (`Super+K`). OmniPal fills the gaps it intentionally leaves out—without `keyd`, `kanata`, or touching `~/.config/hypr/`:

- **Runtime In-Memory Muscle Memory (`windows` / `mac` / `omarchy`)**: Switch keybind profiles in `<10ms` via Hyprland Lua IPC—including 22 pure-Lua `Cmd→Ctrl` & browser navigation forwards in `mac` mode (auto-converting to `Ctrl+Shift` inside terminals)—and restore native bindings cleanly on exit.
- **Per-App Auto-Switch Rules**: Automatically flip profiles when focusing specific apps (e.g., IDEs, browsers, terminals) and return to your baseline when leaving.
- **Win11 Snap Layouts + Undo Stack**: Keyboard-driven halves, thirds, quarters, `83%/17%` splits, a `Win+Z` visual layout picker (`omni.snap-feedback`), `omni-profile snap undo` (up to 10 steps per window), and `Win+D` show-desktop toggle.
- **Frameless Floating Cascade + `omni.cascade-badges`**: Proportional floating presets (`native` / `golden` / `silver` / `area-golden`) with a `48px` diagonal cascade (`omni-profile snap cascade`), plus clickable `42×42` `WlrLayer.Bottom` app-icon badges outside each window's top-right corner—hover for the window title, click to focus & raise without warping the cursor (`--no-warp`).
- **Radial Workspace Overview (`omni.overview`)**: Zero-screencopy (`hyprctl -j` + `.desktop` icons) radial window switcher with instant search, focus, close, and cross-workspace moves.

## Install

```bash
git clone https://github.com/vsex7/OmniPal.git
cd OmniPal && bash scripts/install.sh
```

Requires **Omarchy 4.5.0+** (tested on **Omarchy 4.6.3**). The installer detects your Omarchy version via `omarchy-version` / `pacman -Q omarchy(-dev)` / `$OMARCHY_PATH/version`, links the 6 self-contained Quickshell plugins (zero internal symlinks) into `~/.config/omarchy/plugins/`, and enables them through the official `omarchy-shell` / `omarchy plugin enable` / `omarchy bar put` CLIs—never editing `shell.json` by hand.

Keep the cloned directory in place after installing. To remove everything cleanly (full teardown + ledger cleanup), run:

```bash
bash scripts/uninstall.sh
```

## Quick Start

1. **Pick a mode**: The onboarding guide pops up on first launch—choose `Windows 11`, `macOS`, or `Omarchy Native`.
2. **Try a shortcut**: Hit `Super+D` to show the desktop, `Super+Arrow` to snap a window, or `Super+Z` (`Super+Alt+Z` on macOS) for Snap Layouts.
3. **Check bindings anytime**: Press `Super+Ctrl+/` to open the interactive Cheat Sheet (supports modifier-held live highlighting and `Win` / `Cmd` / `⌘` search aliases).
4. **Control from the top bar**: Left-click the bar mode indicator (`omni.mode-indicator`) to cycle modes; right-click for window policy, floating size presets, titlebars, Dock autohide, overview, and instant restore to native Omarchy.

## CLI Usage

```bash
omni-profile switch windows            # Windows 11 profile (Alt+F4, Super+D, Super+Arrow, Super+Z, etc.)
omni-profile switch mac                # macOS profile (Super+Ctrl+Q, Super+H, Cmd→Ctrl Lua forwarding, etc.)
omni-profile restore                   # Restore native Omarchy bindings (keeps fixed entry points)
omni-profile restore --teardown        # Full teardown: unbind fixed entry points & restore all workspace layouts
omni-profile cheatsheet                # Show active mode shortcuts (--with-omarchy to include native ones)
omni-profile doctor                    # Health diagnostics + hardware platform recommendation
omni-profile desktop                   # Minimize all windows on active workspace / restore on second press
omni-profile snap cascade              # Float & arrange all regular windows in active workspace into a 48px cascade
omni-profile window focus --no-warp -- <addr>  # Focus & raise floating window without warping cursor
omni-profile titlebars toggle          # Toggle floating window titlebars (persisted across reloads/reboots)
omni-profile unpin                     # Unpin active window (Super+O)
omni-profile window-policy set follow-profile  # follow-profile | tiled | scrolling | floating
omni-profile floating-size set golden          # native | golden | silver | area-golden
omni-profile rules toggle <class>              # Enable/disable a per-app auto-switch rule
```

## Fixed Entry Points (Always Available)

These three bindings are injected by the engine across all modes (including Omarchy Native) and cannot be overridden by profiles (`schema/fixed_bindings.json`):

| Shortcut | Action |
|---|---|
| `Super+Ctrl+/` | Cheat Sheet HUD (shows Omarchy 4.5+ / 4.6 native & agent shortcuts in Native mode) |
| `Super+Alt+I` | OmniPal Settings (`omni.settings`) |
| `Super+Alt+O` | Radial Workspace Overview (`omni.overview`) |

`Super+Space` and `Super+I` (Omarchy's input-method switch) are locked in `schema/protected_bindings.json` and validated by `scripts/check_consistency.py`.

## What's Included

- **3 Keybind Profiles**:
  - **Windows** (`profiles/windows.json`, 19 overrides): `Alt+F4` close, `Super+D` show desktop, `Super+Arrow` snap, `Super+Shift+Left/Right` move across monitors, `Super+E` file manager, `Super+Alt+V` clipboard history (keeping `Super+V` for native paste), `Print` interactive screenshot, `Super+Z` Snap Layouts, `Super+Tab` overview.
  - **macOS** (`profiles/mac.json`, 43 overrides): `Super+Ctrl+Q` lock, `Super+Ctrl+F` maximize, `Super+Shift+3/4` screenshots, `Super+Alt+D` Dock autohide, `Super+M`/`Super+H` minimize, `Super+Ctrl+Space` emoji picker, `Super+Tab`/`Super+Shift+Tab` in-workspace window cycle, plus 22 pure-Lua `Cmd→Ctrl` & browser navigation forwards.
  - **Omarchy Native** (`profiles/omarchy.json`, 0 overrides): Zero overrides, pure upstream bindings.
- **6 Quickshell Plugins**:
  - `omni.mode-indicator` — Top-bar indicator & right-click quick control panel
  - `omni.cheat-sheet` — Live-filtered shortcut HUD
  - `omni.settings` — Persistence & per-app rule manager
  - `omni.snap-feedback` — Snap preview HUD & interactive 6-template / 45-zone Snap Layouts picker
  - `omni.overview` — Zero-screenshot radial workspace window switcher
  - `omni.cascade-badges` — `WlrLayer.Bottom` `42×42` app-icon pills beside terraced floating windows (hover title + click-to-raise without cursor warp)
- **Custom Profiles**: Drop JSON files into `~/.config/omnipal/profiles/` or import shared profiles with `omni-profile import`.

## Documentation

- [Per-App Auto-Switch Rules](docs/APP_RULES.md)
- [Custom Profile Guide](docs/PROFILE_GUIDE.md)
- [Full CLI & Feature Reference](docs/REFERENCE.md)
- [Known Issues & Troubleshooting](docs/KNOWN_ISSUES.md)
- [FAQ](docs/FAQ.md)
- [Glossary](docs/GLOSSARY.md)
- [Changelog](CHANGELOG.md)

Requires Omarchy or Hyprland. If you hit an issue, please [open an issue](https://github.com/vsex7/OmniPal/issues) with the output of `OMNIPAL_DEBUG=1 omni-profile doctor`.
