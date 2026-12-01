"""Diagnostics, health checks, benchmarks, cheatsheet, and mode takeover diffs."""

import contextlib
import datetime
import io
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine.omnipal import hypr_ipc, paths
from engine.omnipal.profiles import (
    FORWARD_ACTION,
    check_plugin_shared_files,
    find_protected_violations,
    combo_key,
    parse_forward,
    validate_repo_consistency,
)
from engine.omnipal.util import (
    _debug,
    _sig_combo,
    bind_signature,
    combo_signature,
    compositor_mutation_disabled,
    engine_lock,
    find_duplicate_binds,
    format_combo,
)
from engine.omnipal.version import __version__


class DiagnosticsMixin:
    """Cheatsheet, mode takeover diff, hardware recommendation, benchmark, install & doctor checks."""

    def _own_filtered_natives(self) -> Dict[Tuple[int, str], List[Dict[str, Any]]]:
        """Live binds minus everything OmniPal injected (overlay, fixed entries, own action names)."""
        live = self._native_details(self._get_active_overlay()) or {}
        own = {m.get("name") for m in self.actions_catalog.values() if m.get("name")}
        out: Dict[Tuple[int, str], List[Dict[str, Any]]] = {}
        for sig, lst in live.items():
            keep = [n for n in lst if (n.get("description") or "") not in own]
            if keep:
                out[sig] = keep
        return out

    def mode_diff(
        self,
        mode: str,
        live: Optional[Dict[Tuple[int, str], List[Dict[str, Any]]]] = None,
    ) -> Dict[str, Any]:
        """Which Omarchy native binds `mode` takes over, and what they did before."""
        if mode not in self.profiles:
            raise ValueError(f"unknown mode: {mode}")
        if live is None:
            live = self._own_filtered_natives()
        if not self.baseline_bindings:
            self._load_baseline_cache()
        baseline: Dict[Tuple[int, str], List[Dict[str, Any]]] = {}
        for entry in (self.baseline_bindings or {}).values():
            items = entry if isinstance(entry, list) else ([entry] if isinstance(entry, dict) else [])
            for b in items:
                if isinstance(b, dict):
                    baseline.setdefault(combo_signature(b.get("combo", "")), []).append(b)

        source = "live" if live else ("baseline" if baseline else "none")
        bindings = [] if mode == "omarchy" else self._without_fixed(self.profiles[mode].get("bindings", []))
        entries = [(b, False) for b in bindings] + [(b, True) for b in self.fixed_bindings]
        out, seen = [], set()
        for b, is_fixed in entries:
            mod, key = b.get("mod", ""), b.get("key", "")
            ck = combo_key(mod, key)
            combo = format_combo(mod, key)
            if not key or not ck or ck in seen:
                continue
            seen.add(ck)
            sig = combo_signature(combo)
            natives, keys = [], set()
            for n in live.get(sig) or baseline.get(sig) or []:
                k = (
                    n.get("description") or "",
                    n.get("dispatcher") or "",
                    "" if n.get("dispatcher") == "__lua" else str(n.get("arg", "")),
                )
                if k not in keys:
                    keys.add(k)
                    natives.append(n)
            if not natives:
                continue
            meta = self.actions_catalog.get(b.get("action"), {})
            out.append({
                "combo": combo,
                "action": b.get("action"),
                "name": meta.get("name", b.get("action")),
                "fixed": is_fixed,
                "native": [
                    {
                        "description": n.get("description") or "",
                        "dispatcher": n.get("dispatcher") or "",
                        "arg": "" if n.get("dispatcher") == "__lua" else str(n.get("arg", "")),
                    }
                    for n in natives
                ],
            })
        out.sort(key=lambda e: e["combo"])
        return {"mode": mode, "source": source, "count": len(out), "takeovers": out}

    def _pretty_forward_target(self, spec: str) -> str:
        """'CTRL W' -> 'Ctrl+W' for cheatsheet display; falls back to raw."""
        try:
            mods, key = parse_forward(spec)
        except ValueError:
            return str(spec)
        return "+".join([m.capitalize() for m in mods] + [key])

    def omarchy_core_bindings(self) -> List[Dict[str, Any]]:
        """Prominent Omarchy 4.5 native shortcuts aligned with schema/actions.json."""
        specs = [
            ("close_window", "SUPER", "W", "关闭当前窗口"),
            ("close_window", "SUPER", "Q", "关闭当前窗口"),
            ("maximize_window", "SUPER", "F", "最大化/全屏窗口"),
            ("maximize_window", "SUPER ALT", "F", "最大化/全屏窗口"),
            ("toggle_floating", "SUPER", "T", "切换浮动/平铺"),
            ("minimize_window", "SUPER", "M", "最小化窗口到 Dock"),
            ("move_window_monitor_left", "SUPER SHIFT CTRL", "Left", "移动窗口至左侧显示器"),
            ("move_window_monitor_right", "SUPER SHIFT CTRL", "Right", "移动窗口至右侧显示器"),
            ("workspace_next", "SUPER", "Tab", "下一工作区"),
            ("workspace_prev", "SUPER SHIFT", "Tab", "上一工作区"),
            ("app_switch_next", "ALT", "Tab", "切换到下一个应用"),
            ("app_switch_prev", "ALT SHIFT", "Tab", "切换到上一个应用"),
            ("app_launcher", "SUPER", "space", "应用启动器/全局搜索"),
            ("file_manager", "SUPER SHIFT", "F", "文件管理器"),
            ("screenshot_interactive", "", "Print", "交互式截图"),
            ("clipboard_history", "SUPER CTRL", "V", "剪贴板历史"),
            ("emoji_picker", "SUPER CTRL", "E", "Emoji 选择器"),
            ("lock_screen", "SUPER CTRL", "L", "锁定屏幕"),
            ("omarchy_quake", "SUPER", "grave", "Quake 智能体终端"),
            ("omarchy_superwhisper", "ALT", "space", "Superwhisper 语音输入"),
            ("omarchy_input_method", "SUPER", "I", "切换输入法"),
            ("omarchy_workspace_layout", "SUPER", "L", "切换工作区布局"),
            ("omarchy_wallpaper_switcher", "SUPER CTRL", "space", "壁纸切换器"),
        ]
        out = []
        for aid, mod, key, fallback_name in specs:
            name = (self.actions_catalog.get(aid) or {}).get("name") or fallback_name
            out.append({"action": aid, "mod": mod, "key": key, "name": name})
        return out

    def detect_platform_preference(self) -> Dict[str, Any]:
        """Detects hardware vendor/architecture to recommend the most natural profile."""
        vendor = ""
        product = ""
        for p in ("/sys/class/dmi/id/sys_vendor", "/sys/devices/virtual/dmi/id/sys_vendor"):
            try:
                v = Path(p).read_text(encoding="utf-8").strip()
                if v:
                    vendor = v
                    break
            except OSError:
                pass

        for p in ("/sys/class/dmi/id/product_name", "/sys/devices/virtual/dmi/id/product_name"):
            try:
                prod = Path(p).read_text(encoding="utf-8").strip()
                if prod:
                    product = prod
                    break
            except OSError:
                pass

        dt_apple = False
        dt_path = Path("/proc/device-tree/compatible")
        if dt_path.exists():
            try:
                compat = dt_path.read_bytes().decode("latin1", errors="ignore").lower()
                if "apple," in compat:
                    dt_apple = True
                    if not vendor:
                        vendor = "Apple"
            except OSError:
                pass

        vendor_lower = vendor.lower()
        if "apple" in vendor_lower or dt_apple:
            display_vendor = vendor if "apple" in vendor_lower else "Apple"
            return {
                "vendor": display_vendor,
                "product": product or ("Apple Silicon" if dt_apple else "Mac"),
                "recommended_profile": "mac",
                "reason": "检测到 Apple 硬件环境，推荐使用符合 macOS 肌肉记忆的 Command / Option 快捷键方案",
            }
        if vendor:
            return {
                "vendor": vendor,
                "product": product or "PC",
                "recommended_profile": "windows",
                "reason": f"检测到 {vendor} PC 硬件架构，推荐使用对齐 Windows 11 的 Super/Alt 快捷键方案",
            }
        return {
            "vendor": "PC/Generic",
            "product": product or "Linux Device",
            "recommended_profile": "windows",
            "reason": "通用 PC 硬件架构，默认推荐 Windows 11 快捷键方案",
        }

    def cheatsheet(self, mode: Optional[str] = None, include_omarchy: bool = False) -> List[Dict[str, Any]]:
        """Returns structured cheatsheet data from single source of truth."""
        mode = (mode or self.get_state().get("mode", "omarchy")).lower().strip()
        profile = self.profiles.get(mode)
        if not profile:
            return []

        sheet: List[Dict[str, Any]] = []
        seen_cks = set()
        profile_actions = set()
        for b in profile.get("bindings", []):
            action_id = b.get("action")
            action_meta = self.actions_catalog.get(action_id, {})
            mod, key = b.get("mod", ""), b.get("key", "")
            combo = format_combo(mod, key)
            ck = combo_key(mod, key)
            seen_cks.add(ck)
            if action_id:
                profile_actions.add(action_id)
            name = b.get("name")
            if action_id == FORWARD_ACTION and b.get("forward"):
                target = self._pretty_forward_target(b["forward"])
                name = f"{name}（发送 {target}）" if name else f"转发为 {target}"
            if not name:
                name = action_meta.get("name", action_id)
            desc = action_meta.get("description", "")
            if action_id == FORWARD_ACTION:
                when_apps = b.get("when_apps")
                if isinstance(when_apps, list) and when_apps:
                    scope_labels = {"browser": "浏览器", "editor": "编辑器"}
                    scopes = "、".join(scope_labels.get(str(x).lower(), str(x)) for x in when_apps)
                    desc = f"仅在{scopes}生效"
                    fb_action = b.get("fallback_action")
                    if fb_action and fb_action in self.actions_catalog:
                        fb_name = self.actions_catalog[fb_action].get("name", fb_action)
                        desc += f"；其他窗口执行「{fb_name}」"
            sheet.append({
                "action": action_id,
                "key": combo,
                "_ck": ck,
                "name": name,
                "category": action_meta.get("category", "other"),
                "description": desc,
            })

        if mode == "omarchy" or include_omarchy:
            for b in self.omarchy_core_bindings():
                action_id = b["action"]
                if mode != "omarchy" and action_id in profile_actions:
                    continue
                action_meta = self.actions_catalog.get(action_id, {})
                mod, key = b.get("mod", ""), b.get("key", "")
                ck = combo_key(mod, key)
                if ck in seen_cks:
                    continue
                seen_cks.add(ck)
                combo = format_combo(mod, key)
                sheet.append({
                    "action": action_id,
                    "key": combo,
                    "_ck": ck,
                    "name": b.get("name") or action_meta.get("name", action_id),
                    "category": action_meta.get("category", "omarchy"),
                    "description": action_meta.get("description", ""),
                })

        fixed_cks = {combo_key(fb.get("mod", ""), fb["key"]) for fb in self.fixed_bindings}
        sheet = [e for e in sheet if e.pop("_ck", None) not in fixed_cks]
        for b in self.fixed_bindings:
            meta = self.actions_catalog.get(b["action"], {})
            combo = format_combo(b.get("mod", ""), b["key"])
            sheet.append({
                "action": b["action"],
                "key": combo,
                "fixed_key": combo,
                "name": meta.get("name", b["action"]),
                "category": "omnipal",
                "description": "固定入口：所有模式通用",
                "fixed": True,
            })

        merged: List[Dict[str, Any]] = []
        by_action: Dict[tuple, Dict[str, Any]] = {}
        for e in sheet:
            g = by_action.get((e["action"], e["name"]))
            if g is None:
                e = dict(e)
                e["keys"] = [e["key"]]
                by_action[(e["action"], e["name"])] = e
                merged.append(e)
                continue
            if e["key"] not in g["keys"]:
                g["keys"].append(e["key"])
            if e.get("fixed") and not g.get("fixed"):
                for k in ("name", "category", "description", "fixed", "fixed_key"):
                    g[k] = e[k]
        for e in merged:
            e["key"] = " / ".join(e["keys"])
            del e["keys"]
        return merged

    def _collect_takeovers(self) -> Dict[str, Any]:
        """Collects per-mode native shortcut takeovers in a single compositor query."""
        try:
            live_natives = self._own_filtered_natives()
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            _debug(f"native-binds query failed: {e}")
            live_natives = {}
        takeovers: Dict[str, Any] = {}
        for m in self.profiles:
            if m == "omarchy":
                continue
            try:
                takeovers[m] = self.mode_diff(m, live_natives)
            except (OSError, ValueError, subprocess.SubprocessError, KeyError) as e:
                takeovers[m] = {"mode": m, "error": str(e)}
        return takeovers

    def cheatsheet_bundle(self, include_omarchy: bool = False) -> Dict[str, Any]:
        """Returns status, profile metadata, all mode cheatsheets, and takeovers in one read-only call."""
        ordered = ["windows", "mac", "omarchy"]
        mode_ids = [m for m in ordered if m in self.profiles] + sorted(
            m for m in self.profiles if m not in ordered
        )
        modes: Dict[str, List[Dict[str, Any]]] = {
            m: self.cheatsheet(m, include_omarchy=include_omarchy) for m in mode_ids
        }
        return {
            "version": __version__,
            "status": self.get_state(),
            "profiles": self.list_profiles(),
            "modes": modes,
            "platform": self.detect_platform_preference(),
            "doctor": {
                "takeovers": self._collect_takeovers(),
            },
        }

    def benchmark(self) -> Dict[str, Any]:
        """Measures millisecond latency for schema loading, profile switching, and restore."""
        with engine_lock():
            results: Dict[str, Any] = {}
            # Dry-run numbers measure in-memory bookkeeping only; make that
            # explicit so release gates cannot mistake them for real latency.
            results["dry_run"] = compositor_mutation_disabled()
            initial_state = self.get_state()
            prev_mode = initial_state.get("mode", "omarchy")
            prev_policy = initial_state.get("window_policy", self.get_window_policy())
            results["initial_mode"] = prev_mode

            try:
                t0 = time.perf_counter()
                self._load_catalog()
                results["parse_ms"] = round((time.perf_counter() - t0) * 1000, 3)

                t0 = time.perf_counter()
                self.switch_mode("windows", sync_persistence=False)
                results["switch_windows_ms"] = round((time.perf_counter() - t0) * 1000, 3)

                t0 = time.perf_counter()
                self.switch_mode("mac", sync_persistence=False)
                results["switch_mac_ms"] = round((time.perf_counter() - t0) * 1000, 3)

                t0 = time.perf_counter()
                results["restore_ok"] = self.restore(sync_persistence=False)
                results["restore_ms"] = round((time.perf_counter() - t0) * 1000, 3)

                t0 = time.perf_counter()
                self._write_state("omarchy", 0)
                results["state_write_ms"] = round((time.perf_counter() - t0) * 1000, 3)
            finally:
                results["mode_restored"] = False
                if prev_mode != "omarchy" and prev_mode in self.profiles:
                    results["mode_restored"] = self.switch_mode(prev_mode, sync_persistence=False)
                elif prev_mode == "omarchy":
                    self._write_state("omarchy", 0, policy=prev_policy)
                    results["mode_restored"] = True

                current_policy = self.get_window_policy()
                results["policy_restored"] = True
                if (prev_mode == "omarchy" and prev_policy in ("floating", "scrolling")) or prev_policy != current_policy:
                    results["policy_restored"] = self.set_window_policy(
                        prev_policy, source="benchmark-restore", sync_persistence=False
                    )

            return results

    def check_installation(self, home: Optional[Path] = None, fix: bool = False) -> Dict[str, Any]:
        """Checks what install.sh set up and validates plugin directories (zero symlinks + synced shared files)."""
        home = Path(home) if home else Path.home()
        root = self.root_dir.resolve()
        reinstall = f"bash {root}/scripts/install.sh"
        problems: List[Dict[str, str]] = []
        info: Dict[str, Any] = {"cli": "missing", "plugins": {}, "service": "missing", "tokens_in_sync": True}

        cli = home / ".local" / "bin" / "omni-profile"
        if cli.is_symlink() or cli.exists():
            if not cli.exists():
                info["cli"] = "broken"
                problems.append({"problem": f"CLI link {cli} is broken (points to a moved or deleted checkout)", "fix": reinstall})
            elif cli.resolve() != (root / "bin" / "omni-profile"):
                info["cli"] = "other"
                problems.append({"problem": f"CLI link {cli} points to another checkout: {cli.resolve()}", "fix": reinstall})
            else:
                info["cli"] = "ok"
        else:
            problems.append({"problem": f"CLI link {cli} is missing", "fix": reinstall})

        plugins_dir = home / ".config" / "omarchy" / "plugins"
        for src in sorted((root / "plugins").glob("omni.*")):
            if not src.is_dir():
                continue
            link = plugins_dir / src.name
            if not (link.is_symlink() or link.exists()):
                state = "missing"
            elif not link.exists():
                state = "broken"
            elif link.resolve() != src:
                state = "other"
            else:
                state = "ok"
            info["plugins"][src.name] = state
            if state != "ok":
                problems.append({"problem": f"Plugin {src.name} link is {state} in {plugins_dir}", "fix": reinstall})

        # Clean or report deprecated plugin links (omni.mac-dock) and legacy plugins/shared symlink
        if plugins_dir.is_dir():
            for dep_name in ("omni.mac-dock",):
                p_link = plugins_dir / dep_name
                if p_link.is_symlink() or p_link.exists():
                    if fix:
                        try:
                            if p_link.is_symlink() or p_link.is_file():
                                p_link.unlink()
                            elif p_link.is_dir():
                                shutil.rmtree(p_link)
                            _debug(f"Removed deprecated plugin link: {p_link}")
                        except OSError:
                            problems.append({
                                "problem": f"Deprecated plugin link {dep_name} remains in {plugins_dir}",
                                "fix": f"rm -rf {p_link}",
                            })
                    else:
                        problems.append({
                            "problem": f"Deprecated plugin link {dep_name} exists in {plugins_dir}",
                            "fix": f"rm -rf {p_link} 或执行 omni-profile doctor --fix",
                        })

            legacy_shared = plugins_dir / "shared"
            if legacy_shared.is_symlink() or legacy_shared.exists():
                if fix and legacy_shared.is_symlink():
                    try:
                        legacy_shared.unlink()
                    except OSError:
                        problems.append({
                            "problem": f"Legacy shared symlink remains in {plugins_dir}",
                            "fix": f"rm -f {legacy_shared}",
                        })
                elif legacy_shared.is_symlink():
                    problems.append({
                        "problem": f"Legacy shared symlink exists in {plugins_dir} (no longer needed)",
                        "fix": f"rm -f {legacy_shared} 或执行 omni-profile doctor --fix",
                    })

        unit = home / ".config" / "systemd" / "user" / "omnipal.service"
        if unit.exists():
            text = unit.read_text(encoding="utf-8", errors="replace")
            if str(root / "bin" / "omni-profile") not in text:
                info["service"] = "stale"
                problems.append({"problem": f"{unit} points to a different checkout path", "fix": reinstall})
            else:
                info["service"] = "installed"
                try:
                    res = subprocess.run(
                        ["systemctl", "--user", "is-active", "omnipal.service"],
                        capture_output=True,
                        text=True,
                        timeout=3,
                    )
                    status = res.stdout.strip()
                    if status in ("active", "inactive", "failed", "activating", "deactivating"):
                        info["service"] = status
                    if status == "failed":
                        problems.append({
                            "problem": "omnipal.service is in failed state",
                            "fix": "journalctl --user -u omnipal.service -n 50; systemctl --user restart omnipal.service",
                        })
                except (OSError, subprocess.SubprocessError) as e:
                    _debug(f"systemctl query failed: {e}")

        # Verify plugins/omni.* contain zero symlinks and byte-identical copies of plugins/shared/
        try:
            symlink_bad, sync_bad = check_plugin_shared_files(root)
        except OSError as e:
            _debug(f"shared-files check failed: {e}")
            symlink_bad, sync_bad = [], []
        if symlink_bad or sync_bad:
            info["tokens_in_sync"] = False
            if symlink_bad:
                problems.append({
                    "problem": f"Plugin directories contain forbidden symlinks: {', '.join(symlink_bad)}",
                    "fix": "python3 scripts/check_consistency.py --sync-shared",
                })
            if sync_bad:
                problems.append({
                    "problem": f"Shared plugin files out of sync with plugins/shared/: {', '.join(sync_bad)}",
                    "fix": "python3 scripts/check_consistency.py --sync-shared",
                })

        info["problems"] = problems
        return info

    def doctor(self, fix: bool = False) -> Dict[str, Any]:
        """Runs comprehensive diagnostics on daemon, sockets, live binds, and state consistency."""
        report: Dict[str, Any] = {
            "healthy": True,
            "version": __version__,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "daemon": {"running": False, "pid": None},
            "socket2": {"connected": False, "path": None},
            "state": self.get_state(),
            "overlay": {"count": 0, "verified_in_hyprland": 0, "missing": []},
            "consistency": False,
            "window_policy": {
                "policy": self.get_window_policy(),
                "overridden": self.get_window_policy() != "follow-profile",
            },
            "fixed_bindings": sorted(self.fixed_combos()),
            "takeovers": {},
            "issues": [],
            "fixes": [],
        }

        pid_file = paths.PID_FILE
        if pid_file.exists():
            pid = None
            try:
                pid = int(pid_file.read_text(encoding="utf-8").strip())
                os.kill(pid, 0)
                report["daemon"] = {"running": True, "pid": pid}
            except (OSError, ProcessLookupError, ValueError):
                report["issues"].append("Daemon PID file exists but process is not running (stale pidfile)")
            except PermissionError:
                report["daemon"] = {"running": True, "pid": pid}

        sock_path = self._find_socket2_path()
        if sock_path and sock_path.exists():
            report["socket2"]["path"] = str(sock_path)
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.settimeout(1.0)
                    s.connect(str(sock_path))
                report["socket2"]["connected"] = True
            except OSError as e:
                report["issues"].append(f"Socket2 exists at {sock_path} but cannot connect: {e}")
        else:
            report["issues"].append("Hyprland socket2 could not be located")

        overlay = self._get_active_overlay()
        report["overlay"]["count"] = len(overlay)
        live_binds_list = hypr_ipc.query_binds(timeout=1.5)
        if overlay:
            if live_binds_list is None:
                report["issues"].append("Failed to query hyprctl binds")
            else:
                live_descriptions = {
                    b.get("description")
                    for b in live_binds_list
                    if isinstance(b, dict) and b.get("description")
                }
                live_by_sig: Dict[Tuple[int, str], set] = {}
                for b in live_binds_list:
                    if not isinstance(b, dict) or b.get("mouse") or b.get("release") or b.get("submap"):
                        continue
                    desc = b.get("description")
                    sig = bind_signature(b)
                    if desc and sig is not None:
                        live_by_sig.setdefault(sig, set()).add(desc)
                verified = 0
                for item in overlay:
                    name = item.get("name")
                    combo = item.get("combo", "")
                    sig = combo_signature(combo) if combo else None
                    matched = False
                    if name and sig is not None and sig in live_by_sig:
                        matched = name in live_by_sig[sig]
                    elif name and (not combo or sig is None or sig[1].startswith("CODE:")):
                        matched = name in live_descriptions
                    if matched:
                        verified += 1
                    else:
                        report["overlay"]["missing"].append(item.get("combo"))
                report["overlay"]["verified_in_hyprland"] = verified
                if report["overlay"]["missing"]:
                    report["issues"].append(
                        f"Mismatch: {len(report['overlay']['missing'])} binds declared in overlay are absent from compositor"
                    )

        report["conflicts"] = []
        if overlay:
            counts = self._live_bind_counts()
            for item in overlay:
                combo = item.get("combo")
                if combo and counts.get(combo_signature(combo), 0) > 1:
                    report["conflicts"].append(combo)
            if report["conflicts"]:
                report["issues"].append(
                    f"Conflict: {len(report['conflicts'])} overlay combos also have a native bind (fire twice): "
                    + ", ".join(report["conflicts"])
                )
                report["fixes"].append("omni-profile switch <当前模式>（会自动解绑冲突的原生快捷键）")

        report["duplicate_binds"] = {"count": 0, "combos": []}
        try:
            dups = find_duplicate_binds([b for lst in self._live_bind_details().values() for b in lst])
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            _debug(f"duplicate-binds query failed: {e}")
            dups = {}
        if dups:
            total = sum(dups.values())
            report["duplicate_binds"] = {
                "count": total,
                "combos": sorted(f"{_sig_combo(s)} x{n + 1}" for s, n in dups.items()),
            }
            report["issues"].append(
                f"❌ Duplicate binds: {total} extra copies on {len(dups)} key combos ("
                + ", ".join(report["duplicate_binds"]["combos"][:8]) + ")"
            )
            report["fixes"].append("omni-profile restore（会自动合并重复绑定）或 hyprctl reload")

        report["pinned_windows"] = []
        try:
            for c in self.get_windows():
                if c.get("pinned", False):
                    cls_name = str(c.get("class", "") or "unknown")
                    title = str(c.get("title", "") or "")
                    addr = str(c.get("address", "") or "")
                    short_t = title[:24] + ("..." if len(title) > 24 else "")
                    report["pinned_windows"].append({"class": cls_name, "title": short_t, "address": addr})
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            _debug(f"pinned-windows query failed: {e}")

        install = self.check_installation(fix=fix)
        report["install"] = install
        for item in install["problems"]:
            report["issues"].append(item["problem"])
        report["fixes"] += [item["fix"] for item in install["problems"]]

        try:
            from engine.omarchy_version import check_omarchy_version
        except ImportError:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
            from omarchy_version import check_omarchy_version  # type: ignore
        ov = check_omarchy_version(self.root_dir)
        report["omarchy"] = ov
        report["platform"] = self.detect_platform_preference()
        if ov["status"] == "too_old":
            report["issues"].append(
                f"Omarchy {ov['detected']} is older than required {ov['minimum']}; plugins will fail to load"
            )
            report["fixes"].append("Run omarchy-update to upgrade Omarchy")

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            report["consistency"] = validate_repo_consistency(
                self.root_dir, user_profiles_dir=self.user_profiles_dir
            )
        if not report["consistency"]:
            report["issues"].append("Schema or profile consistency validation failed")

        try:
            for p_id, mod, key, reason in find_protected_violations(self.root_dir, self.profiles):
                report["issues"].append(
                    f"Profile '{p_id}' overrides protected system key {mod} {key} ({reason})"
                )
                report["fixes"].append(f"从 '{p_id}' 移除 {mod} {key} 绑定，或改用其他组合键")
        except (OSError, ValueError, KeyError) as e:
            _debug(f"protected-bindings scan failed: {e}")

        try:
            for bad in self.invalid_app_rules():
                report["issues"].append(
                    f"App rule '{bad['class']}' skipped: unsafe regex ({bad['reason']})"
                )
                report["fixes"].append("修改该规则的正则（去掉分组后的量词）或改用 exact/prefix 匹配")
        except (OSError, ValueError, re.error) as e:
            _debug(f"invalid app-rules scan failed: {e}")

        if report["issues"]:
            report["healthy"] = False

        report["takeovers"] = self._collect_takeovers()
        return report
