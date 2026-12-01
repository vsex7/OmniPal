"""Profile/action catalog validation, key-forward specs, regex safety, window classifiers."""

import datetime
from functools import lru_cache
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from engine.omnipal import paths
from engine.omnipal.util import (
    _debug,
    atomic_write_json,
    log_policy_write,
    lua_str,
    normalize_key_name,
    normalize_modifier,
    write_state_json,
)

LUA_DISPATCHERS: Dict[str, str] = {
    "close_window": "hl.dsp.window.close()",
    "toggle_floating": "hl.dsp.window.float({ action = 'toggle' })",
    "workspace_next": "hl.dsp.focus({ workspace = 'm+1' })",
    "workspace_prev": "hl.dsp.focus({ workspace = 'm-1' })",
    "move_window_monitor_left": (
        '((type(o) == "table" and type(o.workspaces) == "table" '
        'and type(o.workspaces.move_window_to_monitor) == "function") '
        'and o.workspaces.move_window_to_monitor("l") '
        'or hl.dsp.window.move({ monitor = "l" }))'
    ),
    "move_window_monitor_right": (
        '((type(o) == "table" and type(o.workspaces) == "table" '
        'and type(o.workspaces.move_window_to_monitor) == "function") '
        'and o.workspaces.move_window_to_monitor("r") '
        'or hl.dsp.window.move({ monitor = "r" }))'
    ),
    "maximize_window": "hl.dsp.window.fullscreen({ mode = 'maximized' })",
    "restore_window": (
        "function() local w = hl.get_active_window() "
        "if w then local is_fs = (w.fullscreen == true or w.fullscreen == 1 or w.fullscreen == 2) "
        "if is_fs then hl.dispatch(hl.dsp.window.fullscreen({ mode = 'maximized' })) "
        "elseif w.floating then "
        "local in_float_ws = false; "
        "if w.tags then for _, tag in ipairs(w.tags) do "
        "local base = string.gsub(tag, '%*$', ''); "
        "if base == 'omarchy-floating-workspace' or base == 'omarchy-mode-floated' then in_float_ws = true; break end "
        "end end; "
        "if in_float_ws then hl.dispatch(hl.dsp.exec_cmd('omni-profile snap restore')) "
        "else hl.dispatch(hl.dsp.window.float({ action = 'toggle' })) end "
        "end end end"
    ),
    "app_switch_next": (
        "function() "
        "hl.dispatch(hl.dsp.window.cycle_next()); "
        "hl.dispatch(hl.dsp.window.bring_to_top()) "
        "end"
    ),
    "app_switch_prev": (
        "function() "
        'hl.dispatch(hl.dsp.window.alter_zorder({ mode = "bottom" })); '
        "hl.dispatch(hl.dsp.window.cycle_next({ next = false })) "
        "end"
    ),
}

FORWARD_ACTION = "forward_shortcut"
TERMINAL_CLASSES = (
    "alacritty", "kitty", "foot", "footclient", "ghostty", "com.mitchellh.ghostty",
    "org.wezfurlong.wezterm", "wezterm", "xterm", "konsole", "org.kde.konsole",
    "gnome-terminal", "org.gnome.terminal", "org.gnome.ptyxis", "tilix", "terminator",
)
APP_TAG_GROUPS: Dict[str, Tuple[str, ...]] = {
    "browser": ("chromium-based-browser", "firefox-based-browser"),
    "editor": (),
}
APP_CLASS_GROUPS: Dict[str, Tuple[str, ...]] = {
    "browser": (
        "chromium", "google-chrome", "brave-browser", "brave-origin",
        "microsoft-edge", "vivaldi-stable", "helium", "firefox", "librewolf",
        "zen", "zen-browser", "floorp", "waterfox", "opera", "qutebrowser",
        "epiphany", "org.gnome.epiphany", "firefox-*", "chrome-*",
    ),
    "editor": (
        "code", "code-oss", "vscodium", "codium", "cursor", "antigravity",
        "windsurf", "zed", "dev.zed.zed", "sublime_text", "obsidian",
        "omawrite", "neovide", "emacs", "gvim", "kate", "gedit",
        "org.gnome.texteditor", "lapce", "helix", "jetbrains-*",
    ),
}
_FORWARD_MOD_RE = re.compile(r"^[A-Za-z]+$")
_FORWARD_KEY_RE = re.compile(r"^[A-Za-z0-9_]{1,24}$")
_PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

