"""OmniPal core runtime engine package."""

from engine.omnipal.version import __version__, VERSION

from engine.omnipal import paths as _paths
from engine.omnipal import util as _util
from engine.omnipal import hypr_ipc as _hypr_ipc
from engine.omnipal import profiles as _profiles
from engine.omnipal import app_rules as _app_rules
from engine.omnipal import snap as _snap
from engine.omnipal import validation as _validation
from engine.omnipal import window_ops as _window_ops
from engine.omnipal import diagnostics as _diagnostics
from engine.omnipal import core as _core
from engine.omnipal import daemon as _daemon

_SUBMODS = {
    "paths": _paths,
    "util": _util,
    "hypr_ipc": _hypr_ipc,
    "profiles": _profiles,
    "app_rules": _app_rules,
    "snap": _snap,
    "validation": _validation,
    "window_ops": _window_ops,
    "diagnostics": _diagnostics,
    "core": _core,
    "daemon": _daemon,
}

_NAME2MOD = {
    "VERSION": "version",
    "__version__": "version",
    "APPLIED_WINDOW_MODE_FILE": "paths",
    "APP_RULE_STATE_FILE": "paths",
    "BASELINE_FILE": "paths",
    "LOCK_FILE": "paths",
    "OVERLAY_FILE": "paths",
    "PID_FILE": "paths",
    "RUN_DIR": "paths",
    "SNAP_FILE": "paths",
    "SNAP_HISTORY_FILE": "paths",
    "SNAP_LAYOUTS_FILE": "paths",
    "STATE_FILE": "paths",
    "WORKSPACE_LAYOUTS_LEDGER_FILE": "paths",
    "_resolve_run_dir": "paths",
    "app_rules_file_path": "paths",
    "persistence_file_path": "paths",
    "policy_audit_log_path": "paths",
    "workspace_layouts_ledger_file_path": "paths",
    "resolve_config_dir": "paths",
    "resolve_user_profiles_dir": "paths",
    "KEY_ALIASES": "util",
    "LUA_RESTORE_BASELINE": "util",
    "MOD_ALIASES": "util",
    "_FLAG_OPTS": "util",
    "_KEEP": "util",
    "_MODMASK": "util",
    "_MODMASK_NAMES": "util",
    "_debug": "util",
    "_escape_lua_string": "util",
    "_lock_local": "util",
    "_policy_caller": "util",
    "_sig_combo": "util",
    "atomic_write_json": "util",
    "bind_key_name": "util",
    "bind_signature": "util",
    "combo_signature": "util",
    "compositor_mutation_disabled": "util",
    "engine_lock": "util",
    "find_duplicate_binds": "util",
    "format_combo": "util",
    "log_policy_write": "util",
    "lua_str": "util",
    "normalize_key_name": "util",
    "normalize_modifier": "util",
    "notify_user": "util",
    "spawn_background": "util",
    "write_state_json": "util",
    "_dedupe_binds_lua": "hypr_ipc",
    "_ensure_hyprland_instance": "hypr_ipc",
    "_native_stash_lua": "hypr_ipc",
    "_native_unstash_lua": "hypr_ipc",
    "build_dynamic_restore_lua": "hypr_ipc",
    "capture_baseline_bindings": "hypr_ipc",
    "derive_hyprland_instance_signature": "hypr_ipc",
    "eval_lua": "hypr_ipc",
    "eval_lua_strict": "hypr_ipc",
    "find_socket2_path": "hypr_ipc",
    "hypr_dispatch": "hypr_ipc",
    "hyprctl_json": "hypr_ipc",
    "hyprland_socket_ready": "hypr_ipc",
    "live_bind_details": "hypr_ipc",
    "normalize_window_address": "hypr_ipc",
    "query_active_window": "hypr_ipc",
    "query_active_workspace": "hypr_ipc",
    "query_binds": "hypr_ipc",
    "query_clients": "hypr_ipc",
    "query_cursor_pos": "hypr_ipc",
    "query_monitors": "hypr_ipc",
    "query_option": "hypr_ipc",
    "query_plugins": "hypr_ipc",
    "query_workspaces": "hypr_ipc",
    "reload_config_only": "hypr_ipc",
    "reload_hyprland": "hypr_ipc",
    "run_hyprctl": "hypr_ipc",
    "APP_CLASS_GROUPS": "profiles",
    "APP_RULE_WINDOW_CLASS_MAX_LEN": "profiles",
    "APP_TAG_GROUPS": "profiles",
    "DIALOG_KEYWORDS": "profiles",
    "FLOATING_SIZE_PRESETS": "profiles",
    "FORWARD_ACTION": "profiles",
    "LUA_DISPATCHERS": "profiles",
    "MIGRATION_FALLBACK_MODE": "profiles",
    "OWN_SIZE_CLASSES": "profiles",
    "RETIRED_MODES": "profiles",
    "SHARED_PLUGIN_FILES": "validation",
    "TERMINAL_CLASSES": "profiles",
    "VALID_WINDOW_POLICIES": "profiles",
    "WINDOW_POLICY_ALIASES": "profiles",
    "_FORWARD_KEY_RE": "profiles",
    "_FORWARD_MOD_RE": "profiles",
    "check_plugin_shared_files": "validation",
    "combo_key": "profiles",
    "combo_str_key": "profiles",
    "compile_app_rule_regex": "profiles",
    "find_protected_violations": "profiles",
    "forward_for_class": "profiles",
    "forward_lua": "profiles",
    "is_dialog_window": "profiles",
    "is_micro_window": "profiles",
    "is_pip_window": "profiles",
    "is_scratchpad_workspace": "profiles",
    "is_special_window": "profiles",
    "is_terminal_class": "profiles",
    "load_fixed_bindings": "profiles",
    "load_protected_combos": "profiles",
    "normalize_floating_size": "profiles",
    "load_terminal_patterns": "profiles",
    "normalize_window_policy": "profiles",
    "parse_forward": "profiles",
    "resolve_app_matchers": "profiles",
    "validate_app_rule_pattern": "profiles",
    "validate_fixed_bindings": "validation",
    "validate_profile_file": "validation",
    "validate_protected_bindings": "validation",
    "validate_repo_consistency": "validation",
    "validate_snap_layouts": "validation",
    "SNAP_HISTORY_MAX_DEPTH": "snap",
    "SNAP_HISTORY_MAX_WINDOWS": "snap",
    "SnapMixin": "snap",
    "AppRulesMixin": "app_rules",
    "WindowOpsMixin": "window_ops",
    "_is_valid_workspace_id": "window_ops",
    "_sanitize_saved_workspace_layouts": "window_ops",
    "_validated_workspace_layout": "window_ops",
    "DiagnosticsMixin": "diagnostics",
    "OmniPalEngine": "core",
    "_CODE_KEY_NAMES": "core",
    "_watch_hyprland_socket2": "daemon",
    "resolve_reapply_mode": "daemon",
    "restore_persisted_profile": "daemon",
    "run_daemon": "daemon",
    "wait_for_hyprland": "daemon",
}


def __getattr__(name):
    try:
        return getattr(_SUBMODS[_NAME2MOD[name]], name)
    except KeyError:
        raise AttributeError(f"module 'engine.omnipal' has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | set(_NAME2MOD) | {"__version__", "VERSION"})


__all__ = sorted(set(_NAME2MOD) | {"__version__", "VERSION"})
