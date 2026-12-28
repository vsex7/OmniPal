"""OmniPalEngine: the in-memory keybinding overlay engine."""

import datetime
import json
import os
import signal
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from engine.omnipal import hypr_ipc, paths
from engine.omnipal.app_rules import AppRulesMixin
from engine.omnipal.diagnostics import DiagnosticsMixin
from engine.omnipal.hypr_ipc import (
    _dedupe_binds_lua, _ensure_hyprland_instance, _native_stash_lua, _native_unstash_lua, find_socket2_path,
)
from engine.omnipal.profiles import (
    FORWARD_ACTION, LUA_DISPATCHERS, RETIRED_MODES, combo_key, combo_str_key, filter_profile_bindings,
    forward_lua, load_catalog_data, load_fixed_bindings,
    load_persistence_status, load_terminal_patterns, migrate_retired_mode_files,
    normalize_floating_size, normalize_window_policy, parse_forward, save_persistence_config,
)
from engine.omnipal.util import (
    LUA_RESTORE_BASELINE, _KEEP, _debug, atomic_write_json, combo_signature, compositor_mutation_disabled,
    engine_lock, find_duplicate_binds, format_combo, lua_str, spawn_background, write_state_json,
)
from engine.omnipal.version import __version__
from engine.omnipal.window_ops import (
    WindowOpsMixin, _is_valid_workspace_id, _sanitize_saved_workspace_layouts, _validated_workspace_layout,
)