# --- App-rule regex safety ---
APP_RULE_REGEX_MAX_LEN = 200
APP_RULE_WINDOW_CLASS_MAX_LEN = 512

_REPEATED_QUANTIFIED_ATOM_RE = re.compile(
    r"(.)(?:[*+]|\{\d+,\d*\})\??\1(?:[*+]|\{\d+,\d*\})\??"
)


def _has_quantified_group(skeleton: str) -> bool:
    """True if a group-closing `)` is directly followed by `*`, `+`, or `{`."""
    i = skeleton.find(")")
    while i != -1:
        j = i + 1
        if j < len(skeleton) and skeleton[j] in "*+{":
            return True
        i = skeleton.find(")", j)
    return False


def _strip_regex_literals(pattern: str) -> str:
    """Replaces escaped tokens and [...] classes with distinct private-use placeholders so
    literal-vs-metachar distinction stays intact while distinct classes don't false-match."""
    out = []
    esc_map: Dict[str, str] = {}
    cls_map: Dict[str, str] = {}
    i, n = 0, len(pattern)
    while i < n:
        c = pattern[i]
        if c == "\\":
            tok = pattern[i : i + 2]
            if tok not in esc_map:
                esc_map[tok] = chr(0xF000 + (len(esc_map) % 0x800))
            out.append(esc_map[tok])
            i += 2
            continue
        if c == "[":
            j = i + 1
            if j < n and pattern[j] == "^":
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                if pattern[j] == "\\":
                    j += 1
                j += 1
            end = j + 1 if j < n else n
            tok = pattern[i:end]
            if tok not in cls_map:
                cls_map[tok] = chr(0xE000 + (len(cls_map) % 0x800))
            out.append(cls_map[tok])
            i = end
            continue
        out.append(c)
        i += 1
    return "".join(out)


def validate_app_rule_pattern(pattern: str) -> None:
    """Reject regex-typed app-rule patterns that are invalid, too long, or prone to ReDoS."""
    if not isinstance(pattern, str):
        raise ValueError("规则类名必须是字符串")
    if len(pattern) > APP_RULE_REGEX_MAX_LEN:
        raise ValueError(
            f"正则过长（{len(pattern)} 字符，上限 {APP_RULE_REGEX_MAX_LEN}），请缩短"
        )
    try:
        re.compile(pattern)
    except re.error as e:
        raise ValueError(f"正则非法: {e}")
    skeleton = _strip_regex_literals(pattern)
    if _has_quantified_group(skeleton):
        raise ValueError(
            "正则中分组后面不能直接跟量词（*、+、{…}），可能导致匹配卡死，已拒绝；"
            "可选分组请用 (…) ? 形式"
        )
    if _REPEATED_QUANTIFIED_ATOM_RE.search(skeleton):
        raise ValueError("正则包含重复或连续区间量词（如 a*a* / .*?.*? / a{1,20}a{1,20}），匹配可能卡死，已拒绝")


@lru_cache(maxsize=256)
def compile_app_rule_regex(pattern: str) -> re.Pattern:
    """Compiled regex cache for app-rule matching (case-insensitive)."""
    return re.compile(pattern, re.IGNORECASE)


def parse_forward(spec: str):
    """'CTRL SHIFT T' -> (['CTRL','SHIFT'], 'T'). Raises ValueError on bad input."""
    parts = str(spec or "").replace("+", " ").split()
    if not parts:
        raise ValueError("empty forward shortcut")
    *mods, key = parts
    mods = [normalize_modifier(m) for m in mods]
    for m in mods:
        if not _FORWARD_MOD_RE.match(m):
            raise ValueError(f"bad modifier: {m!r}")
    if not _FORWARD_KEY_RE.match(key):
        raise ValueError(f"bad key: {key!r}")
    return mods, (key.upper() if len(key) == 1 else key)


def load_terminal_patterns() -> List[str]:
    """Built-in terminals plus ~/.config/omnipal/terminals.json (list of classes; trailing '*' = prefix)."""
    pats = list(TERMINAL_CLASSES)
    try:
        path = paths.app_rules_file_path().parent / "terminals.json"
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            for x in raw if isinstance(raw, list) else []:
                if isinstance(x, str) and x.strip():
                    pats.append(x.strip().lower())
    except (OSError, ValueError) as e:
        print(f"Warning: Failed to read terminals.json: {e}", file=sys.stderr)
    return list(dict.fromkeys(pats))


