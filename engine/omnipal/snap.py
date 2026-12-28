"""Window snapping zones, interactive snap picker state, and per-window undo history."""

import json
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

from engine.omnipal import hypr_ipc, paths
from engine.omnipal.util import (
    _debug,
    atomic_write_json,
    compositor_mutation_disabled,
    engine_lock,
    lua_str,
    spawn_background,
)

SNAP_HISTORY_MAX_DEPTH = 10
SNAP_HISTORY_MAX_WINDOWS = 64


class SnapMixin:
    """Snap schema loading, layout snapping, and LIFO undo history."""

    def _load_snap_schema(self) -> None:
        if self.snap_schema_file.exists():
            try:
                with open(self.snap_schema_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.snap_zones = data.get("zones", {})
                    self.snap_layouts = data.get("templates", [])
            except (OSError, ValueError) as e:
                print(f"Warning: Failed to load snap schema {self.snap_schema_file.name}: {e}", file=sys.stderr)

    def _write_snap_layouts_cache(self) -> None:
        self._ensure_run_dir()
        data = {
            "zones": self.snap_zones,
            "templates": self.snap_layouts,
        }
        atomic_write_json(paths.SNAP_LAYOUTS_FILE, data)

    def get_snap_layouts(self) -> List[Dict[str, Any]]:
        return self.snap_layouts

    def get_snap_zones(self) -> Dict[str, Dict[str, Any]]:
        return self.snap_zones

    def _get_hypr_gap(self) -> int:
        data = hypr_ipc.query_option("general:gaps_out", timeout=0.3)
        if data:
            try:
                css = str(data.get("css", "10")).split()
                return int(css[0]) if css else 10
            except (ValueError, IndexError) as e:
                _debug(f"hyprctl getoption gaps_out parse failed: {e}")
        return 10

    def _read_snap_history(self) -> Dict[str, List[Dict[str, Any]]]:
        """Reads the in-memory runtime per-window snap undo stack."""
        path = paths.SNAP_HISTORY_FILE
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        out: Dict[str, List[Dict[str, Any]]] = {}
        for k, v in data.items():
            if isinstance(k, str) and isinstance(v, list):
                out[k] = [item for item in v if isinstance(item, dict)]
        return out

    def _capture_window_snapshot(self, target_address: Optional[str]) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
        """Captures the target window's geometry and floating/fullscreen state before snapping."""
        win: Optional[Dict[str, Any]] = None
        if target_address:
            norm_target = hypr_ipc.normalize_window_address(target_address, allow_prefix=False)
            if norm_target:
                for w in self.get_windows():
                    if hypr_ipc.normalize_window_address(w.get("address", ""), allow_prefix=False) == norm_target:
                        win = w
                        break
        if not win:
            win = self.get_active_window()
        if not isinstance(win, dict):
            return None, None
        addr = hypr_ipc.normalize_window_address(win.get("address", ""), allow_prefix=False)
        at = win.get("at")
        size = win.get("size")
        if (
            not addr
            or not isinstance(at, (list, tuple)) or len(at) < 2
            or not isinstance(size, (list, tuple)) or len(size) < 2
        ):
            return None, None
        try:
            x, y = int(at[0]), int(at[1])
            w_px, h_px = int(size[0]), int(size[1])
        except (TypeError, ValueError):
            return None, None
        if w_px <= 0 or h_px <= 0:
            return None, None
        fs_raw = win.get("fullscreen", 0)
        if fs_raw is True:
            fs_norm = 2
        elif fs_raw is False or fs_raw is None:
            fs_norm = 0
        elif isinstance(fs_raw, int) and fs_raw in (0, 1, 2):
            fs_norm = fs_raw
        else:
            fs_norm = 1 if fs_raw else 0
        return addr, {
            "x": x,
            "y": y,
            "w": w_px,
            "h": h_px,
            "floating": bool(win.get("floating", False)),
            "fullscreen": fs_norm,
            "ts": time.time(),
        }

    def _push_snap_history(self, addr: str, snapshot: Dict[str, Any]) -> None:
        """Pushes a pre-snap snapshot onto the per-window LIFO stack under engine_lock."""
        norm = hypr_ipc.normalize_window_address(addr, allow_prefix=False)
        if not norm:
            return
        self._ensure_run_dir()
        with engine_lock():
            history = self._read_snap_history()
            stack = list(history.get(norm, []))
            if stack:
                top = stack[-1]
                same = all(top.get(f) == snapshot.get(f) for f in ("x", "y", "w", "h", "floating", "fullscreen"))
                if same:
                    return
            stack.append(snapshot)
            if len(stack) > SNAP_HISTORY_MAX_DEPTH:
                stack = stack[-SNAP_HISTORY_MAX_DEPTH:]
            history[norm] = stack
            if len(history) > SNAP_HISTORY_MAX_WINDOWS:
                ordered = sorted(
                    history.items(),
                    key=lambda kv: float((kv[1][-1].get("ts") if kv[1] else 0) or 0),
                )
                history = dict(ordered[-SNAP_HISTORY_MAX_WINDOWS:])
            atomic_write_json(paths.SNAP_HISTORY_FILE, history)

    def _peek_snap_history(self, addr: Optional[str]) -> Optional[Dict[str, Any]]:
        norm = hypr_ipc.normalize_window_address(addr or "", allow_prefix=False)
        if not norm:
            return None
        stack = self._read_snap_history().get(norm, [])
        return dict(stack[-1]) if stack else None

    def _pop_snap_history(self, addr: str) -> Optional[Dict[str, Any]]:
        norm = hypr_ipc.normalize_window_address(addr, allow_prefix=False)
        if not norm:
            return None
        self._ensure_run_dir()
        with engine_lock():
            history = self._read_snap_history()
            stack = list(history.get(norm, []))
            if not stack:
                return None
            popped = stack.pop()
            if stack:
                history[norm] = stack
            else:
                history.pop(norm, None)
            atomic_write_json(paths.SNAP_HISTORY_FILE, history)
            return popped

    def _snap_history_depth(self, addr: Optional[str]) -> int:
        norm = hypr_ipc.normalize_window_address(addr or "", allow_prefix=False)
        if not norm:
            return 0
        return len(self._read_snap_history().get(norm, []))

    def snap(self, zone: str, target_address: Optional[str] = None, no_hud: bool = False) -> bool:
        """Triggers visual snap feedback and dispatches the corresponding window management action."""
        zone = zone.lower().strip()
        valid_special_zones = {"layouts", "picker", "menu", "restore", "unmax", "undo", "cascade"}
        if zone not in valid_special_zones and zone not in self.snap_zones:
            print(f"Error: Unknown snap zone '{zone}'. Valid zones: {', '.join(sorted(self.snap_zones.keys()))}", file=sys.stderr)
            return False

        clean_target_address: Optional[str] = None
        if target_address is not None and str(target_address).strip() != "":
            clean_target_address = hypr_ipc.normalize_window_address(target_address, allow_prefix=True)
            if not clean_target_address:
                print(f"Error: Invalid target window address {target_address!r}", file=sys.stderr)
                return False

        self._ensure_run_dir()
        gap = self._get_hypr_gap()

        def _summon_hud(payload: Dict[str, Any]) -> None:
            if no_hud or compositor_mutation_disabled():
                return
            # The HUD plugin watches this tmpfs cache; refresh it lazily here
            # instead of writing it from every (read-only) engine construction.
            self._write_snap_layouts_cache()
            if self._last_summon_proc and self._last_summon_proc.poll() is not None:
                self._last_summon_proc = None
            self._last_summon_proc = spawn_background(
                ["omarchy-shell", "shell", "summon", "omni.snap-feedback", json.dumps(payload)]
            )

        if zone in ("layouts", "picker", "menu"):
            target_addr = clean_target_address
            target_title = ""
            target_class = ""
            if not target_addr:
                active = self.get_active_window()
                if active and active.get("address"):
                    target_addr = active["address"]
                    target_title = active.get("title", "")
                    target_class = active.get("class", "")
                else:
                    cursor_win = self.get_window_under_cursor()
                    if cursor_win and cursor_win.get("address"):
                        target_addr = cursor_win["address"]
                        target_title = cursor_win.get("title", "")
                        target_class = cursor_win.get("class", "")
                        norm_cur = hypr_ipc.normalize_window_address(target_addr, allow_prefix=False)
                        if norm_cur:
                            self._eval_lua(f"hl.dispatch(hl.dsp.focus({{ window = {lua_str('address:' + norm_cur)} }}))")

            if target_addr and (not target_title or not target_class):
                for w in self.get_windows():
                    if w.get("address") == target_addr:
                        target_title = target_title or w.get("title", "")
                        target_class = target_class or w.get("class", "")
                        break

            undo_depth = self._snap_history_depth(target_addr)
            atomic_write_json(paths.SNAP_FILE, {
                "zone": "layouts",
                "interactive": True,
                "target_window": target_addr,
                "target_title": target_title,
                "target_class": target_class,
                "can_undo": undo_depth > 0,
                "undo_depth": undo_depth,
                "gap": gap,
                "timestamp": time.time(),
            })
            payload: Dict[str, Any] = {
                "interactive": True,
                "can_undo": undo_depth > 0,
                "undo_depth": undo_depth,
            }
            if target_addr:
                payload["target_window"] = target_addr
            if target_title:
                payload["target_title"] = target_title
            if target_class:
                payload["target_class"] = target_class
            _summon_hud(payload)
            return True

        if zone == "cascade":
            return self.cascade_workspace(no_hud=no_hud)

        find_w_lua = "local w = hl.get_active_window()\n"
        if clean_target_address:
            q_addr = lua_str(clean_target_address)
            find_w_lua = (
                f"local target_addr = {q_addr}\n"
                'if target_addr ~= "" then\n'
                '  hl.dispatch(hl.dsp.focus({ window = "address:" .. target_addr }))\n'
                "end\n"
                "local w = nil\n"
                'if target_addr ~= "" then\n'
                "  for _, win in ipairs(hl.get_windows()) do\n"
                "    if win.address == target_addr then w = win; break end\n"
                "  end\n"
                "end\n"
                "if not w then w = hl.get_active_window() end\n"
            )

        if zone == "undo":
            undo_addr = hypr_ipc.normalize_window_address(clean_target_address or "", allow_prefix=False)
            if not undo_addr:
                win = self.get_active_window() or self.get_window_under_cursor()
                undo_addr = hypr_ipc.normalize_window_address((win or {}).get("address", ""), allow_prefix=False)
            prev = self._peek_snap_history(undo_addr)
            if not undo_addr or not prev:
                print("没有可撤回的窗口大小记录", file=sys.stderr)
                return False
            try:
                px = int(prev["x"])
                py = int(prev["y"])
                pw = int(prev["w"])
                ph = int(prev["h"])
            except (KeyError, TypeError, ValueError):
                print("没有可撤回的窗口大小记录", file=sys.stderr)
                return False
            prev_floating = bool(prev.get("floating", True))
            prev_fs = int(prev.get("fullscreen", 0) or 0)

            lua_lines = [
                f"{find_w_lua}if w then",
                "  local is_fs = (w.fullscreen == true or w.fullscreen == 1 or w.fullscreen == 2)",
                "  if is_fs then hl.dispatch(hl.dsp.window.fullscreen({ mode = 'maximized' })) end",
            ]
            if prev_floating:
                lua_lines.extend([
                    "  if not w.floating then hl.dispatch(hl.dsp.window.float({ action = 'toggle' })) end",
                    f"  hl.dispatch(hl.dsp.window.resize({{ x = {pw}, y = {ph} }}))",
                    f"  hl.dispatch(hl.dsp.window.move({{ x = {px}, y = {py} }}))",
                ])
            else:
                lua_lines.append("  if w.floating then hl.dispatch(hl.dsp.window.float({ action = 'toggle' })) end")
            if prev_fs == 1:
                lua_lines.append("  hl.dispatch(hl.dsp.window.fullscreen({ mode = 'maximized' }))")
            elif prev_fs == 2:
                lua_lines.append("  hl.dispatch(hl.dsp.window.fullscreen({ mode = 'fullscreen' }))")
            lua_lines.append("end")
            lua_undo = "\n".join(lua_lines)

            if not self._eval_lua(lua_undo):
                return False
            self._pop_snap_history(undo_addr)
            atomic_write_json(paths.SNAP_FILE, {
                "zone": "undo",
                "interactive": False,
                "target_window": undo_addr,
                "restored": {
                    "x": px,
                    "y": py,
                    "w": pw,
                    "h": ph,
                    "floating": prev_floating,
                    "fullscreen": prev_fs,
                },
                "gap": gap,
                "timestamp": time.time(),
            })
            _summon_hud({
                "zone": "undo",
                "interactive": False,
                "target_window": undo_addr,
                "custom_box": {
                    "x": px,
                    "y": py,
                    "width": pw,
                    "height": ph,
                    "label": "已撤回上一窗口大小",
                },
            })
            return True

        if zone in ("restore", "unmax"):
            restore_addr = hypr_ipc.normalize_window_address(clean_target_address or "", allow_prefix=False)
            win_info: Optional[Dict[str, Any]] = None
            if restore_addr:
                for w in self.get_windows():
                    if hypr_ipc.normalize_window_address(w.get("address", ""), allow_prefix=False) == restore_addr:
                        win_info = w
                        break
            else:
                win_info = self.get_active_window() or self.get_window_under_cursor()
                restore_addr = hypr_ipc.normalize_window_address((win_info or {}).get("address", ""), allow_prefix=False)
            if win_info:
                is_fs = win_info.get("fullscreen") in (True, 1, 2)
                tags = {str(t).rstrip("*") for t in (win_info.get("tags") or [])}
                in_float_ws = bool({"omarchy-floating-workspace", "omarchy-mode-floated"} & tags)
                if not is_fs and win_info.get("floating") and in_float_ws and restore_addr and self._peek_snap_history(restore_addr):
                    return self.snap("undo", target_address=clean_target_address or restore_addr, no_hud=no_hud)

        atomic_write_json(paths.SNAP_FILE, {
            "zone": zone,
            "interactive": False,
            "target_window": clean_target_address,
            "gap": gap,
            "timestamp": time.time(),
        })
        summon_payload: Dict[str, Any] = {"zone": zone, "interactive": False}
        if clean_target_address:
            summon_payload["target_window"] = clean_target_address
        _summon_hud(summon_payload)

        if zone in ("restore", "unmax"):
            lua_restore = (
                f"{find_w_lua}if w then\n"
                "  local is_fs = (w.fullscreen == true or w.fullscreen == 1 or w.fullscreen == 2)\n"
                "  local in_float_ws = false\n"
                "  if w.tags then\n"
                "    for _, tag in ipairs(w.tags) do\n"
                "      local base = string.gsub(tag, '%*$', '')\n"
                "      if base == 'omarchy-floating-workspace' or base == 'omarchy-mode-floated' then\n"
                "        in_float_ws = true; break\n"
                "      end\n"
                "    end\n"
                "  end\n"
                "  if is_fs then\n"
                "    hl.dispatch(hl.dsp.window.fullscreen({ mode = 'maximized' }))\n"
                "  elseif w.floating and not in_float_ws then\n"
                "    hl.dispatch(hl.dsp.window.float({ action = 'toggle' }))\n"
                "  end\n"
                "end"
            )
            return self._eval_lua(lua_restore)

        if zone in self.snap_zones:
            snap_addr, pre_snapshot = self._capture_window_snapshot(clean_target_address)
            z_meta = self.snap_zones[zone]
            xr = float(z_meta.get("xr", 0.0))
            yr = float(z_meta.get("yr", 0.0))
            wr = float(z_meta.get("wr", 0.5))
            hr = float(z_meta.get("hr", 1.0))

            lua_dsp = f"""{find_w_lua}if w then
  local m = (w.monitor and w.monitor.width) and w.monitor or hl.get_active_monitor()
  if m then
    local is_fs = (w.fullscreen == true or w.fullscreen == 1 or w.fullscreen == 2)
    if is_fs then hl.dispatch(hl.dsp.window.fullscreen({{ mode = 'maximized' }})) end
    if not w.floating then hl.dispatch(hl.dsp.window.float({{ action = 'toggle' }})) end
    local scale = (m.scale and m.scale > 0) and m.scale or 1
    local mw = math.floor(m.width / scale)
    local mh = math.floor(m.height / scale)
    if ((m.transform or 0) % 2) == 1 then
      mw, mh = mh, mw
    end
    local gap = {gap}
    local res = m.reserved or {{}}
    local rx = (m.x or 0) + (res.left or 0) + gap
    local ry = (m.y or 0) + (res.top or 0) + gap
    local rw = mw - ((res.left or 0) + (res.right or 0)) - gap * 2
    local rh = mh - ((res.top or 0) + (res.bottom or 0)) - gap * 2
    local tb = 0
    if hl.plugin and hl.plugin.hyprbars and hl.get_config and hl.get_config("plugin.hyprbars.enabled") ~= false then
      local has_tb_tag = false
      local is_pip = false
      if w.tags then
        for _, tag in ipairs(w.tags) do
          local base = string.gsub(tag, '%*$', '')
          if base == 'omarchy-titlebar' then has_tb_tag = true end
          if base == 'pip' then is_pip = true end
        end
      end
      local cls = string.lower(tostring(w.class or ''))
      local is_self_framed = false
      for _, pat in ipairs({{ "chromium", "google-chrome", "brave-browser", "brave-origin", "microsoft-edge", "vivaldi-stable", "helium" }}) do
        if cls == pat then is_self_framed = true; break end
      end
      if has_tb_tag and not is_pip and not is_self_framed then
        tb = tonumber(hl.get_config("plugin.hyprbars.bar_height")) or 30
      end
    end
    local is_left_edge = {1 if xr == 0.0 else 0}
    local is_right_edge = {1 if (xr + wr) >= 0.99 else 0}
    local is_top_edge = {1 if yr == 0.0 else 0}
    local is_bottom_edge = {1 if (yr + hr) >= 0.99 else 0}
    local tw = math.floor(rw * {round(wr, 3)}) - math.floor(gap * (1 - is_right_edge * is_left_edge) / 2)
    local th = math.floor(rh * {round(hr, 3)}) - math.floor(gap * (1 - is_top_edge * is_bottom_edge) / 2) - tb
    local tx = rx + math.floor(rw * {round(xr, 3)}) + math.floor(gap * (1 - is_left_edge) / 2)
    local ty = ry + math.floor(rh * {round(yr, 3)}) + math.floor(gap * (1 - is_top_edge) / 2) + tb
    th = math.max(100, th)
    hl.dispatch(hl.dsp.window.resize({{ x = math.floor(tw), y = math.floor(th) }}))
    hl.dispatch(hl.dsp.window.move({{ x = math.floor(tx), y = math.floor(ty) }}))
  end
end"""
            ok = self._eval_lua(lua_dsp)
            if ok and snap_addr and pre_snapshot:
                self._push_snap_history(snap_addr, pre_snapshot)
            if ok and self.get_effective_window_mode() == "floating":
                compact_fn = getattr(self, "_compact_cascade_workspace", None)
                if callable(compact_fn):
                    compact_fn(exclude_addr=snap_addr)
            return ok
        return True
