"""Window policy, workspace layout delegation (o.workspace_mode), titlebars, snap, desktop, and window actions."""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from engine.omnipal import hypr_ipc, paths
from engine.omnipal.dock import dock_visibility
from engine.omnipal.profiles import (
    DIALOG_KEYWORDS,
    FLOATING_SIZE_PRESETS,
    OWN_SIZE_CLASSES,
    forward_for_class,
    normalize_floating_size,
    normalize_window_policy,
)
from engine.omnipal.snap import SNAP_HISTORY_MAX_DEPTH, SNAP_HISTORY_MAX_WINDOWS, SnapMixin
from engine.omnipal.util import (
    _debug,
    atomic_write_json,
    compositor_mutation_disabled,
    engine_lock,
    log_policy_write,
    lua_str,
)

_VALID_WORKSPACE_LAYOUTS = frozenset({"dwindle", "scrolling", "floating"})
_VALID_WS_ID_RE = re.compile(r"^[1-9][0-9]*$")


def _is_valid_workspace_id(ws_id: Any) -> bool:
    """Validates numeric positive workspace ID. Named/special workspaces have negative IDs and are skipped."""
    return bool(_VALID_WS_ID_RE.match(str(ws_id or "").strip()))


def _validated_workspace_layout(value: Any) -> str:
    """Returns the layout name if it is on the allowlist, else ''."""
    layout = str(value or "").strip().lower()
    return layout if layout in _VALID_WORKSPACE_LAYOUTS else ""


_OMNIPAL_LAYOUT_MARKER = "-- omnipal-managed\n"
FLOATING_CASCADE_STEP_PX = 48
FLOATING_CASCADE_CYCLE = 5


def _is_cascade_skip_class(cls_name: Any) -> bool:
    """Matches Lua skip_win rules so cascade skips own-size apps and dialogs."""
    cls = str(cls_name or "").lower()
    if any(cls == p or cls.startswith(p) for p in OWN_SIZE_CLASSES):
        return True
    return any(k in cls for k in DIALOG_KEYWORDS)


def _omnipal_workspace_template(ws_id: Any, layout: str) -> str:
    """Exact file content OmniPal writes to Omarchy's workspace-layouts dir.

    Carries a Lua comment marker so OmniPal can distinguish its own managed
    files from native Omarchy files written by `omarchy-hyprland-workspace-layout-toggle`.
    """
    return f'{_OMNIPAL_LAYOUT_MARKER}o.workspace_mode({{ workspace = "{str(ws_id).strip()}", mode = "{layout}" }})\n'


def _is_omnipal_workspace_template(ws_id: Any, content: str) -> bool:
    """True only when content carries OmniPal's marker and matches our template."""
    if not isinstance(content, str) or not content.startswith(_OMNIPAL_LAYOUT_MARKER):
        return False
    ws_str = str(ws_id or "").strip()
    return any(content == _omnipal_workspace_template(ws_str, layout) for layout in _VALID_WORKSPACE_LAYOUTS)


def _sanitize_saved_workspace_layouts(raw: Any) -> Dict[str, str]:
    """Keeps only restorable layouts for regular workspaces."""
    out: Dict[str, str] = {}
    if isinstance(raw, dict):
        for ws_id, layout in raw.items():
            valid_layout = _validated_workspace_layout(layout)
            if _is_valid_workspace_id(ws_id) and valid_layout:
                out[str(ws_id).strip()] = valid_layout
    return out