def is_terminal_class(window_class: str, patterns: Optional[List[str]] = None) -> bool:
    wc = (window_class or "").strip().lower()
    if not wc:
        return False
    for p in (patterns if patterns is not None else load_terminal_patterns()):
        if (p.endswith("*") and wc.startswith(p[:-1])) or wc == p:
            return True
    return False


def resolve_app_matchers(when_apps: List[str]) -> Tuple[List[str], List[str], List[str]]:
    """Expands group names ('browser'/'editor') and class patterns into (tags, exact_classes, prefix_classes)."""
    tags: List[str] = []
    exact: List[str] = []
    prefix: List[str] = []
    for raw in when_apps:
        item = str(raw or "").strip().lower()
        if not item:
            continue
        if item in APP_CLASS_GROUPS:
            tags.extend(APP_TAG_GROUPS.get(item, ()))
            for pat in APP_CLASS_GROUPS[item]:
                if pat.endswith("*"):
                    prefix.append(pat[:-1])
                else:
                    exact.append(pat)
        elif item.endswith("*"):
            prefix.append(item[:-1])
        else:
            exact.append(item)
    return (
        list(dict.fromkeys(tags)),
        list(dict.fromkeys(exact)),
        list(dict.fromkeys(p for p in prefix if p)),
    )


def forward_lua(
    mods: List[str],
    key: str,
    patterns: List[str],
    when_apps: Optional[List[str]] = None,
    fallback_lua: Optional[str] = None,
) -> str:
    """Pure-Lua forward: optional app scoping/fallback, plus Omarchy terminal tag & class SHIFT adjustment."""
    exact = ", ".join(f"[{lua_str(p)}] = true" for p in patterns if not p.endswith("*"))
    prefix = ", ".join(lua_str(p[:-1]) for p in patterns if p.endswith("*"))
    term_mods = mods + ["SHIFT"] if "CTRL" in mods and "SHIFT" not in mods else mods
    match_lua = ""
    if when_apps:
        app_tags, app_exact, app_prefix = resolve_app_matchers(when_apps)
        tag_tbl = ", ".join(f"[{lua_str(t)}] = true" for t in app_tags)
        cls_tbl = ", ".join(f"[{lua_str(c)}] = true" for c in app_exact)
        pfx_tbl = ", ".join(lua_str(p) for p in app_prefix)
        fb_stmt = f"{fallback_lua}; " if fallback_lua else ""
        match_lua = (
            "local matched = false; "
            f"local app_tags = {{ {tag_tbl} }}; "
            "if w and w.tags then for _, tag in ipairs(w.tags) do "
            "if app_tags[string.lower(string.gsub(tag, '%*$', ''))] then matched = true; break end "
            "end end; "
            "if not matched then "
            "local ac = string.lower((w and w.class) or ''); "
            f"matched = ({{ {cls_tbl} }})[ac] or false; "
            f"if not matched then for _, p in ipairs({{ {pfx_tbl} }}) do if ac:sub(1, #p) == p then matched = true; break end end end "
            "end; "
            f"if not matched then {fb_stmt}return end; "
        )
    return (
        "function() local w = hl.get_active_window(); "
        f"{match_lua}"
        "local t = false; "
        "if w and w.tags then for _, tag in ipairs(w.tags) do "
        "if string.gsub(tag, '%*$', '') == 'terminal' then t = true break end end end; "
        "if not t then "
        "local c = string.lower((w and w.class) or ''); "
        f"t = ({{ {exact} }})[c] or false; "
        f"if not t then for _, p in ipairs({{ {prefix} }}) do if c:sub(1, #p) == p then t = true break end end end "
        "end; "
        f"local m = t and {lua_str(' '.join(term_mods))} or {lua_str(' '.join(mods))}; "
        f"local k = {lua_str(key)}; "
        "if hl.dsp and hl.dsp.send_key_state and hl.timer then "
        "hl.dispatch(hl.dsp.send_key_state({ mods = m, key = k, state = 'down' })); "
        "hl.timer(function() hl.dispatch(hl.dsp.send_key_state({ mods = m, key = k, state = 'up' })) end, { timeout = 50, type = 'oneshot' }) "
        "else "
        "hl.dispatch(hl.dsp.send_shortcut({ mods = m, key = k })) "
        "end end"
    )