# Physical key names bound via `code:NN` in Omarchy (invisible in `hyprctl binds -j`).
_CODE_KEY_NAMES = frozenset(
    {"1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "MINUS", "EQUAL", "-", "="}
)


class OmniPalEngine(WindowOpsMixin, DiagnosticsMixin, AppRulesMixin):
    def __init__(self, root_dir: Optional[Path] = None, user_profiles_dir: Optional[Path] = None):
        self.root_dir = root_dir or Path(__file__).resolve().parents[2]
        self.user_profiles_dir = Path(user_profiles_dir) if user_profiles_dir else paths.resolve_user_profiles_dir()
        self.schema_file = self.root_dir / "schema" / "actions.json"
        self.snap_schema_file = self.root_dir / "schema" / "snap_layouts.json"
        self.profiles_dir = self.root_dir / "profiles"
        self.fixed_bindings: List[Dict[str, Any]] = load_fixed_bindings(self.root_dir)
        self.actions_catalog: Dict[str, Dict[str, Any]] = {}
        self.profiles: Dict[str, Dict[str, Any]] = {}
        self.snap_zones: Dict[str, Dict[str, Any]] = {}
        self.snap_layouts: List[Dict[str, Any]] = []
        self._last_summon_proc = None
        self._hyprbars_reload_attempted: bool = False
        self.window_policy: str = "follow-profile"
        self.floating_size: str = "native"
        self._saved_workspace_layouts: Dict[str, str] = {}
        self._layout_file_backups: Dict[str, str] = {}
        self._last_state_sig: Optional[Tuple[int, int, int]] = None
        self._live_details_memo: Optional[Dict[Tuple[int, str], List[Dict[str, Any]]]] = None
        self._live_table_known: bool = True
        self._ensure_run_dir()
        self._sync_state_from_disk(force_initial=True)
        self._load_workspace_layout_ledger()
        if not paths.STATE_FILE.exists():
            try:
                persisted_pol = self.get_persisted_window_policy()
                if persisted_pol:
                    self.window_policy = persisted_pol
                persisted_fs = self.get_persisted_floating_size()
                if persisted_fs:
                    self.floating_size = persisted_fs
            except (OSError, ValueError) as e:
                _debug(f"ignoring unreadable persisted window policy: {e}")
        self._load_catalog()
        self._load_snap_schema()
        # No writes or compositor queries here: read-only commands (status,
        # list, export) construct the engine and must stay side-effect free.
        # The snap cache and baseline snapshot are created lazily by the
        # mutating paths that actually need them.
        self.baseline_bindings: Dict[str, Any] = {}
        self._load_baseline_cache()
        try:
            signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        except (ValueError, AttributeError, OSError):
            pass

    def _ensure_run_dir(self) -> None:
        try:
            run_dir = paths._resolve_run_dir()
            run_dir.mkdir(parents=True, exist_ok=True)
            run_dir.chmod(0o700)
        except OSError as e:
            _debug(f"cannot ensure run dir: {e}")

    def _find_socket2_path(self) -> Optional[Path]:
        return find_socket2_path()

    def _eval_lua(self, lua_code: str) -> bool:
        return hypr_ipc.eval_lua(lua_code, timeout=3.0)

    def _eval_lua_strict(self, lua_code: str) -> bool:
        return hypr_ipc.eval_lua_strict(lua_code, timeout=3.0)

    def _reload_config_only(self, timeout: float = 3.0) -> bool:
        return hypr_ipc.reload_config_only(timeout=timeout)

    def _reload_hyprland(self) -> bool:
        return hypr_ipc.reload_hyprland(timeout=3.0)

    def _load_catalog(self) -> None:
        self.actions_catalog, self.profiles = load_catalog_data(
            self.schema_file, self.profiles_dir, self.user_profiles_dir
        )

    def list_profiles(self) -> List[Dict[str, Any]]:
        """Returns structured metadata for all available profiles (built-in and user)."""
        return [
            {
                "id": p_id, "name": p_data.get("name", p_id),
                "description": p_data.get("description", ""),
                "bindings_count": len(p_data.get("bindings", [])),
                "window_mode": p_data.get("window_mode", "tiled"),
                "display": p_data.get("display", {}),
                "source": p_data.get("_source", "project"),
                "override": p_data.get("_override", False),
                "file": p_data.get("_file", ""),
            }
            for p_id, p_data in self.profiles.items()
        ]

    # --- Configuration persistence (~/.config/omnipal/persistence.json) ---

    def get_persistence_status(self) -> Dict[str, Any]:
        return load_persistence_status()

    def get_persisted_profile(self) -> Optional[str]:
        st = self.get_persistence_status()
        p = st.get("profile")
        return p if st["enabled"] and p in self.profiles else None

    def get_persisted_window_policy(self) -> Optional[str]:
        st = self.get_persistence_status()
        pol = st.get("window_policy")
        return pol if st["enabled"] and pol in ("tiled", "floating", "scrolling", "follow-profile") else None

    def get_persisted_floating_size(self) -> Optional[str]:
        st = self.get_persistence_status()
        fs = normalize_floating_size(st.get("floating_size"))
        return fs if st["enabled"] and fs else None

    def get_persisted_titlebars(self) -> Optional[bool]:
        st = self.get_persistence_status()
        return st["titlebars"] if st["enabled"] and isinstance(st.get("titlebars"), bool) else None

    def set_persistence(
        self,
        enabled: bool,
        profile: Optional[str] = None,
        window_policy: Optional[str] = None,
        titlebars: Optional[bool] = None,
        source: str = "unspecified",
        floating_size: Optional[str] = None,
    ) -> bool:
        """Enables/disables profile and window policy persistence atomically under engine_lock."""
        with engine_lock():
            state_mode = self.get_state().get("mode") if enabled else None
            return save_persistence_config(
                self.profiles, enabled, profile, window_policy, titlebars,
                state_mode, self.get_window_policy(), source, floating_size=floating_size,
            )

    def migrate_retired_modes(self) -> List[str]:
        """Retired built-in modes (kde) fall back to windows across state, persistence, and app rules."""
        with engine_lock():
            logs, state_changed = migrate_retired_mode_files(self.profiles)
            if state_changed:
                self._record_state_stat()
            return logs

    # --- Live binds & overlay building ---

    def _live_bind_details(self) -> Dict[Tuple[int, str], List[Dict[str, Any]]]:
        details, known = hypr_ipc.live_bind_details_checked(timeout=2.0)
        # Cached for the duration of one _native_state() call so details and
        # counts share a single `hyprctl binds -j` query.
        self._live_details_memo = details
        self._live_table_known = known
        return details

    def _live_bind_counts(self) -> Dict[Tuple[int, str], int]:
        details = self._live_details_memo
        if details is None:
            details = self._live_bind_details()
        return {sig: len(lst) for sig, lst in details.items() if lst}

    def _native_details(
        self, own_overlay: Optional[List[Dict[str, Any]]] = None
    ) -> Optional[Dict[Tuple[int, str], List[Dict[str, Any]]]]:
        """Live bind details minus OmniPal's own overlay, or None when unidentifiable."""
        return hypr_ipc.strip_overlay_from_details(self._live_bind_details(), own_overlay)

    def _native_counts(self, own_overlay: Optional[List[Dict[str, Any]]] = None) -> Dict[Tuple[int, str], int]:
        return hypr_ipc.strip_overlay_from_counts(self._live_bind_counts(), own_overlay)

    def _native_state(
        self, own_overlay: Optional[List[Dict[str, Any]]] = None
    ) -> Tuple[Dict[Tuple[int, str], int], Dict[Tuple[int, str], List[Dict[str, Any]]], bool]:
        """Returns (native_counts, native_details, live_table_known) from one live query.

        ``live_table_known`` is False both when the compositor query failed and
        when an own-overlay entry could not be identified, so callers fall back
        to a config reload instead of guessing.
        """
        self._live_details_memo = None
        try:
            details = self._native_details(own_overlay)
            if details is None:
                return {}, {}, False
            counts = self._native_counts(own_overlay)
            return counts, details, bool(getattr(self, "_live_table_known", True))
        finally:
            self._live_details_memo = None

    def _build_bind_ops(
        self,
        target_bindings: List[Dict[str, Any]],
        native_counts: Optional[Dict[Tuple[int, str], int]] = None,
        native_details: Optional[Dict[Tuple[int, str], List[Dict[str, Any]]]] = None,
        live_table_known: bool = True,
    ) -> Tuple[List[str], List[Dict[str, Any]]]:
        """Builds unbind-then-bind Lua ops and overlay records for bindings."""
        native_counts = native_counts or {}
        native_details = native_details or {}
        lua_ops: List[str] = []
        records: List[Dict[str, Any]] = []
        terminals = None

        for b in target_bindings:
            action_id = b.get("action")
            action_meta = self.actions_catalog.get(action_id, {})
            name = b.get("name") or action_meta.get("name", action_id)
            mod, key = b.get("mod", "").strip(), b.get("key", "").strip()
            if not key:
                continue

            # Validate forward_shortcut BEFORE emitting any stash/unbind op
            fwd_spec: Optional[Tuple[List[str], str]] = None
            fwd_when_apps: Optional[List[str]] = None
            fwd_fallback_lua: Optional[str] = None
            if action_id == FORWARD_ACTION:
                try:
                    fwd_spec = parse_forward(b.get("forward", ""))
                except ValueError as e:
                    print(f"Skipping forward binding {format_combo(mod, key)}: {e}", file=sys.stderr)
                    continue
                raw_when = b.get("when_apps")
                if raw_when is not None:
                    if not isinstance(raw_when, list) or not raw_when or not all(isinstance(x, str) and x.strip() for x in raw_when):
                        print(f"Skipping forward binding {format_combo(mod, key)}: invalid when_apps", file=sys.stderr)
                        continue
                    fwd_when_apps = [x.strip() for x in raw_when]
                fb_action = b.get("fallback_action")
                if fb_action is not None:
                    if not isinstance(fb_action, str) or fb_action == FORWARD_ACTION or fb_action not in self.actions_catalog:
                        print(f"Skipping forward binding {format_combo(mod, key)}: invalid fallback_action {fb_action!r}", file=sys.stderr)
                        continue
                    fb_meta = self.actions_catalog[fb_action]
                    if fb_meta.get("display_only") is True:
                        print(f"Skipping forward binding {format_combo(mod, key)}: display_only fallback_action {fb_action!r}", file=sys.stderr)
                        continue
                    if fb_action in LUA_DISPATCHERS:
                        expr = LUA_DISPATCHERS[fb_action]
                        fwd_fallback_lua = f"({expr})()" if expr.lstrip().startswith("function(") else f"hl.dispatch({expr})"
                    elif fb_meta.get("dispatcher") in ("exec", None, ""):
                        fb_cmd = fb_meta.get("default_arg", "")
                        if not isinstance(fb_cmd, str):
                            fb_cmd = ""
                        fwd_fallback_lua = f"hl.dispatch(hl.dsp.exec_cmd({lua_str(fb_cmd)}))"
                    else:
                        print(f"Skipping forward binding {format_combo(mod, key)}: unsupported fallback_action {fb_action!r}", file=sys.stderr)
                        continue

            combo = format_combo(mod, key)
            sig = combo_signature(combo)
            n_native = native_counts.get(sig, 0)
            is_code_collision = bool(sig[0] & 64) and sig[1] in _CODE_KEY_NAMES
            unbind_native = (
                (n_native > 0)
                or (action_id == FORWARD_ACTION)
                or is_code_collision
                or (not live_table_known)
            )
            restorable = True

            if (not live_table_known) or is_code_collision:
                restorable = False
            elif n_native > 0:
                stash = _native_stash_lua(combo, native_details.get(sig, []), n_native)
                if stash:
                    lua_ops.append(stash)
                else:
                    restorable = False

            for _ in range(max(0, n_native - 1)):
                lua_ops.append(f"hl.unbind({lua_str(combo)})")

            c_lit, n_lit = lua_str(combo), lua_str(name)
            lua_ops.append(f"hl.unbind({c_lit})")
            if action_id == FORWARD_ACTION and fwd_spec is not None:
                if terminals is None:
                    terminals = load_terminal_patterns()
                fwd_lua = forward_lua(
                    fwd_spec[0],
                    fwd_spec[1],
                    terminals,
                    when_apps=fwd_when_apps,
                    fallback_lua=fwd_fallback_lua,
                )
                lua_ops.append(f"o.bind({c_lit}, {n_lit}, {fwd_lua})")
            elif action_id in LUA_DISPATCHERS:
                lua_ops.append(f"o.bind({c_lit}, {n_lit}, {LUA_DISPATCHERS[action_id]})")
            else:
                cmd = b.get("arg") or action_meta.get("default_arg", "")
                lua_ops.append(f"o.bind({c_lit}, {n_lit}, {lua_str(cmd)})")

            records.append({
                "action": action_id, "combo": combo, "name": name,
                **({"native_unbound": True} if unbind_native else {}),
                **({"native_restorable": restorable, "native_count": n_native} if unbind_native else {}),
            })
        return lua_ops, records

    def fixed_combos(self) -> Dict[str, str]:
        return {format_combo(b.get("mod", ""), b["key"]): b["action"] for b in self.fixed_bindings}

    def _without_fixed(self, bindings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        fixed = {combo_key(b.get("mod", ""), b["key"]) for b in self.fixed_bindings}
        return [b for b in bindings if combo_key(b.get("mod", ""), b.get("key", "")) not in fixed]

    def _without_protected(self, profile_id: str, bindings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return filter_profile_bindings(self.root_dir, profile_id, bindings, self.fixed_bindings)

    def _target_bindings(self, mode: str) -> List[Dict[str, Any]]:
        return filter_profile_bindings(
            self.root_dir, mode, self.profiles[mode].get("bindings", []), self.fixed_bindings
        )

    def _fixed_bind_ops(self) -> List[str]:
        ops, _ = self._build_bind_ops(self.fixed_bindings)
        return ops

    def _fixed_unbind_ops(self) -> List[str]:
        return [f"hl.unbind({lua_str(format_combo(b.get('mod', ''), b['key']))})" for b in self.fixed_bindings if b.get("key")]

    def _finalize_fixed_binds(self, clear_fixed: bool) -> bool:
        if clear_fixed:
            ops = self._fixed_unbind_ops()
            return self._eval_lua("; ".join(ops)) if ops else True
        return self.apply_fixed_bindings()

    def apply_fixed_bindings(self) -> bool:
        """(Re-)injects the fixed entry points."""
        ops = self._fixed_bind_ops()
        ok = self._eval_lua("; ".join(ops)) if ops else True
        if ok:
            self.dedupe_binds()
        return ok

    def dedupe_binds(self) -> int:
        """Self-heal: collapse identical duplicate native binds."""
        details = self._live_bind_details()
        dups = sum(find_duplicate_binds([b for lst in details.values() for b in lst]).values())
        if dups:
            ops = _dedupe_binds_lua(details)
            if ops:
                print(f"⚠️ Collapsing {dups} duplicate key binds", file=sys.stderr, flush=True)
                self._eval_lua("; ".join(ops))
        return dups

    def _reinject_active_bindings(self, target_mode: str) -> bool:
        """Re-applies the active overlay bindings into Hyprland after a config reload."""
        with engine_lock():
            if target_mode not in self.profiles or target_mode == "omarchy":
                return self.apply_fixed_bindings()
            target_bindings = self._target_bindings(target_mode)
            # After a config reload the old overlay's Lua binds may still be
            # live; they must be excluded or they get stashed as "natives" and
            # rebound by restore() as ghost shortcuts.
            counts, details, live_known = self._native_state(self._get_active_overlay())
            lua_ops, records = self._build_bind_ops(target_bindings, counts, details, live_table_known=live_known)
            if lua_ops:
                lua_ops.insert(0, "debug.getregistry().omnipal_stash = nil")
            lua_ops.extend(self._fixed_bind_ops())
            if lua_ops:
                ok = self._eval_lua("; ".join(lua_ops))
                if ok:
                    self.dedupe_binds()
                    if self._write_active_overlay(records) is False:
                        print(
                            "Warning: Failed to persist the active overlay ledger after reinject",
                            file=sys.stderr,
                        )
                        return False
                return ok
            return True

    # --- State, overlay, and baseline cache ---

    def _record_state_stat(self) -> None:
        try:
            st = paths.STATE_FILE.stat()
            self._last_state_sig = (st.st_ino, st.st_mtime_ns, st.st_size)
        except OSError:
            self._last_state_sig = None

    def _sync_state_from_disk(self, force_initial: bool = False) -> None:
        sf = paths.STATE_FILE
        if not sf.exists():
            if force_initial:
                self._last_state_sig = None
            return
        try:
            st = sf.stat()
            cur_sig = (st.st_ino, st.st_mtime_ns, st.st_size)
            if not force_initial and cur_sig == self._last_state_sig:
                return
            data = self._read_json(sf, dict, None)
            if data is not None:
                pol = normalize_window_policy(data.get("window_policy"))
                if pol:
                    self.window_policy = pol
                fs = normalize_floating_size(data.get("floating_size"))
                if fs:
                    self.floating_size = fs
                if isinstance(data.get("saved_workspace_layouts"), dict):
                    self._saved_workspace_layouts = _sanitize_saved_workspace_layouts(data["saved_workspace_layouts"])
            # The durable ~/.config ledger outranks the tmpfs copy (which is
            # wiped on reboot) and carries original layout-file backups.
            self._load_workspace_layout_ledger()
            self._last_state_sig = cur_sig
        except OSError as e:
            _debug(f"ignoring unreadable state file: {e}")

    def get_state(self) -> Dict[str, Any]:
        cur_policy = self.get_window_policy()
        cur_fsize = self.get_floating_size()
        sock = self._find_socket2_path()
        compositor_connected = sock is not None and sock.exists()
        default_state = {
            "version": __version__, "mode": "omarchy", "name": "原生",
            "display": self.profiles.get("omarchy", {}).get("display", {"icon": "⊡", "brief": "OMA", "color": "#a3be8c"}),
            "active_bindings_count": 0, "status": "idle", "window_policy": cur_policy,
            "floating_size": cur_fsize,
            "effective_window_mode": self.get_effective_window_mode("omarchy", cur_policy),
            "compositor_connected": compositor_connected,
        }
        data = self._read_json(paths.STATE_FILE, dict, None)
        if data is None:
            return default_state
        pol = normalize_window_policy(data.get("window_policy")) or cur_policy
        fs = normalize_floating_size(data.get("floating_size")) or cur_fsize
        self.window_policy = pol
        self.floating_size = fs
        cur_m = data.get("mode", "omarchy")
        data["window_policy"] = pol
        data["floating_size"] = fs
        data["effective_window_mode"] = self.get_effective_window_mode(cur_m, pol)
        data["compositor_connected"] = compositor_connected
        if not data.get("display"):
            data["display"] = self.profiles.get(cur_m, {}).get("display", {})
        return data

    def _resolve_auto(self, mode: str, auto: Any) -> Optional[Dict[str, Any]]:
        if auto is _KEEP:
            prev = self.get_state().get("auto")
            return prev if isinstance(prev, dict) and prev.get("mode") == mode else None
        return auto or None

    def _write_state(
        self, mode: str, count: int, policy: Optional[str] = None, auto: Any = _KEEP, floating_size: Optional[str] = None
    ) -> None:
        with engine_lock():
            self._sync_state_from_disk()
            auto = self._resolve_auto(mode, auto)
            self._ensure_run_dir()
            profile_data = self.profiles.get(mode, {})
            daemon_pid = None
            try:
                if paths.PID_FILE.exists():
                    daemon_pid = int(paths.PID_FILE.read_text(encoding="utf-8").strip())
            except (OSError, ValueError) as e:
                _debug(e)

            cur_policy = normalize_window_policy(policy) if policy else None
            cur_fsize = normalize_floating_size(floating_size) if floating_size else None
            if not cur_policy or not cur_fsize:
                disk = self._read_json(paths.STATE_FILE, dict, {})
                cur_policy = cur_policy or normalize_window_policy(disk.get("window_policy"))
                cur_fsize = cur_fsize or normalize_floating_size(disk.get("floating_size"))
            cur_policy = cur_policy or normalize_window_policy(getattr(self, "window_policy", None)) or "follow-profile"
            cur_fsize = cur_fsize or normalize_floating_size(getattr(self, "floating_size", None)) or "native"
            self.window_policy = cur_policy
            self.floating_size = cur_fsize
            sock = self._find_socket2_path()
            state_data: Dict[str, Any] = {
                "version": __version__, "mode": mode, "name": profile_data.get("name", mode),
                "display": profile_data.get("display", {}), "active_bindings_count": count,
                "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "pid": os.getpid(), "daemon_pid": daemon_pid,
                "status": "active" if mode != "omarchy" else "native",
                "window_policy": cur_policy, "floating_size": cur_fsize,
                "effective_window_mode": self.get_effective_window_mode(mode, cur_policy),
                "compositor_connected": sock is not None and sock.exists(),
                "saved_workspace_layouts": _sanitize_saved_workspace_layouts(self._saved_workspace_layouts),
            }
            if auto:
                state_data["auto"] = auto
            if write_state_json(paths.STATE_FILE, state_data):
                self._record_state_stat()
            if not compositor_mutation_disabled():
                spawn_background(["omarchy-shell", "-q", "omni.mode-indicator", "refresh"])

    def _read_json(self, path: Path, expected_type: type, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, expected_type) else default
        except (OSError, ValueError) as e:
            _debug(f"ignoring unreadable {path.name}: {e}")
            return default

    def _get_active_overlay(self) -> List[Dict[str, Any]]:
        return self._read_json(paths.OVERLAY_FILE, list, [])

    def _write_active_overlay(self, bindings: List[Dict[str, Any]]) -> bool:
        self._ensure_run_dir()
        return atomic_write_json(paths.OVERLAY_FILE, bindings)

    def _load_baseline_cache(self) -> Dict[str, Any]:
        loaded = self._read_json(paths.BASELINE_FILE, dict, None)
        if loaded is not None:
            self.baseline_bindings = loaded
        return self.baseline_bindings

    def _snapshot_baseline_bindings(self, force: bool = False) -> Dict[str, Any]:
        """Snapshots compositor keybindings overlapping OmniPal profiles/actions as list-per-combo."""
        if not force and (self.baseline_bindings or (paths.BASELINE_FILE.exists() and self._load_baseline_cache()) or self._get_active_overlay()):
            return self.baseline_bindings
        # Never snapshot OmniPal's own overlay or fixed entry points as native.
        own_overlay = list(self._get_active_overlay())
        for fb in self.fixed_bindings:
            action = fb.get("action")
            own_overlay.append({
                "combo": format_combo(fb.get("mod", ""), fb.get("key", "")),
                "name": fb.get("name") or self.actions_catalog.get(action, {}).get("name", action),
            })
        captured = hypr_ipc.snapshot_profile_baseline(
            self.profiles, self.fixed_bindings, self.omarchy_core_bindings(), self.actions_catalog,
            own_overlay=own_overlay,
        )
        if captured:
            self.baseline_bindings = captured
            self._ensure_run_dir()
            atomic_write_json(paths.BASELINE_FILE, captured)
        return self.baseline_bindings

    def _build_dynamic_restore_lua(
        self, filter_combos: Optional[Set[str]] = None, native_counts: Optional[Dict[Tuple[int, str], int]] = None
    ) -> Optional[str]:
        return hypr_ipc.build_dynamic_restore_lua(self.baseline_bindings, filter_combos, native_counts)

    # --- Core restore / teardown / switch / cycle ---

    def restore(
        self,
        auto: Any = _KEEP,
        sync_persistence: bool = True,
        clear_fixed: bool = False,
        force_tiled: bool = False,
    ) -> bool:
        """Atomically removes overlay, restores workspace layouts & native binds, then cleans OVERLAY_FILE."""
        with engine_lock():
            self._sync_state_from_disk()
            auto = self._resolve_auto("omarchy", auto)
            if clear_fixed and force_tiled:
                # Teardown fallback: remove OmniPal templates that have no
                # ledger record (post-reboot residue) instead of reporting
                # success while leaving the workspace modified.
                self._cleanup_orphan_workspace_layouts(set(self._saved_workspace_layouts))
            active_overlay = self._get_active_overlay()
            lua_lines = [f"hl.unbind({lua_str(b['combo'])})" for b in active_overlay if b.get("combo")]

            if not self.baseline_bindings:
                self._load_baseline_cache()

            stashed = {
                combo_str_key(b["combo"]) for b in active_overlay
                if b.get("native_unbound") and b.get("native_count", 0) > 0 and b.get("combo")
            }
            displaced = {
                combo_str_key(b["combo"]) for b in active_overlay
                if b.get("native_unbound") and b.get("combo")
            }
            replay = displaced - stashed
            native_counts, _, live_known = self._native_state(active_overlay)
            if replay:
                dynamic_lua = self._build_dynamic_restore_lua(filter_combos=replay, native_counts=native_counts)
                if dynamic_lua:
                    lua_lines.append(dynamic_lua)
                elif not self.baseline_bindings:
                    lua_lines.append(LUA_RESTORE_BASELINE)

            lua_lines.extend(self._fixed_unbind_ops() if clear_fixed else self._fixed_bind_ops())
            if lua_lines and not self._eval_lua("; ".join(lua_lines)):
                print("Warning: Restore evaluation failed; retaining active overlay for retry", file=sys.stderr)
                return False

            policy_restored, config_reloaded = True, False
            cur_wm = self._get_applied_window_mode()
            eff_omarchy = self.get_effective_window_mode("omarchy")
            need_policy = (
                force_tiled
                or (cur_wm in ("floating", "scrolling") and eff_omarchy != cur_wm)
                or (bool(self._saved_workspace_layouts) and eff_omarchy == "tiled")
            )
            if need_policy and (cur_wm in ("floating", "scrolling") or self._saved_workspace_layouts):
                res = self._restore_saved_workspace_layouts(force_tiled=force_tiled)
                policy_restored = res is not None
                config_reloaded = bool(res)
                if policy_restored:
                    self._set_applied_window_mode("tiled")
                    self._notify_omarchy_layout()
            elif force_tiled and cur_wm in ("floating", "scrolling"):
                self._set_applied_window_mode("tiled")

            if not policy_restored:
                print("Warning: Restore window policy reload failed; retaining active overlay for retry", file=sys.stderr)
                return False

            unbound = [b for b in active_overlay if b.get("native_unbound")]
            ok = True
            if unbound:
                if config_reloaded:
                    ok = self._finalize_fixed_binds(clear_fixed)
                elif all(b.get("native_restorable", False) for b in unbound):
                    restore_ops = [
                        _native_unstash_lua(
                            b["combo"],
                            native_counts.get(combo_signature(b["combo"]), 0) if live_known else None,
                        )
                        for b in unbound if b.get("native_count", 0) > 0 and b.get("combo")
                    ]
                    if not restore_ops or self._eval_lua_strict("; ".join(restore_ops)):
                        ok = self._finalize_fixed_binds(True) if clear_fixed and self.fixed_bindings else True
                    else:
                        print("Native rebind from stash failed; falling back to hyprctl reload", file=sys.stderr)
                        ok = self._reload_hyprland() and self._finalize_fixed_binds(clear_fixed)
                else:
                    ok = self._reload_hyprland() and self._finalize_fixed_binds(clear_fixed)
            elif config_reloaded and not clear_fixed:
                ok = self.apply_fixed_bindings()

            if not ok:
                print("Warning: Native binding restoration failed; retaining active overlay for retry", file=sys.stderr)
                return False

            try:
                if paths.OVERLAY_FILE.exists():
                    paths.OVERLAY_FILE.unlink()
            except OSError:
                pass

            self._write_state("omarchy", 0, auto=auto)
            if not clear_fixed:
                self.dedupe_binds()
            if sync_persistence and self.get_persistence_status()["enabled"]:
                self.set_persistence(True, profile="omarchy")
            return True

    def teardown(self) -> bool:
        """Full shutdown/uninstall teardown: unbinds fixed entries & force-restores all workspaces."""
        return self.restore(sync_persistence=False, clear_fixed=True, force_tiled=True)

    def switch_mode(
        self, target_mode: str, _rollback: bool = False, auto: Any = _KEEP, sync_persistence: bool = True
    ) -> bool:
        """Atomically switches the in-memory keybindings to target_mode with rollback on error."""
        with engine_lock():
            self._sync_state_from_disk()
            target_mode = target_mode.lower().strip()
            if target_mode in RETIRED_MODES and target_mode not in self.profiles:
                raise ValueError(f"Mode '{target_mode}' has been removed. Valid modes: {', '.join(self.profiles)}")
            if target_mode not in self.profiles:
                raise ValueError(f"Unknown mode '{target_mode}'. Available modes: {', '.join(self.profiles)}")
            if target_mode == "omarchy":
                return self.restore(auto=auto, sync_persistence=sync_persistence)

            previous_mode = self.get_state().get("mode", "omarchy")
            auto = self._resolve_auto(target_mode, auto)
            target_bindings = self._target_bindings(target_mode)

            if any(b.get("native_unbound") for b in self._get_active_overlay()):
                if not self.restore(sync_persistence=False):
                    return False

            if not self.baseline_bindings:
                self._snapshot_baseline_bindings()

            current_overlay = self._get_active_overlay()
            native_counts, native_details, live_known = self._native_state(current_overlay)
            lua_ops: List[str] = []
            if current_overlay:
                current_keys = set()
                for b in current_overlay:
                    combo = b.get("combo")
                    if combo:
                        current_keys.add(combo_str_key(combo))
                        lua_ops.append(f"hl.unbind({lua_str(combo)})")
                target_keys = {combo_key(b.get("mod", ""), b.get("key", "")) for b in target_bindings if b.get("key", "").strip()}
                released_keys = current_keys - target_keys
                if released_keys:
                    dyn = self._build_dynamic_restore_lua(filter_combos=released_keys, native_counts=native_counts)
                    if dyn:
                        lua_ops.append(dyn)

            bind_ops, new_records = self._build_bind_ops(
                target_bindings, native_counts, native_details, live_table_known=live_known
            )
            lua_ops.extend(bind_ops)
            lua_ops.extend(self._fixed_bind_ops())

            success = self._eval_lua("; ".join(lua_ops))
            if success:
                self.dedupe_binds()
                if self._write_active_overlay(new_records) is False:
                    # Without a ledger the next restore cannot clean up, so undo
                    # the new binds and reload to bring the natives back.
                    print(
                        "Warning: Failed to persist the active overlay ledger; rolling back switch",
                        file=sys.stderr,
                    )
                    unbind_new = [f"hl.unbind({lua_str(rec['combo'])})" for rec in new_records]
                    if unbind_new:
                        self._eval_lua("; ".join(unbind_new))
                    if any(rec.get("native_unbound") for rec in new_records):
                        self._reload_hyprland()
                    return False
                self._write_state(target_mode, len(new_records), auto=auto)
                if sync_persistence and self.get_persistence_status()["enabled"]:
                    self.set_persistence(True, profile=target_mode)
                try:
                    self._apply_window_policy()
                except Exception as e:
                    _debug(f"post-switch window-policy apply failed: {e}")
            else:
                unbind_new = [f"hl.unbind({lua_str(rec['combo'])})" for rec in new_records]
                if unbind_new:
                    self._eval_lua("; ".join(unbind_new))
                print("Warning: Failed to apply overlay in Hyprland, rolling back...", file=sys.stderr)
                self.restore(sync_persistence=False)
                if not _rollback and previous_mode not in ("omarchy", target_mode) and previous_mode in self.profiles:
                    if not self.switch_mode(previous_mode, _rollback=True, sync_persistence=sync_persistence):
                        print(f"Warning: Could not re-apply previous mode '{previous_mode}'.", file=sys.stderr)
            return success

    def verify_overlay_bindings(self) -> bool:
        """Verifies whether active profile overlay keybindings are registered in Hyprland."""
        if self.get_state().get("mode", "omarchy") == "omarchy":
            return True
        overlay = self._get_active_overlay()
        if not overlay:
            return False
        live_binds = hypr_ipc.query_binds(timeout=1.5)
        if live_binds is None:
            return False
        descs = {b.get("description") for b in live_binds if isinstance(b, dict) and b.get("description")}
        return all(not item.get("name") or item["name"] in descs for item in overlay)

    def cycle_mode(self, reverse: bool = False) -> str:
        """Cycles to the next mode atomically under engine_lock."""
        with engine_lock():
            curated = ["omarchy", "windows", "mac"]
            modes = [m for m in curated if m in self.profiles] + sorted(m for m in self.profiles if m not in curated) or ["omarchy"]
            current = self.get_state().get("mode", "omarchy")
            step = -1 if reverse else 1
            try:
                next_mode = modes[(modes.index(current) + step) % len(modes)]
            except ValueError:
                next_mode = "windows" if "windows" in self.profiles else modes[0]
            self.switch_mode(next_mode)
            return next_mode