class WindowOpsMixin(SnapMixin):
    """Window management, layout delegation, titlebars, desktop toggle, and window actions."""

    OWN_SIZE_CLASSES = OWN_SIZE_CLASSES

    @staticmethod
    def keeps_own_size(cls_name: str, floating: bool = False) -> bool:
        """Windows the floating policy must not resize (kept for backward compatibility)."""
        if floating:
            return True
        c = str(cls_name or "").lower()
        return any(c == k or c.startswith(k) for k in OWN_SIZE_CLASSES)

    def _get_applied_window_mode(self) -> str:
        f = paths.APPLIED_WINDOW_MODE_FILE
        if f.exists():
            try:
                val = f.read_text(encoding="utf-8").strip()
                if val in ("floating", "tiled", "scrolling"):
                    return val
            except (OSError, ValueError) as e:
                _debug(f"ignoring unreadable applied-window-mode file: {e}")
        return "tiled"

    def _set_applied_window_mode(self, mode: str) -> None:
        self._ensure_run_dir()
        target = paths.APPLIED_WINDOW_MODE_FILE
        tmp = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            tmp.write_text(mode, encoding="utf-8")
            tmp.replace(target)
        except OSError as e:
            _debug(f"failed to record applied window mode: {e}")
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def get_active_workspace_info(self) -> Dict[str, Any]:
        """Queries the active workspace from Hyprland safely."""
        return hypr_ipc.query_active_workspace(timeout=0.5)

    def get_workspace_layout(self, ws_id: Optional[str] = None) -> str:
        """Returns the current workspace layout via Omarchy 4.5 CLI, Hyprland workspaces, or default."""
        if shutil.which("omarchy-hyprland-workspace-layout-current"):
            try:
                cmd = ["omarchy-hyprland-workspace-layout-current"]
                if ws_id:
                    cmd.append(str(ws_id))
                res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=0.5)
                layout = _validated_workspace_layout(res.stdout.strip())
                if layout:
                    return layout
            except (OSError, subprocess.SubprocessError) as e:
                _debug(f"workspace layout query failed: {e}")
        if ws_id is not None:
            for ws in hypr_ipc.query_workspaces(timeout=0.5):
                if str(ws.get("id", "")) == str(ws_id):
                    layout = _validated_workspace_layout(ws.get("tiledLayout"))
                    if layout:
                        return layout
        else:
            aw = self.get_active_workspace_info()
            layout = _validated_workspace_layout(aw.get("tiledLayout"))
            if layout:
                return layout
        return self._default_workspace_layout()

    def _workspace_layouts_dir(self) -> Path:
        """Omarchy's per-workspace layout state directory."""
        xdg_state = os.environ.get("XDG_STATE_HOME")
        base = Path(xdg_state) if xdg_state else Path.home() / ".local" / "state"
        return base / "omarchy" / "workspace-layouts"

    def _atomic_write_text(self, path: Path, content: str) -> bool:
        """Writes text via a process+thread-unique tmp file, fsync, and os.replace."""
        tmp_file = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(tmp_file, "w", encoding="utf-8") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_file, path)
            return True
        except OSError as e:
            _debug(f"Failed to atomically write {path}: {e}")
            try:
                tmp_file.unlink(missing_ok=True)
            except OSError:
                pass
            return False

    def _write_workspace_layout_file(self, ws_id: str, mode: str) -> None:
        """Atomically records one workspace's layout in Omarchy's state file."""
        layout = _validated_workspace_layout(mode)
        if not _is_valid_workspace_id(ws_id) or not layout:
            return
        ws_str = str(ws_id).strip()
        mode_file = self._workspace_layouts_dir() / f"{ws_str}.lua"
        content = _omnipal_workspace_template(ws_str, layout)
        try:
            if mode_file.exists() and mode_file.read_text(encoding="utf-8") == content:
                return
        except OSError:
            pass
        self._atomic_write_text(mode_file, content)

    def _read_workspace_layout_file(self, ws_id: str) -> Optional[str]:
        mode_file = self._workspace_layouts_dir() / f"{str(ws_id).strip()}.lua"
        try:
            return mode_file.read_text(encoding="utf-8") if mode_file.exists() else None
        except OSError:
            return None

    # --- Durable workspace-layout ledger (~/.config/omnipal/workspace_layouts_ledger.json) ---

    def _workspace_ledger_path(self) -> Path:
        return paths.workspace_layouts_ledger_file_path()

    def _load_workspace_layout_ledger(self) -> None:
        """Merges the durable original-layout ledger into the in-memory bookkeeping."""
        path = self._workspace_ledger_path()
        if not isinstance(getattr(self, "_layout_file_backups", None), dict):
            self._layout_file_backups = {}
        if not path.exists():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            _debug(f"ignoring unreadable workspace layout ledger {path}: {e}")
            return
        workspaces = raw.get("workspaces") if isinstance(raw, dict) else None
        if not isinstance(workspaces, dict):
            return
        for ws_id, entry in workspaces.items():
            if not _is_valid_workspace_id(ws_id):
                continue
            if isinstance(entry, dict):
                layout = _validated_workspace_layout(entry.get("layout"))
                backup = entry.get("file_backup")
            else:  # tolerate a legacy flat "id": "layout" mapping
                layout = _validated_workspace_layout(entry)
                backup = None
            if not layout:
                continue
            ws_str = str(ws_id).strip()
            self._saved_workspace_layouts[ws_str] = layout
            if isinstance(backup, str) and not _is_omnipal_workspace_template(ws_str, backup):
                self._layout_file_backups[ws_str] = backup

    def _save_workspace_layout_ledger(self) -> None:
        """Persists the durable ledger; removes it once every layout is restored."""
        path = self._workspace_ledger_path()
        layouts = _sanitize_saved_workspace_layouts(self._saved_workspace_layouts)
        if not layouts:
            try:
                path.unlink(missing_ok=True)
            except OSError as e:
                _debug(f"failed to remove workspace layout ledger {path}: {e}")
            return
        backups = getattr(self, "_layout_file_backups", {})
        data = {
            "version": 1,
            "workspaces": {
                ws_id: {
                    "layout": layout,
                    "file_backup": backups.get(ws_id) if isinstance(backups, dict) else None,
                }
                for ws_id, layout in layouts.items()
            },
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            _debug(f"failed to create ledger dir {path.parent}: {e}")
            return
        if not atomic_write_json(path, data):
            _debug(f"failed to persist workspace layout ledger {path}")

    def _remember_workspace_layout_file_backup(self, ws_id: str) -> None:
        """Snapshots a user-customized layout file so it can be written back verbatim."""
        if not isinstance(getattr(self, "_layout_file_backups", None), dict):
            self._layout_file_backups = {}
        content = self._read_workspace_layout_file(ws_id)
        if content is None or _is_omnipal_workspace_template(ws_id, content):
            # A file OmniPal generated is not the user's original.
            self._layout_file_backups.pop(ws_id, None)
            return
        self._layout_file_backups[ws_id] = content

    def _restore_workspace_layout_file(self, ws_id: str, layout: str, default_layout: str) -> None:
        """Restores a workspace's exact original file, or mirrors the restored layout."""
        backups = getattr(self, "_layout_file_backups", {})
        backup = backups.pop(ws_id, None) if isinstance(backups, dict) else None
        if backup is not None:
            self._atomic_write_text(self._workspace_layouts_dir() / f"{str(ws_id).strip()}.lua", backup)
        else:
            self._sync_workspace_layout_file(ws_id, layout, default_layout)

    def _cleanup_orphan_workspace_layouts(self, recorded: Optional[set] = None) -> List[str]:
        """Deletes OmniPal-generated templates with no ledger record (reboot residue).

        Called by teardown only: a matching template without a record cannot be
        restored, so deleting it returns the workspace to Omarchy's default
        instead of silently reporting success.
        """
        recorded = {str(x) for x in (recorded or set())}
        cleaned: List[str] = []
        layouts_dir = self._workspace_layouts_dir()
        if not layouts_dir.is_dir():
            return cleaned
        try:
            candidates = sorted(layouts_dir.glob("*.lua"))
        except OSError:
            return cleaned
        for mode_file in candidates:
            ws_id = mode_file.stem
            if not _is_valid_workspace_id(ws_id) or ws_id in recorded:
                continue
            try:
                content = mode_file.read_text(encoding="utf-8")
            except OSError:
                continue
            if not _is_omnipal_workspace_template(ws_id, content):
                continue
            try:
                mode_file.unlink()
            except OSError as e:
                _debug(f"failed to remove orphan workspace template {mode_file}: {e}")
                continue
            cleaned.append(ws_id)
        if cleaned:
            print(
                f"🧹 已清理 {len(cleaned)} 个 OmniPal 遗留工作区布局模板: {', '.join(cleaned)}",
                flush=True,
            )
        return cleaned

    def _sync_workspace_layout_file(self, ws_id: str, layout: str, default_layout: str) -> None:
        """Mirrors a restored layout to its state file (default layout removes the file)."""
        if not _is_valid_workspace_id(ws_id):
            return
        ws_str = str(ws_id).strip()
        if layout == default_layout:
            try:
                mode_file = self._workspace_layouts_dir() / f"{ws_str}.lua"
                if mode_file.exists():
                    mode_file.unlink()
            except OSError as e:
                _debug(f"Failed to remove workspace layout file for {ws_str}: {e}")
        else:
            self._write_workspace_layout_file(ws_str, layout)

    def _current_workspace_layout(self, ws_id: str) -> str:
        """Reads the workspace's current layout before OmniPal modifies it."""
        mode_file = self._workspace_layouts_dir() / f"{ws_id}.lua"
        if mode_file.exists():
            try:
                content = mode_file.read_text(encoding="utf-8")
                # A marked OmniPal template is our own residue (e.g. after a reboot
                # or missing ledger), never the user's original layout. Return the
                # default layout directly instead of falling through to
                # `omarchy-hyprland-workspace-layout-current`, which would echo our
                # own file back.
                if _is_omnipal_workspace_template(ws_id, content):
                    return self._default_workspace_layout()
                m = re.search(r'mode\s*=\s*"([a-z]+)"', content)
                if m:
                    layout = _validated_workspace_layout(m.group(1))
                    if layout:
                        return layout
            except OSError:
                pass
        if shutil.which("omarchy-hyprland-workspace-layout-current"):
            try:
                res = subprocess.run(
                    ["omarchy-hyprland-workspace-layout-current", str(ws_id)],
                    capture_output=True,
                    text=True,
                    timeout=0.5,
                    check=False,
                )
                if res.returncode == 0:
                    layout = _validated_workspace_layout(res.stdout.strip())
                    if layout:
                        return layout
            except (OSError, subprocess.SubprocessError):
                pass
        return _validated_workspace_layout(self.get_workspace_layout(ws_id))

    def _default_workspace_layout(self) -> str:
        """Omarchy's default workspace layout: CLI -> hyprctl getoption general.layout -> 'dwindle'."""
        if shutil.which("omarchy-hyprland-workspace-layout-default"):
            try:
                res = subprocess.run(
                    ["omarchy-hyprland-workspace-layout-default"],
                    capture_output=True,
                    text=True,
                    timeout=0.5,
                    check=False,
                )
                if res.returncode == 0:
                    layout = _validated_workspace_layout(res.stdout.strip())
                    if layout:
                        return layout
            except (OSError, subprocess.SubprocessError):
                pass
        opt = hypr_ipc.query_option("general.layout", timeout=0.5)
        if opt:
            layout = _validated_workspace_layout(opt.get("str"))
            if layout and layout != "floating":
                return layout
        return "dwindle"

    def _save_workspace_layouts_state(self) -> None:
        """Persists saved workspace layouts into paths.STATE_FILE atomically."""
        with engine_lock():
            data: Dict[str, Any] = {}
            sf = paths.STATE_FILE
            if sf.exists():
                try:
                    with open(sf, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, dict):
                        data = loaded
                except (OSError, ValueError) as e:
                    _debug(f"Failed to read state before persisting saved_workspace_layouts: {e}")
                    return
            data["saved_workspace_layouts"] = _sanitize_saved_workspace_layouts(
                self._saved_workspace_layouts
            )
            if atomic_write_json(sf, data):
                self._record_state_stat()
            else:
                _debug("Failed to persist saved_workspace_layouts")
            # Durable copy survives a reboot that wipes the tmpfs state file.
            self._save_workspace_layout_ledger()

    def _ensure_hyprbars_if_floating(self) -> None:
        """Ensures hyprbars is loaded when floating is applied (max 1 reload attempt per session)."""
        if getattr(self, "_hyprbars_reload_attempted", False):
            return
        if not shutil.which("hyprctl"):
            return
        if self.get_persisted_titlebars() is False:
            return
        plugins = hypr_ipc.query_plugins(timeout=0.5)
        if plugins is None:
            return
        has_hyprbars = any(
            p.get("name") == "hyprbars" for p in plugins if isinstance(p, dict)
        )
        if not has_hyprbars:
            self._hyprbars_reload_attempted = True
            self._reload_config_only()

    def _build_workspace_mode_lua(self, ws_id: str, target_mode: str) -> str:
        """Builds Lua to apply `floating` or `scrolling` via o.workspace_mode with safe fallbacks."""
        q_ws = lua_str(ws_id)
        q_mode = lua_str(target_mode)
        if target_mode == "scrolling":
            fallback = (
                "elseif type(hl) == \"table\" and type(hl.workspace_rule) == \"function\" then "
                f"  hl.workspace_rule({{ workspace = {q_ws}, layout = \"scrolling\" }}); "
                "  applied = true "
            )
        else:
            fallback = (
                "elseif type(hl) == \"table\" and type(hl.get_windows) == \"function\" "
                "and type(hl.dispatch) == \"function\" and type(hl.dsp) == \"table\" "
                "and type(hl.dsp.window) == \"table\" then "
                f"  local wid = tonumber({q_ws}); "
                "  for _, win in ipairs(hl.get_windows()) do "
                "    local wsid = win.workspace and tonumber(win.workspace.id); "
                "    if wsid == wid and not win.floating and (win.fullscreen or 0) == 0 then "
                "      hl.dispatch(hl.dsp.window.float({ action = \"on\", window = \"address:\" .. tostring(win.address) })) "
                "    end "
                "  end; "
                "  applied = true "
            )
        return (
            "local R = debug.getregistry(); "
            "local used_omarchy_mode = false; "
            "local applied = false; "
            "if type(o) == \"table\" and type(o.workspace_mode) == \"function\" then "
            f"  o.workspace_mode({{ workspace = {q_ws}, mode = {q_mode} }}); "
            "  used_omarchy_mode = true; "
            "  applied = true "
            f"{fallback}"
            "end; "
            "R.omnipal_used_omarchy_mode = used_omarchy_mode; "
            "if not applied then error(\"omnipal: workspace_mode unavailable\") end"
        )

    def _apply_window_policy(self, force: bool = False) -> bool:
        """Delegates floating/scrolling/tiled workspace policy to Omarchy 4.5 o.workspace_mode."""
        with engine_lock():
            self._sync_state_from_disk()
            hypr_ipc._ensure_hyprland_instance()
            sock = self._find_socket2_path()
            if not sock or not sock.exists():
                return True

            target_mode = self.get_effective_window_mode()
            cur_applied = self._get_applied_window_mode()

            ws_info = self.get_active_workspace_info()
            ws_id = str(ws_info.get("id", "")).strip() if ws_info else ""
            valid_ws = _is_valid_workspace_id(ws_id)

            if target_mode in ("floating", "scrolling"):
                if not force and cur_applied == target_mode:
                    return True
                if cur_applied in ("floating", "scrolling") and cur_applied != target_mode:
                    reloaded = self._restore_saved_workspace_layouts()
                    if reloaded is None:
                        return False

                newly_saved = False
                if valid_ws and ws_id not in self._saved_workspace_layouts:
                    cur_layout = self._current_workspace_layout(ws_id)
                    if cur_layout:
                        self._remember_workspace_layout_file_backup(ws_id)
                        self._saved_workspace_layouts[ws_id] = cur_layout
                        self._save_workspace_layouts_state()
                        newly_saved = True

                if not valid_ws:
                    return True

                ok = self._eval_lua(self._build_workspace_mode_lua(ws_id, target_mode))
                if not ok:
                    if newly_saved:
                        self._saved_workspace_layouts.pop(ws_id, None)
                        self._layout_file_backups.pop(ws_id, None)
                        self._save_workspace_layouts_state()
                    return False

                self._set_applied_window_mode(target_mode)
                default_mode = self._default_workspace_layout()
                self._sync_workspace_layout_file(ws_id, target_mode, default_mode)
                if target_mode == "floating":
                    self._ensure_hyprbars_if_floating()
                    persisted_tb = self.get_persisted_titlebars()
                    if persisted_tb is not None:
                        self.set_titlebars(persisted_tb, sync_persistence=False)
                    fsize = self.get_floating_size()
                    if fsize != "native":
                        self._eval_lua(self._build_floating_size_lua(fsize, ws_id=ws_id, resize_existing=True))
                else:
                    self._eval_lua("debug.getregistry().omnipal_float_size = nil")
                self._notify_omarchy_layout()
                return True

            # target_mode == "tiled"
            if not force and cur_applied == "tiled" and not self._saved_workspace_layouts:
                return True
            reloaded = False
            if cur_applied in ("floating", "scrolling") or self._saved_workspace_layouts:
                res = self._restore_saved_workspace_layouts()
                if res is None:
                    return False
                reloaded = bool(res)
            self._set_applied_window_mode("tiled")
            self._notify_omarchy_layout()
            if reloaded:
                active_m = self.get_state().get("mode", "omarchy")
                if active_m != "omarchy":
                    self._reinject_active_bindings(active_m)
                persisted_tb = self.get_persisted_titlebars()
                if persisted_tb is not None:
                    self.set_titlebars(persisted_tb, sync_persistence=False)
            return True

    def apply_window_policy_to_workspace(self, ws_id: str) -> bool:
        """Applies the active floating/scrolling policy to a newly activated workspace.

        Called by the daemon on ``workspace>>`` events so a global policy covers
        workspaces the user switches to after it was set, not just the one that
        was active when it was set.
        """
        with engine_lock():
            self._sync_state_from_disk()
            ws_str = str(ws_id or "").strip()
            if not _is_valid_workspace_id(ws_str):
                return True
            target_mode = self.get_effective_window_mode()
            if target_mode not in ("floating", "scrolling"):
                return True
            hypr_ipc._ensure_hyprland_instance()
            sock = self._find_socket2_path()
            if not sock or not sock.exists():
                return True

            expected = _omnipal_workspace_template(ws_str, target_mode)
            current_file = self._read_workspace_layout_file(ws_str)
            if (
                ws_str in self._saved_workspace_layouts
                and current_file == expected
                and self._get_applied_window_mode() == target_mode
            ):
                return True

            newly_saved = False
            if ws_str not in self._saved_workspace_layouts:
                cur_layout = self._current_workspace_layout(ws_str)
                if cur_layout:
                    self._remember_workspace_layout_file_backup(ws_str)
                    self._saved_workspace_layouts[ws_str] = cur_layout
                    self._save_workspace_layouts_state()
                    newly_saved = True

            ok = self._eval_lua(self._build_workspace_mode_lua(ws_str, target_mode))
            if not ok:
                if newly_saved:
                    self._saved_workspace_layouts.pop(ws_str, None)
                    self._layout_file_backups.pop(ws_str, None)
                    self._save_workspace_layouts_state()
                return False

            self._set_applied_window_mode(target_mode)
            self._sync_workspace_layout_file(ws_str, target_mode, self._default_workspace_layout())
            if target_mode == "floating":
                self._ensure_hyprbars_if_floating()
                persisted_tb = self.get_persisted_titlebars()
                if persisted_tb is not None:
                    self.set_titlebars(persisted_tb, sync_persistence=False)
                fsize = self.get_floating_size()
                if fsize != "native":
                    self._eval_lua(self._build_floating_size_lua(fsize, ws_id=ws_str, resize_existing=True))
            return True

    def _restore_saved_workspace_layouts(self, force_tiled: bool = False) -> Optional[bool]:
        """Restores every workspace recorded in _saved_workspace_layouts to its prior layout.

        Returns False if done in place, True if it fell back to config-only reload,
        or None if both failed.
        """
        with engine_lock():
            self._sync_state_from_disk()
            default_mode = self._default_workspace_layout()
            restores = _sanitize_saved_workspace_layouts(self._saved_workspace_layouts)
            previous_backups = dict(getattr(self, "_layout_file_backups", {}) or {})

            # Fallback when floating/scrolling was applied without recorded per-workspace entries
            cur_applied = self._get_applied_window_mode()
            if not restores and cur_applied in ("floating", "scrolling"):
                ws_info = self.get_active_workspace_info()
                ws_id = str(ws_info.get("id", "")).strip() if ws_info else ""
                if _is_valid_workspace_id(ws_id):
                    restores[ws_id] = default_mode
                else:
                    return True if self._reload_config_only() else None

            if not restores:
                return False

            ordered = sorted(restores.items(), key=lambda kv: int(kv[0]))
            omarchy_calls = " ".join(
                f'o.workspace_mode({{ workspace = {lua_str(ws_id)}, mode = {lua_str(layout)} }});'
                for ws_id, layout in ordered
            )
            rule_calls = " ".join(
                f'hl.workspace_rule({{ workspace = {lua_str(ws_id)}, layout = {lua_str(layout)} }});'
                for ws_id, layout in ordered
            ) if all(layout != "floating" for _, layout in ordered) else ""
            fallback = (
                "elseif type(hl) == \"table\" and type(hl.workspace_rule) == \"function\" then "
                f"  {rule_calls} restored = true "
            ) if rule_calls else ""
            lua = (
                "debug.getregistry().omnipal_float_size = nil; "
                "local restored = false; "
                "if type(o) == \"table\" and type(o.workspace_mode) == \"function\" then "
                f"  {omarchy_calls} restored = true "
                f"{fallback}"
                "end; "
                "if not restored then error(\"omnipal: cannot restore workspace layouts\") end"
            )
            if self._eval_lua_strict(lua):
                for ws_id, layout in ordered:
                    self._restore_workspace_layout_file(ws_id, layout, default_mode)
                self._saved_workspace_layouts.clear()
                self._layout_file_backups.clear()
                self._save_workspace_layouts_state()
                self._notify_omarchy_layout()
                return False

            print("Restoring workspace layouts in place failed; falling back to config reload", file=sys.stderr)
            layouts_dir = self._workspace_layouts_dir()
            previous_files: Dict[str, Optional[str]] = {}
            for ws_id, _ in ordered:
                mode_file = layouts_dir / f"{ws_id}.lua"
                try:
                    previous_files[ws_id] = mode_file.read_text(encoding="utf-8") if mode_file.exists() else None
                except OSError:
                    previous_files[ws_id] = None

            for ws_id, layout in ordered:
                self._restore_workspace_layout_file(ws_id, layout, default_mode)
            if self._reload_config_only():
                self._saved_workspace_layouts.clear()
                self._layout_file_backups.clear()
                self._save_workspace_layouts_state()
                self._notify_omarchy_layout()
                return True

            for ws_id, previous in previous_files.items():
                mode_file = layouts_dir / f"{ws_id}.lua"
                try:
                    if previous is None:
                        mode_file.unlink(missing_ok=True)
                    else:
                        self._atomic_write_text(mode_file, previous)
                except OSError as e:
                    _debug(f"Failed to roll back workspace layout file for {ws_id}: {e}")
            self._layout_file_backups = previous_backups
            return None

    def _notify_omarchy_layout(self) -> None:
        """Notifies Omarchy shell to refresh dock and workspaces widgets if available."""
        if compositor_mutation_disabled() or not shutil.which("omarchy-shell"):
            return
        try:
            subprocess.run(["omarchy-shell", "-q", "omarchy.workspaces", "refresh"], capture_output=True, timeout=0.3, check=False)
            subprocess.run(["omarchy-shell", "-q", "omarchy.dock", "refresh"], capture_output=True, timeout=0.3, check=False)
        except (OSError, subprocess.SubprocessError) as e:
            _debug(f"omarchy-shell layout refresh failed: {e}")

    def get_effective_window_mode(self, mode: Optional[str] = None, policy: Optional[str] = None) -> str:
        pol = normalize_window_policy(policy) or self.get_window_policy()
        if pol == "follow-profile":
            cur_m = self.get_state().get("mode") if mode is None else mode
            return self.profile_window_mode(cur_m)
        if pol in ("floating", "scrolling"):
            return pol
        return "tiled"

    def get_window_policy(self) -> str:
        sf = paths.STATE_FILE
        if sf.exists():
            try:
                with open(sf, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    pol = normalize_window_policy(data.get("window_policy"))
                    if pol:
                        self.window_policy = pol
                        return pol
            except (OSError, ValueError) as e:
                _debug(e)
        return normalize_window_policy(getattr(self, "window_policy", None)) or "follow-profile"

    def profile_window_mode(self, mode_id: Any) -> str:
        """The mode's own window_mode (tiled/floating/scrolling), ignoring the global policy."""
        m = str(mode_id).lower().strip()
        prof = getattr(self, "profiles", {}).get(m) or {}
        wm = prof.get("window_mode")
        if wm in ("floating", "tiled", "scrolling"):
            return wm
        return "floating" if m == "mac" else "tiled"

    def window_modes_by_profile(self) -> Dict[str, str]:
        """Each mode's own window_mode (tiled/floating/scrolling), before any global override."""
        return {pid: self.profile_window_mode(pid) for pid in self.profiles}

    def set_window_policy(
        self,
        policy: str,
        source: str = "unspecified",
        sync_persistence: bool = True,
    ) -> bool:
        """Sets the global window policy atomically under engine_lock."""
        with engine_lock():
            self._sync_state_from_disk()
            norm = normalize_window_policy(policy)
            if not norm:
                return False
            previous_policy = self.get_window_policy()
            log_policy_write("state", previous_policy, norm, source)
            self.window_policy = norm
            cur_state = self.get_state()
            cur_mode = cur_state.get("mode", "omarchy")
            count = cur_state.get("active_bindings_count", 0)
            self._write_state(cur_mode, count, policy=norm)
            try:
                applied = self._apply_window_policy(force=True)
            except Exception as e:
                print(f"Warning: Failed to apply window policy '{norm}': {e}", file=sys.stderr)
                applied = False
            if not applied:
                self.window_policy = previous_policy
                self._write_state(cur_mode, count, policy=previous_policy)
                print(
                    f"Warning: Compositor rejected window policy '{norm}'; previous policy restored",
                    file=sys.stderr,
                )
                return False
            if sync_persistence and self.get_persistence_status()["enabled"]:
                cur_persisted_profile = self.get_persisted_profile()
                self.set_persistence(True, profile=cur_persisted_profile, window_policy=norm, source=source)
            return True

    def get_floating_size(self) -> str:
        """Returns the current floating window size preset (native/golden/silver/area-golden)."""
        sf = paths.STATE_FILE
        if sf.exists():
            try:
                data = json.loads(sf.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    fs = normalize_floating_size(data.get("floating_size"))
                    if fs:
                        self.floating_size = fs
                        return fs
            except (OSError, ValueError) as e:
                _debug(e)
        return normalize_floating_size(getattr(self, "floating_size", None)) or "native"

    def _build_floating_size_lua(
        self, preset: str, ws_id: Optional[str] = None, resize_existing: bool = False
    ) -> str:
        """Builds pure in-memory Hyprland Lua for floating window size presets."""
        spec = FLOATING_SIZE_PRESETS.get(preset, FLOATING_SIZE_PRESETS["native"])
        own_list = ", ".join(lua_str(c) for c in OWN_SIZE_CLASSES)
        dlg_list = ", ".join(lua_str(k) for k in DIALOG_KEYWORDS)
        ws_lit = lua_str(str(ws_id).strip()) if _is_valid_workspace_id(ws_id) else "nil"
        do_resize = "true" if resize_existing else "false"
        step_px = FLOATING_CASCADE_STEP_PX
        cycle = FLOATING_CASCADE_CYCLE
        center_shift = (cycle // 2) * step_px
        if preset == "native":
            spec_lua = "R.omnipal_float_size = nil"
        else:
            spec_lua = (
                f"R.omnipal_float_size = {{ w = {spec['w']}, h = {spec['h']}, "
                f"cap_w = {spec['cap_w']}, cap_h = {spec['cap_h']}, "
                f"min_w = {spec['min_w']}, min_h = {spec['min_h']} }}"
            )
        return (
            "local R = debug.getregistry(); "
            f"{spec_lua}; "
            f"local own_cls = {{ {own_list} }}; "
            f"local dlg_kw = {{ {dlg_list} }}; "
            "local function skip_win(w) "
            "  local cls = string.lower(tostring(w.class or '')); "
            "  for _, p in ipairs(own_cls) do if cls == p or cls:sub(1, #p) == p then return true end end; "
            "  for _, k in ipairs(dlg_kw) do if cls:find(k, 1, true) then return true end end; "
            "  return false "
            "end; "
            "local function place_preset(win, cfg, step) "
            "  if not win or not win.floating or (win.fullscreen or 0) ~= 0 or win.pinned or skip_win(win) then return false end; "
            "  local m = win.monitor or (type(hl.get_active_monitor) == 'function' and hl.get_active_monitor()); "
            "  if not m or not m.width or not m.height then return false end; "
            "  local sc = (m.scale and m.scale > 0) and m.scale or 1; "
            "  local mw = math.floor(m.width / sc); local mh = math.floor(m.height / sc); "
            "  if (m.transform or 0) % 2 == 1 then mw, mh = mh, mw end; "
            "  local r = m.reserved or {}; "
            "  mw = mw - (r.left or 0) - (r.right or 0); mh = mh - (r.top or 0) - (r.bottom or 0); "
            "  local gw = math.floor(mw * cfg.w); local gh = math.floor(mh * cfg.h); "
            "  if cfg.cap_w > 0 and gw > cfg.cap_w then gw = cfg.cap_w end; "
            "  if cfg.cap_h > 0 and gh > cfg.cap_h then gh = cfg.cap_h end; "
            "  if cfg.min_w > 0 and gw < cfg.min_w and mw >= cfg.min_w then gw = cfg.min_w end; "
            "  if cfg.min_h > 0 and gh < cfg.min_h and mh >= cfg.min_h then gh = cfg.min_h end; "
            "  if gw > mw - 40 then gw = math.max(320, mw - 40) end; "
            "  if gh > mh - 40 then gh = math.max(240, mh - 40) end; "
            "  local wa = 'address:' .. tostring(win.address); "
            "  hl.dispatch(hl.dsp.window.resize({ x = gw, y = gh, relative = false, window = wa })); "
            "  hl.dispatch(hl.dsp.window.center({ window = wa })); "
            f"  local off = (step % {cycle}) * {step_px} - {center_shift}; "
            "  local max_x = math.max(0, math.floor((mw - gw) / 2) - 8); "
            "  local max_y = math.max(0, math.floor((mh - gh) / 2) - 8); "
            "  local ox = math.max(-max_x, math.min(max_x, off)); "
            "  local oy = math.max(-max_y, math.min(max_y, off)); "
            "  hl.dispatch(hl.dsp.window.move({ x = ox, y = oy, relative = true, window = wa })); "
            "  return true "
            "end; "
            "R.omnipal_float_place = place_preset; "
            "if not R.omnipal_float_size_hooked and type(hl) == 'table' and type(hl.on) == 'function' then "
            "  R.omnipal_float_size_hooked = true; R.omnipal_float_cascade = 0; "
            "  hl.on('window.open', function(win) "
            "    local cfg = R.omnipal_float_size; if not cfg then return end; "
            "    local tid = win and win.workspace and tonumber(win.workspace.id); "
            "    if not tid or tid < 1 then return end; "
            "    if type(hl.timer) == 'function' then "
            "      hl.timer(function() "
            "        local cur_cfg = R.omnipal_float_size; if not cur_cfg then return end; "
            "        local fresh = nil; "
            "        for _, w in ipairs(hl.get_workspace_windows(tostring(tid))) do "
            "          if w.address == win.address then fresh = w; break end "
            "        end; "
            "        if fresh then "
            "          local has_tag = false; "
            "          for _, tg in ipairs(fresh.tags or {}) do "
            "            if tg == 'omarchy-mode-floated' or tg == 'omarchy-mode-opened' or tg == 'omarchy-mode-opened*' then has_tag = true; break end "
            "          end; "
            "          local fn = R.omnipal_float_place; "
            "          if has_tag and type(fn) == 'function' and fn(fresh, cur_cfg, R.omnipal_float_cascade or 0) then "
            f"            R.omnipal_float_cascade = ((R.omnipal_float_cascade or 0) + 1) % {cycle} "
            "          end "
            "        end "
            "      end, { type = 'oneshot', timeout = 1 }) "
            "    end "
            "  end) "
            "end; "
            f"if {do_resize} and {ws_lit} ~= nil and type(hl) == 'table' and type(hl.get_workspace_windows) == 'function' then "
            f"  local cfg = R.omnipal_float_size or {{ w = {spec['w']}, h = {spec['h']}, cap_w = {spec['cap_w']}, cap_h = {spec['cap_h']}, min_w = {spec['min_w']}, min_h = {spec['min_h']} }}; "
            "  local step = 0; "
            f"  for _, w in ipairs(hl.get_workspace_windows({ws_lit})) do "
            f"    if place_preset(w, cfg, step) then step = (step + 1) % {cycle} end "
            "  end "
            "end"
        )

    def set_floating_size(
        self,
        preset: str,
        source: str = "unspecified",
        sync_persistence: bool = True,
    ) -> bool:
        """Sets the floating window size preset atomically under engine_lock."""
        with engine_lock():
            self._sync_state_from_disk()
            norm = normalize_floating_size(preset)
            if not norm:
                return False
            previous = self.get_floating_size()
            self.floating_size = norm
            cur_state = self.get_state()
            cur_mode = cur_state.get("mode", "omarchy")
            count = cur_state.get("active_bindings_count", 0)
            self._write_state(cur_mode, count, floating_size=norm)

            applied = True
            if self.get_effective_window_mode() == "floating":
                hypr_ipc._ensure_hyprland_instance()
                sock = self._find_socket2_path()
                if sock and sock.exists():
                    ws_info = self.get_active_workspace_info()
                    ws_id = str(ws_info.get("id", "")).strip() if ws_info else ""
                    applied = self._eval_lua(
                        self._build_floating_size_lua(norm, ws_id=ws_id, resize_existing=True)
                    )
            if not applied:
                self.floating_size = previous
                self._write_state(cur_mode, count, floating_size=previous)
                print(
                    f"Warning: Compositor rejected floating size '{norm}'; previous size restored",
                    file=sys.stderr,
                )
                return False
            if sync_persistence and self.get_persistence_status()["enabled"]:
                self.set_persistence(
                    True,
                    profile=self.get_persisted_profile(),
                    window_policy=self.get_persisted_window_policy(),
                    floating_size=norm,
                    source=source,
                )
            return True

    def _build_cascade_workspace_lua(self, preset: str, ws_id: str) -> str:
        """Builds Lua to unmaximize, float, and cascade all eligible windows on ws_id."""
        spec = FLOATING_SIZE_PRESETS.get(preset, FLOATING_SIZE_PRESETS["native"])
        own_list = ", ".join(lua_str(c) for c in OWN_SIZE_CLASSES)
        dlg_list = ", ".join(lua_str(k) for k in DIALOG_KEYWORDS)
        ws_lit = lua_str(str(ws_id).strip())
        step_px = FLOATING_CASCADE_STEP_PX
        cycle = FLOATING_CASCADE_CYCLE
        center_shift = (cycle // 2) * step_px
        return (
            "if type(hl) ~= 'table' or type(hl.get_workspace_windows) ~= 'function' then return end; "
            f"local cfg = {{ w = {spec['w']}, h = {spec['h']}, cap_w = {spec['cap_w']}, cap_h = {spec['cap_h']}, min_w = {spec['min_w']}, min_h = {spec['min_h']} }}; "
            f"local own_cls = {{ {own_list} }}; "
            f"local dlg_kw = {{ {dlg_list} }}; "
            "local function skip_win(w) "
            "  local cls = string.lower(tostring(w.class or '')); "
            "  for _, p in ipairs(own_cls) do if cls == p or cls:sub(1, #p) == p then return true end end; "
            "  for _, k in ipairs(dlg_kw) do if cls:find(k, 1, true) then return true end end; "
            "  return false "
            "end; "
            "local active = (type(hl.get_active_window) == 'function') and hl.get_active_window() or nil; "
            "local active_addr = active and active.address or nil; "
            "local ordered = {}; local active_win = nil; "
            f"for _, w in ipairs(hl.get_workspace_windows({ws_lit})) do "
            "  local is_full = (w and (w.fullscreen == 2 or w.fullscreen == true)); "
            "  if w and not w.pinned and not is_full and not skip_win(w) then "
            "    if active_addr and w.address == active_addr then active_win = w "
            "    else table.insert(ordered, w) end "
            "  end "
            "end; "
            "if active_win then table.insert(ordered, active_win) end; "
            "local step = 0; "
            "for _, win in ipairs(ordered) do "
            "  local wa = 'address:' .. tostring(win.address); "
            "  if win.fullscreen == 1 then hl.dispatch(hl.dsp.window.fullscreen({ mode = 'maximized', action = 'unset', window = wa })) end; "
            "  if not win.floating then hl.dispatch(hl.dsp.window.float({ action = 'on', window = wa })) end; "
            "  local m = win.monitor or (type(hl.get_active_monitor) == 'function' and hl.get_active_monitor()); "
            "  if m and m.width and m.height then "
            "    local sc = (m.scale and m.scale > 0) and m.scale or 1; "
            "    local mw = math.floor(m.width / sc); local mh = math.floor(m.height / sc); "
            "    if (m.transform or 0) % 2 == 1 then mw, mh = mh, mw end; "
            "    local r = m.reserved or {}; "
            "    mw = mw - (r.left or 0) - (r.right or 0); mh = mh - (r.top or 0) - (r.bottom or 0); "
            "    local gw = math.floor(mw * cfg.w); local gh = math.floor(mh * cfg.h); "
            "    if cfg.cap_w > 0 and gw > cfg.cap_w then gw = cfg.cap_w end; "
            "    if cfg.cap_h > 0 and gh > cfg.cap_h then gh = cfg.cap_h end; "
            "    if cfg.min_w > 0 and gw < cfg.min_w and mw >= cfg.min_w then gw = cfg.min_w end; "
            "    if cfg.min_h > 0 and gh < cfg.min_h and mh >= cfg.min_h then gh = cfg.min_h end; "
            "    if gw > mw - 40 then gw = math.max(320, mw - 40) end; "
            "    if gh > mh - 40 then gh = math.max(240, mh - 40) end; "
            "    hl.dispatch(hl.dsp.window.resize({ x = gw, y = gh, relative = false, window = wa })); "
            "    hl.dispatch(hl.dsp.window.center({ window = wa })); "
            f"    local off = (step % {cycle}) * {step_px} - {center_shift}; "
            "    local max_x = math.max(0, math.floor((mw - gw) / 2) - 8); "
            "    local max_y = math.max(0, math.floor((mh - gh) / 2) - 8); "
            "    local ox = math.max(-max_x, math.min(max_x, off)); "
            "    local oy = math.max(-max_y, math.min(max_y, off)); "
            "    hl.dispatch(hl.dsp.window.move({ x = ox, y = oy, relative = true, window = wa })); "
            "    hl.dispatch(hl.dsp.window.alter_zorder({ mode = 'top', window = wa })); "
            f"    step = (step + 1) % {cycle} "
            "  end "
            "end; "
            "debug.getregistry().omnipal_float_cascade = step"
        )

    def cascade_workspace(self, no_hud: bool = False) -> bool:
        """Switches active workspace to floating mode (if needed) and cascades all eligible windows."""
        ws_info = self.get_active_workspace_info()
        ws_id = str(ws_info.get("id", "")).strip() if isinstance(ws_info, dict) else ""
        if not _is_valid_workspace_id(ws_id):
            print("Error: No active regular workspace for cascade layout", file=sys.stderr)
            return False

        target_ws_int = int(ws_id)
        pre_snapshots: List[Tuple[str, Dict[str, Any]]] = []
        now = time.time()
        for w in self.get_windows():
            if not isinstance(w, dict):
                continue
            ws_obj = w.get("workspace")
            if not isinstance(ws_obj, dict) or ws_obj.get("id") != target_ws_int:
                continue
            if w.get("mapped", True) is False or w.get("hidden", False) or w.get("pinned", False):
                continue
            fs_raw = w.get("fullscreen", 0)
            if fs_raw is True:
                fs_norm = 2
            elif fs_raw is False or fs_raw is None:
                fs_norm = 0
            elif isinstance(fs_raw, int) and fs_raw in (0, 1, 2):
                fs_norm = fs_raw
            else:
                fs_norm = 1 if fs_raw else 0
            if fs_norm == 2:
                continue
            if _is_cascade_skip_class(w.get("class")):
                continue
            addr = hypr_ipc.normalize_window_address(w.get("address", ""), allow_prefix=False)
            at = w.get("at")
            size = w.get("size")
            if (
                not addr
                or not isinstance(at, (list, tuple)) or len(at) < 2
                or not isinstance(size, (list, tuple)) or len(size) < 2
            ):
                continue
            try:
                x, y = int(at[0]), int(at[1])
                w_px, h_px = int(size[0]), int(size[1])
            except (TypeError, ValueError):
                continue
            if w_px <= 0 or h_px <= 0:
                continue
            pre_snapshots.append((
                addr,
                {
                    "x": x,
                    "y": y,
                    "w": w_px,
                    "h": h_px,
                    "floating": bool(w.get("floating", False)),
                    "fullscreen": fs_norm,
                    "ts": now,
                },
            ))

        if self.get_effective_window_mode() != "floating":
            if not self.set_window_policy("floating", source="snap:cascade"):
                return False

        fsize = self.get_floating_size()
        if not self._eval_lua(self._build_cascade_workspace_lua(fsize, ws_id)):
            return False

        for addr, snapshot in pre_snapshots:
            self._push_snap_history(addr, snapshot)

        self._ensure_run_dir()
        atomic_write_json(paths.SNAP_FILE, {
            "zone": "cascade",
            "interactive": False,
            "workspace": target_ws_int,
            "count": len(pre_snapshots),
            "floating_size": fsize,
            "timestamp": time.time(),
        })
        return True

    def _build_compact_cascade_lua(
        self,
        preset: str,
        ws_id: Optional[str] = None,
        exclude_addr: Optional[str] = None,
    ) -> str:
        """Builds Lua to compact remaining cascaded windows upward without resizing or stealing focus."""
        spec = FLOATING_SIZE_PRESETS.get(preset, FLOATING_SIZE_PRESETS["native"])
        own_list = ", ".join(lua_str(c) for c in OWN_SIZE_CLASSES)
        dlg_list = ", ".join(lua_str(k) for k in DIALOG_KEYWORDS)
        ws_lit = lua_str(str(ws_id).strip()) if _is_valid_workspace_id(ws_id) else "nil"
        excl_norm = hypr_ipc.normalize_window_address(exclude_addr or "", allow_prefix=False) or ""
        excl_lit = lua_str(excl_norm)
        step_px = FLOATING_CASCADE_STEP_PX
        cycle = FLOATING_CASCADE_CYCLE
        center_shift = (cycle // 2) * step_px
        return (
            "if type(hl) ~= 'table' or type(hl.get_workspace_windows) ~= 'function' then return end; "
            f"local ws_id = {ws_lit}; "
            f"local excl = {excl_lit}; "
            "if not ws_id and excl ~= '' and type(hl.get_window) == 'function' then "
            "  local ew = hl.get_window('address:' .. excl); "
            "  if ew and ew.workspace and ew.workspace.id then ws_id = tostring(ew.workspace.id) end "
            "end; "
            "if not ws_id and type(hl.get_active_workspace) == 'function' then "
            "  local aw = hl.get_active_workspace(); "
            "  if aw and aw.id then ws_id = tostring(aw.id) end "
            "end; "
            "if not ws_id or tonumber(ws_id) == nil or tonumber(ws_id) < 1 then return end; "
            f"local cfg = {{ w = {spec['w']}, h = {spec['h']}, cap_w = {spec['cap_w']}, cap_h = {spec['cap_h']}, min_w = {spec['min_w']}, min_h = {spec['min_h']} }}; "
            f"local own_cls = {{ {own_list} }}; "
            f"local dlg_kw = {{ {dlg_list} }}; "
            "local function skip_win(w) "
            "  local cls = string.lower(tostring(w.class or '')); "
            "  for _, p in ipairs(own_cls) do if cls == p or cls:sub(1, #p) == p then return true end end; "
            "  for _, k in ipairs(dlg_kw) do if cls:find(k, 1, true) then return true end end; "
            "  return false "
            "end; "
            "local function compute_grid(m) "
            "  local sc = (m.scale and m.scale > 0) and m.scale or 1; "
            "  local full_w = math.floor(m.width / sc); local full_h = math.floor(m.height / sc); "
            "  if (m.transform or 0) % 2 == 1 then full_w, full_h = full_h, full_w end; "
            "  local r = m.reserved or {}; "
            "  local rx = (m.x or 0) + (r.left or 0); local ry = (m.y or 0) + (r.top or 0); "
            "  local mw = full_w - (r.left or 0) - (r.right or 0); local mh = full_h - (r.top or 0) - (r.bottom or 0); "
            "  local gw = math.floor(mw * cfg.w); local gh = math.floor(mh * cfg.h); "
            "  if cfg.cap_w > 0 and gw > cfg.cap_w then gw = cfg.cap_w end; "
            "  if cfg.cap_h > 0 and gh > cfg.cap_h then gh = cfg.cap_h end; "
            "  if cfg.min_w > 0 and gw < cfg.min_w and mw >= cfg.min_w then gw = cfg.min_w end; "
            "  if cfg.min_h > 0 and gh < cfg.min_h and mh >= cfg.min_h then gh = cfg.min_h end; "
            "  if gw > mw - 40 then gw = math.max(320, mw - 40) end; "
            "  if gh > mh - 40 then gh = math.max(240, mh - 40) end; "
            "  local cx = rx + math.floor((mw - gw) / 2); local cy = ry + math.floor((mh - gh) / 2); "
            "  local max_x = math.max(0, math.floor((mw - gw) / 2) - 8); "
            "  local max_y = math.max(0, math.floor((mh - gh) / 2) - 8); "
            "  local function slot_offset(k) "
            f"    local off = (k % {cycle}) * {step_px} - {center_shift}; "
            "    return math.max(-max_x, math.min(max_x, off)), math.max(-max_y, math.min(max_y, off)) "
            "  end; "
            "  return { gw = gw, gh = gh, cx = cx, cy = cy, slot_offset = slot_offset } "
            "end; "
            "local groups = {}; local group_order = {}; "
            "for _, win in ipairs(hl.get_workspace_windows(ws_id)) do "
            "  local addr = tostring(win and win.address or ''); "
            "  if win and (excl == '' or addr ~= excl) and win.floating and (win.fullscreen or 0) == 0 and not win.pinned and not skip_win(win) and win.at and win.size then "
            "    local m = win.monitor or (type(hl.get_active_monitor) == 'function' and hl.get_active_monitor()); "
            "    if m and m.width and m.height then "
            "      local g = compute_grid(m); "
            "      if math.abs((win.size.x or 0) - g.gw) <= 8 and math.abs((win.size.y or 0) - g.gh) <= 8 then "
            "        local best_k = nil; local best_score = nil; local best_ox = 0; local best_oy = 0; "
            f"        for k = 0, {cycle - 1} do "
            "          local ox, oy = g.slot_offset(k); "
            "          local dx = math.abs((win.at.x or 0) - (g.cx + ox)); "
            "          local dy = math.abs((win.at.y or 0) - (g.cy + oy)); "
            "          if dx <= 12 and dy <= 36 then "
            "            local score = dx * 4 + dy; "
            "            if best_score == nil or score < best_score then "
            "              best_k = k; best_score = score; best_ox = ox; best_oy = oy "
            "            end "
            "          end "
            "        end; "
            "        if best_k ~= nil then "
            "          local mon_key = tostring(m.id or m.name or 'default'); "
            "          if not groups[mon_key] then groups[mon_key] = { grid = g, items = {} }; table.insert(group_order, mon_key) end; "
            "          table.insert(groups[mon_key].items, { slot = best_k, ox = best_ox, oy = best_oy, ax = win.at.x or 0, ay = win.at.y or 0, addr = addr }) "
            "        end "
            "      end "
            "    end "
            "  end "
            "end; "
            "local next_step = 0; "
            "for _, mon_key in ipairs(group_order) do "
            "  local grp = groups[mon_key]; "
            "  local items = grp.items; "
            "  table.sort(items, function(a, b) "
            "    if a.slot ~= b.slot then return a.slot < b.slot end; "
            "    if a.ay ~= b.ay then return a.ay < b.ay end; "
            "    if a.ax ~= b.ax then return a.ax < b.ax end; "
            "    return a.addr < b.addr "
            "  end); "
            "  for idx = 1, #items do "
            "    local item = items[idx]; "
            f"    local new_slot = (idx - 1) % {cycle}; "
            "    local new_ox, new_oy = grp.grid.slot_offset(new_slot); "
            "    local mx = new_ox - item.ox; local my = new_oy - item.oy; "
            "    if mx ~= 0 or my ~= 0 then "
            "      hl.dispatch(hl.dsp.window.move({ x = mx, y = my, relative = true, window = 'address:' .. item.addr })) "
            "    end "
            "  end; "
            f"  next_step = (#items) % {cycle} "
            "end; "
            "debug.getregistry().omnipal_float_cascade = next_step"
        )

    def _compact_cascade_workspace(
        self,
        ws_id: Optional[str] = None,
        exclude_addr: Optional[str] = None,
    ) -> bool:
        """Compacts remaining cascaded windows upward after one window is snapped out."""
        fsize = self.get_floating_size()
        return self._eval_lua(
            self._build_compact_cascade_lua(fsize, ws_id=ws_id, exclude_addr=exclude_addr)
        )

    def get_windows(self) -> List[Dict[str, Any]]:
        """Queries all clients/windows from Hyprland via `hyprctl clients -j` safely."""
        return hypr_ipc.query_clients(timeout=0.5)

    def get_window_under_cursor(self) -> Optional[Dict[str, Any]]:
        """Finds the visible window on the active workspace under the cursor, or None."""
        pos = hypr_ipc.query_cursor_pos(timeout=0.5)
        if pos is None:
            return None
        cx, cy = pos
        monitors = hypr_ipc.query_monitors(timeout=0.5)
        active_ws_ids = {
            m.get("activeWorkspace", {}).get("id")
            for m in monitors
            if isinstance(m, dict) and "activeWorkspace" in m
        }
        candidates = []
        for c in self.get_windows():
            if not c.get("mapped", True) or c.get("hidden", False):
                continue
            ws_id = c.get("workspace", {}).get("id")
            if ws_id not in active_ws_ids:
                continue
            at = c.get("at", [0, 0])
            sz = c.get("size", [0, 0])
            if len(at) >= 2 and len(sz) >= 2:
                x, y, w, h = at[0], at[1], sz[0], sz[1]
                if x <= cx <= x + w and y <= cy <= y + h:
                    candidates.append(c)
        if not candidates:
            return None
        candidates.sort(key=lambda item: item.get("focusHistoryID", 9999))
        return candidates[0]

    def get_active_window(self) -> Optional[Dict[str, Any]]:
        """Queries the active window in Hyprland, returning its client dict or None."""
        return hypr_ipc.query_active_window(timeout=0.5)

    def _hypr_dispatch(self, lua_cmd: str, legacy_args: List[str]) -> bool:
        """Dispatches a command via Lua API (hl.dsp.*) first, falling back to legacy hyprctl dispatch."""
        return hypr_ipc.hypr_dispatch(lua_cmd, legacy_args, timeout=0.5)

    def window_action(
        self,
        action: str,
        address: str,
        workspace: Optional[str] = None,
        no_warp: bool = False,
    ) -> bool:
        """Executes focus/close/move on a validated window address via _hypr_dispatch."""
        act = str(action or "").strip().lower()
        if act not in ("focus", "close", "move"):
            print(f"Error: Unsupported window action {action!r}", file=sys.stderr)
            return False
        clean_addr = hypr_ipc.normalize_window_address(address, allow_prefix=True)
        if not clean_addr:
            print(f"Error: Invalid window address {address!r}", file=sys.stderr)
            return False
        win_arg = f"address:{clean_addr}"
        lua_win = lua_str(win_arg)
        if act == "focus":
            if no_warp:
                no_warp_lua = (
                    'local prev = hl.get_config("cursor.no_warps"); '
                    'if prev ~= nil then hl.config({ cursor = { no_warps = true } }) end; '
                    'local ok, err = pcall(function() '
                    f'  hl.dispatch(hl.dsp.focus({{ window = {lua_win} }})); '
                    f'  local w = hl.get_window({lua_win}); '
                    '  if w and w.floating then '
                    '    hl.dispatch(hl.dsp.window.alter_zorder({ mode = "top", window = w })) '
                    '  end '
                    'end); '
                    'if prev ~= nil then hl.config({ cursor = { no_warps = prev } }) end; '
                    'if not ok then error(err) end'
                )
                if self._eval_lua(no_warp_lua):
                    return True
            ok = self._hypr_dispatch(
                f"hl.dsp.focus({{ window = {lua_win} }})",
                ["focuswindow", win_arg],
            )
            if ok:
                raise_lua = (
                    f"local w = hl.get_window({lua_win}); "
                    "if w and w.floating then "
                    "  hl.dispatch(hl.dsp.window.alter_zorder({ mode = \"top\", window = w })) "
                    "end"
                )
                if not self._eval_lua(raise_lua):
                    self._hypr_dispatch(
                        f"hl.dsp.window.alter_zorder({{ mode = \"top\", window = {lua_win} }})",
                        ["alterzorder", f"top,{win_arg}"],
                    )
            return ok
        if act == "close":
            return self._hypr_dispatch(
                f"hl.dsp.window.close({{ window = {lua_win} }})",
                ["closewindow", win_arg],
            )
        ws_str = str(workspace or "").strip()
        if not _is_valid_workspace_id(ws_str):
            print(f"Error: Invalid workspace {workspace!r} for move action", file=sys.stderr)
            return False
        return self._hypr_dispatch(
            f"hl.dsp.window.move({{ workspace = {lua_str(ws_str)}, follow = false, window = {lua_win} }})",
            ["movetoworkspacesilent", f"{ws_str},{win_arg}"],
        )

    def unpin(self, address: Optional[str] = None, all_windows: bool = False) -> Dict[str, Any]:
        """Unpins pinned window(s) so they no longer float on top of all workspaces."""
        hypr_ipc._ensure_hyprland_instance()
        windows = self.get_windows()
        pinned_windows = [w for w in windows if w.get("pinned", False)]

        target_windows = []
        if all_windows:
            target_windows = pinned_windows
            if not target_windows:
                return {"unpinned": [], "message": "当前没有处于置顶状态的窗口"}
        elif address:
            clean = hypr_ipc.normalize_window_address(address, allow_prefix=True)
            addr_norm = clean.lower() if clean else ("0x" + address.lower().strip().lstrip("0x"))
            matched = [w for w in windows if str(w.get("address", "")).lower() == addr_norm]
            if not matched:
                return {"unpinned": [], "message": f"未找到地址为 {address} 的窗口"}
            win = matched[0]
            if not win.get("pinned", False):
                cls_str = f" [{win.get('class')}]" if win.get("class") else ""
                return {"unpinned": [], "message": f"窗口{cls_str} ({address}) 当前并未处于置顶状态，无需取消置顶"}
            target_windows = [win]
        else:
            active = self.get_active_window()
            if active and active.get("pinned", False):
                target_windows = [active]
            elif len(pinned_windows) == 1:
                target_windows = pinned_windows
            elif active and not pinned_windows:
                return {"unpinned": [], "message": f"当前活动窗口 [{active.get('class')}] 并未处于置顶状态"}
            elif not pinned_windows:
                return {"unpinned": [], "message": "当前没有处于置顶状态的窗口"}
            else:
                classes = ", ".join(f"[{w.get('class', '')}] {w.get('address')}" for w in pinned_windows[:3])
                return {
                    "unpinned": [],
                    "message": f"存在多个置顶窗口 ({len(pinned_windows)} 个: {classes})，请聚焦窗口后运行、指定窗口地址或加 --all",
                }

        unpinned = []
        for w in target_windows:
            addr = w.get("address")
            if not addr:
                continue
            win_arg = f"address:{addr}"
            lua_win = lua_str(win_arg)
            if not self._hypr_dispatch(f"hl.dsp.window.pin({{ window = {lua_win} }})", ["pin", win_arg]):
                _debug(f"Failed to unpin {addr}")
                continue
            if w.get("floating", False):
                self._hypr_dispatch(
                    f"hl.dsp.window.float({{ window = {lua_win}, action = 'toggle' }})",
                    ["togglefloating", win_arg],
                )
            self._hypr_dispatch(f"hl.dsp.window.tag({{ window = {lua_win}, tag = '-pop' }})", ["tagwindow", "-pop", win_arg])
            unpinned.append({
                "address": addr,
                "class": w.get("class", ""),
                "title": (w.get("title", "") or "")[:30],
            })

        return {"unpinned": unpinned, "message": "成功" if unpinned else "未执行取消置顶"}

    unpin_window = unpin

    def get_titlebars_status(self) -> bool:
        """Checks if hyprbars (window titlebars) is currently enabled via `hyprctl getoption ... -j`."""
        data = hypr_ipc.query_option("plugin:hyprbars:enabled", timeout=2.0)
        if isinstance(data, dict):
            if isinstance(data.get("bool"), bool):
                return data["bool"]
            int_val = data.get("int")
            if int_val in (0, 1):
                return int_val == 1
            if isinstance(data.get("set"), bool):
                return data["set"]
        persisted = self.get_persisted_titlebars()
        return persisted if persisted is not None else False

    def set_titlebars(self, enabled: bool, sync_persistence: bool = True) -> bool:
        """Enables or disables Omarchy's native hyprbars titlebars via idempotent Hyprland Lua."""
        if not compositor_mutation_disabled():
            plugins = hypr_ipc.query_plugins(timeout=0.5)
            if plugins is not None and not any(
                isinstance(p, dict) and p.get("name") == "hyprbars" for p in plugins
            ):
                print("⚠️ hyprbars 插件未加载，无法切换窗口标题栏", file=sys.stderr)
                return False
        if enabled:
            ok = self._eval_lua(
                'if type(hl) == "table" and type(hl.plugin) == "table" and hl.plugin.hyprbars then '
                '  if type(hl.get_config) ~= "function" or hl.get_config("plugin.hyprbars.enabled") ~= true then '
                '    hl.config({ plugin = { hyprbars = { enabled = true } } }) '
                '  end '
                'end'
            )
        else:
            ok = self._eval_lua(
                'if type(hl) == "table" and type(hl.plugin) == "table" and hl.plugin.hyprbars and (type(hl.get_config) ~= "function" or hl.get_config("plugin.hyprbars.enabled") ~= false) then hl.config({ plugin = { hyprbars = { enabled = false } } }) end'
            )

        if ok and sync_persistence:
            with engine_lock():
                try:
                    if self.get_persistence_status().get("enabled"):
                        self.set_persistence(True, titlebars=enabled, source="titlebars")
                except Exception as e:
                    _debug(f"Failed to sync persistence for titlebars: {e}")
        return ok

    def toggle_titlebars(self) -> Optional[bool]:
        """Toggles window titlebars; returns the new state, or None if the toggle failed."""
        cur = self.get_titlebars_status()
        new_st = not cur
        return new_st if self.set_titlebars(new_st) else None

    def toggle_desktop(self) -> bool:
        """Toggles between showing desktop (minimizing active workspace windows) and restoring them."""
        hypr_ipc._ensure_hyprland_instance()
        ws_info = self.get_active_workspace_info()
        ws_id = ws_info.get("id") if ws_info else None
        if not _is_valid_workspace_id(ws_id):
            return False
        ws_str = str(int(str(ws_id).strip()))

        state_file = paths._resolve_run_dir() / f"desktop_minimized_{ws_str}.json"
        all_windows = self.get_windows()
        clients = [
            c for c in all_windows
            if str(c.get("workspace", {}).get("id", "")).strip() == ws_str
            and c.get("mapped", True)
            and not c.get("hidden", False)
            and not c.get("pinned", False)
        ]

        addrs = []
        for c in clients:
            addr = hypr_ipc.normalize_window_address(c.get("address"), allow_prefix=False)
            if addr:
                addrs.append(addr)

        if addrs:
            self._ensure_run_dir()
            atomic_write_json(state_file, addrs)
            layout = self.get_workspace_layout(ws_str)
            native_minimize = False
            if layout == "floating" and shutil.which("omarchy-hyprland-window-minimize"):
                try:
                    native_minimize = dock_visibility() != "off"
                except RuntimeError as error:
                    _debug(str(error))
            if native_minimize:
                if not compositor_mutation_disabled():
                    for addr in addrs:
                        try:
                            subprocess.run(
                                ["omarchy-hyprland-window-minimize", addr],
                                capture_output=True,
                                timeout=1.0,
                                check=False,
                            )
                        except (OSError, subprocess.SubprocessError) as e:
                            _debug(f"window-minimize failed for {addr}: {e}")
                return True
            special_ws = f"special:omnipal_desktop_{ws_str}"
            lua_ops = [
                f"hl.dispatch(hl.dsp.window.move({{ workspace = {lua_str(special_ws)}, follow = false, window = {lua_str('address:' + addr)} }}))"
                for addr in addrs
            ]
            return self._eval_lua("; ".join(lua_ops))

        if state_file.exists():
            try:
                raw_addrs = json.loads(state_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw_addrs = []
            valid_addrs = []
            if isinstance(raw_addrs, list):
                for a in raw_addrs:
                    norm = hypr_ipc.normalize_window_address(a, allow_prefix=False)
                    if norm:
                        valid_addrs.append(norm)
            by_addr: Dict[str, Dict[str, Any]] = {}
            if all_windows:
                for win in all_windows:
                    w_addr = hypr_ipc.normalize_window_address(win.get("address"), allow_prefix=False)
                    if w_addr:
                        by_addr[w_addr] = win
            lua_ops = []
            if by_addr:
                desktop_special = f"special:omnipal_desktop_{ws_str}"
                for addr in valid_addrs:
                    win = by_addr.get(addr)
                    if not win:
                        continue
                    ws_name = str((win.get("workspace") or {}).get("name") or "")
                    if ws_name not in (desktop_special, "special:minimized"):
                        continue
                    if ws_name == "special:minimized":
                        for tag in (win.get("tags") or []):
                            base_tag = str(tag).rstrip("*")
                            if base_tag.startswith("omarchy-minimized-from-"):
                                lua_ops.append(
                                    f"hl.dispatch(hl.dsp.window.tag({{ tag = {lua_str('-' + base_tag)}, window = {lua_str('address:' + addr)} }}))"
                                )
                    lua_ops.append(
                        f"hl.dispatch(hl.dsp.window.move({{ workspace = {lua_str(ws_str)}, window = {lua_str('address:' + addr)} }}))"
                    )
            else:
                lua_ops = [
                    f"hl.dispatch(hl.dsp.window.move({{ workspace = {lua_str(ws_str)}, window = {lua_str('address:' + addr)} }}))"
                    for addr in valid_addrs
                ]
            ok = self._eval_lua("; ".join(lua_ops)) if lua_ops else True
            if ok:
                try:
                    state_file.unlink(missing_ok=True)
                except OSError:
                    pass
            return ok

        return False

    def send_shortcut(self, spec: str, window_class: Optional[str] = None) -> bool:
        """Forwards a shortcut to the focused window, adjusted for terminals."""
        tags: List[str] = []
        if window_class is None:
            win_data = self.get_active_window() or {}
            window_class = win_data.get("class", "") or ""
            tags = win_data.get("tags", []) or []
        try:
            mods, key = forward_for_class(spec, window_class, tags=tags)
        except ValueError as e:
            print(f"Invalid shortcut: {e}", file=sys.stderr)
            return False
        if compositor_mutation_disabled():
            return True
        arg = f"{' '.join(mods)}, {key}, activewindow"
        res = hypr_ipc.run_hyprctl(["dispatch", "sendshortcut", arg], timeout=1.0, check=False)
        if res is None:
            return False
        return res.returncode == 0 and "error" not in (getattr(res, "stdout", "") or "").lower()