def forward_for_class(spec: str, window_class: str, tags: Optional[List[str]] = None):
    """Terminals keep Ctrl+W / Ctrl+C for the shell, so they get Ctrl+Shift instead."""
    mods, key = parse_forward(spec)
    is_term = False
    if tags:
        is_term = any(str(t).rstrip("*") == "terminal" for t in tags)
    if not is_term and is_terminal_class(window_class):
        is_term = True
    if is_term and "CTRL" in mods and "SHIFT" not in mods:
        mods = mods + ["SHIFT"]
    return mods, key


RETIRED_MODES = ("kde",)
MIGRATION_FALLBACK_MODE = "windows"

VALID_WINDOW_POLICIES = {"tiled", "floating", "scrolling", "follow-profile"}
WINDOW_POLICY_ALIASES = {
    "tile": "tiled",
    "tiled": "tiled",
    "平铺": "tiled",
    "float": "floating",
    "floating": "floating",
    "浮动": "floating",
    "scroll": "scrolling",
    "scrolling": "scrolling",
    "滚动": "scrolling",
    "follow": "follow-profile",
    "follow-profile": "follow-profile",
    "follow_profile": "follow-profile",
    "跟随": "follow-profile",
    "跟随模式": "follow-profile",
}


def normalize_window_policy(policy: Optional[str]) -> Optional[str]:
    if not policy:
        return None
    return WINDOW_POLICY_ALIASES.get(str(policy).lower().strip())


FLOATING_SIZE_PRESETS: Dict[str, Dict[str, Any]] = {
    "native": {"w": 0.64, "h": 0.68, "cap_w": 1100, "cap_h": 760, "min_w": 0, "min_h": 0},
    "golden": {"w": 0.618, "h": 0.70, "cap_w": 0, "cap_h": 0, "min_w": 800, "min_h": 550},
    "silver": {"w": 0.70, "h": 0.78, "cap_w": 0, "cap_h": 0, "min_w": 860, "min_h": 600},
    "area-golden": {"w": 0.75, "h": 0.82, "cap_w": 0, "cap_h": 0, "min_w": 920, "min_h": 640},
}

FLOATING_SIZE_ALIASES: Dict[str, str] = {
    "native": "native",
    "default": "native",
    "omarchy": "native",
    "原生": "native",
    "原生默认": "native",
    "golden": "golden",
    "0.618": "golden",
    "黄金": "golden",
    "边长黄金比": "golden",
    "silver": "silver",
    "0.70": "silver",
    "白银": "silver",
    "白银甜点比": "silver",
    "area-golden": "area-golden",
    "area_golden": "area-golden",
    "areagolden": "area-golden",
    "0.75": "area-golden",
    "面积黄金比": "area-golden",
}


def normalize_floating_size(preset: Optional[str]) -> Optional[str]:
    if not preset:
        return None
    return FLOATING_SIZE_ALIASES.get(str(preset).lower().strip())


OWN_SIZE_CLASSES = (
    "scrcpy", "mpv", "imv", "vlc", "org.gnome.loupe", "feh",
    "monologue", "omacut", "signed", "disktree",
)

DIALOG_KEYWORDS = (
    "polkit",
    "pinentry",
    "portal",
    "calc",
    "about",
    "dialog",
    "prompt",
    "steam_app_",
    "wlogout",
    "rofi",
    "signed",
    "monologue",
)


def is_pip_window(cls_name: str = "", title: str = "") -> bool:
    """Checks if a window is Picture-in-Picture based on class or title."""
    c = str(cls_name or "").lower()
    t = str(title or "").lower()
    if any(p in t for p in ("picture-in-picture", "picture in picture")):
        return True
    if any(p in c for p in ("picture-in-picture", "picture in picture")):
        return True
    parts = re.split(r"[-_.\s]+", c)
    return "pip" in parts or c == "pip"


def is_scratchpad_workspace(ws_name: str = "", ws_id: Optional[Union[int, str]] = None) -> bool:
    """Checks if workspace is a scratchpad / special workspace (starts with 'special:' or id < 0)."""
    name = str(ws_name or "").strip()
    if name.startswith("special"):
        return True
    if ws_id is not None:
        try:
            if int(ws_id) < 0:
                return True
        except (ValueError, TypeError):
            pass
    if name.startswith("-"):
        try:
            if int(name) < 0:
                return True
        except (ValueError, TypeError):
            pass
    return False


def is_dialog_window(cls_name: str = "", title: str = "") -> bool:
    """Checks if a window is a dialog, prompt, or popup based on class or title."""
    c = str(cls_name or "").lower()
    t = str(title or "").lower()
    parts_c = re.split(r"[-_.\s]+", c)
    parts_t = re.split(r"[-_.\s]+", t)
    for k in DIALOG_KEYWORDS:
        if k == "calc":
            if "calc" in parts_c or "calc" in parts_t:
                return True
            if "calculator" in c or "calculator" in t or "galculator" in c or "galculator" in t:
                return True
            continue
        if len(k) <= 4:
            if k in parts_c or k in parts_t:
                return True
        elif k in c or k in t:
            return True
    return False


def is_micro_window(size: Optional[Union[List[int], Tuple[int, ...]]]) -> bool:
    """Checks if window size is unusually small (micro-window / tooltip / transient element)."""
    if not size or len(size) < 2:
        return False
    try:
        w, h = int(size[0]), int(size[1])
        return 0 < w < 300 or 0 < h < 200
    except (ValueError, TypeError):
        return False


def is_special_window(
    cls_name: str = "",
    title: str = "",
    ws_name: str = "",
    ws_id: Optional[Union[int, str]] = None,
    size: Optional[Union[List[int], Tuple[int, ...]]] = None,
) -> Tuple[bool, bool]:
    """Returns (skip_cascade, is_dialog) for special/dialog windows."""
    if is_pip_window(cls_name, title):
        return True, False
    if is_scratchpad_workspace(ws_name, ws_id):
        return True, False
    if is_micro_window(size):
        return True, False
    if is_dialog_window(cls_name, title):
        return False, True
    return False, False


def load_fixed_bindings(root_dir: Path) -> List[Dict[str, Any]]:
    """Mode-independent OmniPal entry points (schema/fixed_bindings.json), injected in every mode."""
    try:
        data = json.loads((Path(root_dir) / "schema" / "fixed_bindings.json").read_text(encoding="utf-8"))
        return [b for b in data.get("bindings", []) if b.get("action") and b.get("key")]
    except (OSError, ValueError) as e:
        _debug(f"Failed to load fixed_bindings.json: {e}")
        return []


# ---------- Shared combo normalization & SSOT schema/profile validation ----------

def combo_key(mod: str, key: str) -> str:
    """Normalized combo key: modifiers aliased (WIN/MOD4/LOGO/META->SUPER, CONTROL->CTRL, OPT/OPTION->ALT),
    upper-cased, sorted, and joined with the normalized upper-cased key name via `+`."""
    raw_mods = [normalize_modifier(m) for m in str(mod or "").replace("+", " ").split() if m.strip()]
    mods = sorted(set(raw_mods))
    return "+".join(mods + [normalize_key_name(key)])


def combo_str_key(combo: str) -> str:
    """Normalizes a formatted combo string like 'SUPER + ALT + I' into combo_key()."""
    parts = [p.strip() for p in str(combo or "").split("+") if p.strip()]
    if not parts:
        return ""
    return combo_key(" ".join(parts[:-1]), parts[-1])


class ProtectedReason(str):
    """String subclass holding protected combo reason and exempt actions."""
    allowed_actions: set

    def __new__(cls, reason: str, allowed_actions=None):
        instance = super().__new__(cls, reason)
        instance.allowed_actions = set(allowed_actions or [])
        return instance


def load_protected_combos(root_dir) -> dict:
    """combo_key -> ProtectedReason, from schema/protected_bindings.json."""
    protected_file = Path(root_dir) / "schema" / "protected_bindings.json"
    protected = json.loads(protected_file.read_text(encoding="utf-8")).get("bindings", [])
    combos = {}
    for b in protected:
        if not isinstance(b.get("mod"), str) or not isinstance(b.get("key"), str):
            raise ValueError(f"protected_bindings.json entry has non-str mod/key: {b!r}")
        combos[combo_key(b["mod"], b["key"])] = ProtectedReason(
            b.get("reason", ""),
            b.get("allowed_actions", []),
        )
    return combos


def find_protected_violations(root_dir, profiles: dict) -> list:
    """Scan loaded profiles ({profile_id: profile_dict}) for protected system combo overrides."""
    try:
        combos = load_protected_combos(root_dir)
    except Exception:
        return []
    out = []
    for p_id, p_data in (profiles or {}).items():
        for b in (p_data or {}).get("bindings", []):
            if not isinstance(b, dict):
                continue
            ck = combo_key(b.get("mod", ""), b.get("key", ""))
            if ck in combos:
                entry = combos[ck]
                allowed = getattr(entry, "allowed_actions", set())
                if b.get("action") in allowed:
                    continue
                out.append((p_id, b.get("mod", ""), b.get("key", ""), str(entry)))
    return out


_VALIDATION_EXPORTS = frozenset({
    "SHARED_PLUGIN_FILES",
    "check_plugin_shared_files",
    "validate_fixed_bindings",
    "validate_profile_file",
    "validate_protected_bindings",
    "validate_repo_consistency",
    "validate_snap_layouts",
})


def __getattr__(name: str) -> Any:
    if name in _VALIDATION_EXPORTS:
        from engine.omnipal import validation
        return getattr(validation, name)
    raise AttributeError(f"module 'engine.omnipal.profiles' has no attribute {name!r}")


def load_persistence_status() -> Dict[str, Any]:
    """Reads persistence.json; missing -> enabled=True, corrupt/non-object -> warns and enabled=False."""
    path = paths.persistence_file_path()
    status: Dict[str, Any] = {
        "enabled": True, "profile": None, "window_policy": None,
        "floating_size": None, "titlebars": None, "path": str(path), "updated_at": None,
    }
    if not path.exists():
        return status
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"Warning: Corrupt or unreadable persistence file {path}: {e}", file=sys.stderr)
        status["enabled"] = False
        return status
    if not isinstance(data, dict):
        print(f"Warning: Invalid persistence file {path} (expected JSON object)", file=sys.stderr)
        status["enabled"] = False
        return status
    enabled = data.get("enabled", True) is not False
    status["enabled"] = enabled
    status["profile"] = data.get("profile") if enabled else None
    status["window_policy"] = normalize_window_policy(data.get("window_policy")) if enabled else None
    status["floating_size"] = normalize_floating_size(data.get("floating_size")) if enabled else None
    tb = data.get("titlebars")
    status["titlebars"] = tb if enabled and isinstance(tb, bool) else None
    status["updated_at"] = data.get("updated_at")
    return status


def save_persistence_config(
    profiles: Dict[str, Dict[str, Any]],
    enabled: bool,
    profile: Optional[str],
    window_policy: Optional[str],
    titlebars: Optional[bool],
    state_mode: Optional[str],
    fallback_policy: str,
    source: str,
    floating_size: Optional[str] = None,
) -> bool:
    """Writes persistence.json atomically (caller must hold engine_lock)."""
    path = paths.persistence_file_path()
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    if not enabled:
        data = {
            "enabled": False, "profile": None, "window_policy": None,
            "floating_size": None, "titlebars": None, "updated_at": now_iso,
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            return atomic_write_json(path, data)
        except (OSError, ValueError, TypeError) as e:
            print(f"Warning: Failed to write disabled persistence config {path}: {e}", file=sys.stderr)
            return False

    cur = load_persistence_status()
    target_profile = (profile or state_mode or cur.get("profile") or "windows").lower().strip()
    if target_profile not in profiles:
        print(f"Error: Unknown profile '{target_profile}' for persistence. Available profiles: {', '.join(sorted(profiles))}", file=sys.stderr)
        return False

    raw_policy = window_policy or cur.get("window_policy") or fallback_policy or "follow-profile"
    target_policy = normalize_window_policy(raw_policy) or "follow-profile"
    old_policy = cur.get("window_policy")
    if window_policy or old_policy != target_policy:
        log_policy_write("persistence.json", old_policy, target_policy, source if window_policy else f"{source} (implicit)")

    target_fsize = normalize_floating_size(floating_size or cur.get("floating_size")) or "native"

    tb = titlebars if titlebars is not None else cur.get("titlebars")
    if tb is not None and not isinstance(tb, bool):
        tb = str(tb).lower() in ("true", "1", "on", "yes")

    data = {
        "enabled": True, "profile": target_profile, "window_policy": target_policy,
        "floating_size": target_fsize, "titlebars": tb, "updated_at": now_iso,
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        print(f"Warning: Failed to create config dir {path.parent}: {e}", file=sys.stderr)
        return False
    return atomic_write_json(path, data)


def migrate_retired_mode_files(profiles: Dict[str, Dict[str, Any]]) -> Tuple[List[str], bool]:
    """Migrates retired built-in modes (e.g. kde) across state, persistence, and app rules."""
    fb = MIGRATION_FALLBACK_MODE
    logs, state_changed = [], False

    def _read(path: Path) -> Optional[Dict[str, Any]]:
        try:
            d = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
            return d if isinstance(d, dict) else None
        except (OSError, ValueError):
            return None

    sf = paths.STATE_FILE
    if (data := _read(sf)) is not None:
        auto, old = data.get("auto"), data.get("mode")
        old_ret = auto.get("return_to") if isinstance(auto, dict) else None
        retired = next((m for m in (old, auto.get("mode") if isinstance(auto, dict) else None, old_ret) if m in RETIRED_MODES), None)
        if retired:
            if isinstance(auto, dict) and auto.get("mode") in RETIRED_MODES:
                data.pop("auto", None)
            elif old_ret in RETIRED_MODES:
                auto["return_to"] = fb
            if old in RETIRED_MODES:
                prof = profiles.get(fb, {})
                data.update({"mode": fb, "name": prof.get("name", fb), "display": prof.get("display", {})})
                data.pop("auto", None)
            if write_state_json(sf, data):
                state_changed = True
                logs.append(f"{sf}: retired mode '{retired}' -> '{fb}'")

    pf = paths.persistence_file_path()
    if (pdata := _read(pf)) is not None and pdata.get("profile") in RETIRED_MODES:
        old_p, pdata["profile"] = pdata["profile"], fb
        if atomic_write_json(pf, pdata):
            logs.append(f"{pf}: retired profile '{old_p}' -> '{fb}'")

    rf = paths.app_rules_file_path()
    if (rdata := _read(rf)) is not None:
        rules_in = rdata.get("rules", []) if isinstance(rdata.get("rules"), list) else []
        kept = [r for r in rules_in if not (isinstance(r, dict) and r.get("mode") in RETIRED_MODES)]
        dm_old, dropped = rdata.get("default_mode"), len(rules_in) - len(kept)
        if dm_old in RETIRED_MODES:
            rdata["default_mode"] = fb
        if dropped or dm_old in RETIRED_MODES:
            rdata["rules"] = kept
            if atomic_write_json(rf, rdata):
                logs.append(f"{rf}: dropped {dropped} retired rule(s)" + (f", default_mode '{dm_old}' -> '{fb}'" if dm_old in RETIRED_MODES else ""))
    return logs, state_changed


def load_app_rules_dict(profiles: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Loads app_rules.json, filtering invalid or ReDoS-unsafe regex rules."""
    data: Dict[str, Any] = {"enabled": True, "default_mode": None, "rules": []}
    path = paths.app_rules_file_path()
    if not path.exists():
        return data
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            data["enabled"] = bool(raw.get("enabled", True))
            dm = raw.get("default_mode")
            data["default_mode"] = dm if dm in profiles else None
            rules = []
            for r in raw.get("rules", []):
                if not (isinstance(r, dict) and r.get("class") and r.get("mode")):
                    continue
                if r.get("match") == "regex":
                    try:
                        validate_app_rule_pattern(r["class"])
                    except ValueError as e:
                        _debug(f"skipping app rule with unsafe regex {r.get('class')!r}: {e}")
                        continue
                rules.append(r)
            data["rules"] = rules
    except (OSError, ValueError) as e:
        print(f"Warning: Failed to read app rules {path}: {e}", file=sys.stderr)
    return data


def invalid_app_rules_file() -> List[Dict[str, str]]:
    """Rules in app_rules.json skipped for unsafe regex; reported by doctor()."""
    out: List[Dict[str, str]] = []
    try:
        raw = json.loads(paths.app_rules_file_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    if not isinstance(raw, dict):
        return out
    for r in raw.get("rules", []):
        if isinstance(r, dict) and r.get("match") == "regex":
            try:
                validate_app_rule_pattern(r.get("class"))
            except ValueError as e:
                out.append({"class": str(r.get("class")), "reason": str(e)})
    return out


def validate_app_rules_dict(profiles: Dict[str, Dict[str, Any]], data: Dict[str, Any]) -> None:
    """Validates app_rules schema before saving."""
    for r in data.get("rules", []):
        if r.get("mode") not in profiles:
            raise ValueError(f"Unknown mode '{r.get('mode')}' in rule for '{r.get('class')}'")
        if r.get("match", "exact") not in ("exact", "prefix", "regex"):
            raise ValueError(f"Invalid match type '{r.get('match')}'")
        if r.get("match") == "regex":
            validate_app_rule_pattern(r["class"])
    dm = data.get("default_mode")
    if dm is not None and dm not in profiles:
        raise ValueError(f"Unknown default mode '{dm}'")


def match_app_rule_dict(window_class: str, rules: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """First enabled rule whose class matches wins (case-insensitive, cached regex)."""
    if not rules.get("enabled", True) or not window_class:
        return None
    wc = window_class.strip().lower()
    subject = window_class[:APP_RULE_WINDOW_CLASS_MAX_LEN]
    for r in rules.get("rules", []):
        if not r.get("enabled", True):
            continue
        pat = str(r["class"]).strip()
        kind = r.get("match", "exact")
        try:
            if (
                (kind == "exact" and wc == pat.lower())
                or (kind == "prefix" and wc.startswith(pat.lower()))
                or (kind == "regex" and compile_app_rule_regex(pat).search(subject))
            ):
                return r
        except Exception as e:
            _debug(e)
    return None


def load_catalog_data(
    schema_file: Path, profiles_dir: Path, user_profiles_dir: Path
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Loads actions schema and built-in/user profile JSON files."""
    if not schema_file.exists():
        raise FileNotFoundError(f"Missing action schema: {schema_file}")
    actions = {
        a["id"]: a
        for a in json.loads(schema_file.read_text(encoding="utf-8")).get("actions", [])
    }
    profiles: Dict[str, Dict[str, Any]] = {}
    for source, p_dir in (("project", profiles_dir), ("user", user_profiles_dir)):
        if not p_dir.exists():
            continue
        for p_file in sorted(p_dir.glob("*.json")):
            try:
                p_data = json.loads(p_file.read_text(encoding="utf-8"))
                p_id = p_data.get("id") if source == "user" else p_data["id"]
                if not p_id:
                    continue
                p_data["_source"] = source
                p_data["_file"] = str(p_file)
                p_data["_override"] = (source == "user") and (p_id in profiles)
                profiles[p_id] = p_data
            except (OSError, ValueError, KeyError) as e:
                print(f"Warning: Failed to load {source} profile {p_file.name}: {e}", file=sys.stderr)
    return actions, profiles


def filter_profile_bindings(
    root_dir: Path,
    profile_id: str,
    bindings: List[Dict[str, Any]],
    fixed_bindings: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Removes fixed entry combos and protected system combos from profile bindings."""
    fixed = {combo_key(b.get("mod", ""), b["key"]) for b in fixed_bindings}
    non_fixed = [b for b in bindings if combo_key(b.get("mod", ""), b.get("key", "")) not in fixed]
    try:
        combos = load_protected_combos(root_dir)
    except Exception as e:
        print(f"Warning: protected_bindings.json 读取失败（{e}），受保护键位过滤已停用", file=sys.stderr)
        return non_fixed
    if not combos:
        return non_fixed
    kept = []
    for b in non_fixed:
        ck = combo_key(b.get("mod", ""), b.get("key", ""))
        if ck in combos:
            entry = combos[ck]
            if b.get("action") in getattr(entry, "allowed_actions", set()):
                kept.append(b)
            else:
                print(
                    f"Warning: skipping protected system key {b.get('mod', '')} {b.get('key', '')} "
                    f"({entry}) from profile '{profile_id}'; it will not be installed",
                    file=sys.stderr,
                )
        else:
            kept.append(b)
    return kept
