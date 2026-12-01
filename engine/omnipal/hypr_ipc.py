"""Hyprland IPC helpers: socket discovery, centralized hyprctl execution, stash/unstash Lua."""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from engine.omnipal.util import (
    _FLAG_OPTS,
    _debug,
    _sig_combo,
    bind_key_name,
    bind_signature,
    combo_signature,
    compositor_mutation_disabled,
    find_duplicate_binds,
    format_combo,
    lua_str,
)

_HYPR_ADDR_RE = re.compile(r"^(?:address:)?(0x[0-9a-fA-F]+)$")


def normalize_window_address(address: Any, allow_prefix: bool = True) -> Optional[str]:
    """Validates a Hyprland hex window address and returns the bare `0x...` form, or None."""
    if not isinstance(address, str) and address is not None:
        address = str(address)
    if not address:
        return None
    s = address.strip()
    if allow_prefix:
        m = _HYPR_ADDR_RE.match(s)
    else:
        m = re.match(r"^(0x[0-9a-fA-F]+)$", s)
    return m.group(1) if m else None


def find_socket2_path() -> Optional[Path]:
    """Dynamically resolves Hyprland socket2 path without assuming fixed instance signature."""
    xdg_runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    his = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    if his:
        sock = xdg_runtime / "hypr" / his / ".socket2.sock"
        if sock.exists():
            return sock

    hypr_dir = xdg_runtime / "hypr"
    if hypr_dir.is_dir():
        sockets = list(hypr_dir.glob("*/.socket2.sock"))
        if sockets:
            sockets.sort(key=lambda s: s.stat().st_mtime, reverse=True)
            res_sock = sockets[0]
            if res_sock.parent and res_sock.parent.name:
                os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = res_sock.parent.name
            return res_sock
    return None


def derive_hyprland_instance_signature() -> Optional[str]:
    """Derives the Hyprland instance signature from $XDG_RUNTIME_DIR/hypr/<sig>/."""
    xdg_runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    hypr_dir = xdg_runtime / "hypr"
    if not hypr_dir.is_dir():
        return None
    candidates = []
    try:
        for d in hypr_dir.iterdir():
            if not d.is_dir():
                continue
            mtimes = []
            for sk in (d / ".socket.sock", d / ".socket2.sock"):
                try:
                    if sk.exists():
                        mtimes.append(sk.stat().st_mtime)
                except OSError:
                    pass
            if mtimes:
                candidates.append((max(mtimes), d.name))
    except OSError:
        return None
    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][1]


def _ensure_hyprland_instance() -> Optional[str]:
    """Ensures HYPRLAND_INSTANCE_SIGNATURE is populated in os.environ before hyprctl calls."""
    cur = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    if cur:
        xdg_runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
        inst = xdg_runtime / "hypr" / cur
        if not (xdg_runtime / "hypr").is_dir() or inst.is_dir():
            return cur
    sig = derive_hyprland_instance_signature()
    if sig:
        if sig != cur:
            print(
                f"ℹ️ Derived HYPRLAND_INSTANCE_SIGNATURE={sig} from runtime dir",
                file=sys.stderr,
                flush=True,
            )
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = sig
        return sig
    return cur or None


def hyprland_socket_ready() -> bool:
    """True when a Hyprland instance socket exists (signature env is populated as a side effect)."""
    return bool(derive_hyprland_instance_signature()) and bool(_ensure_hyprland_instance())


def run_hyprctl(
    args: List[str], timeout: float = 2.0, check: bool = False
) -> Optional[subprocess.CompletedProcess]:
    """Single entry point for hyprctl subprocess calls with signature setup and explicit timeout."""
    _ensure_hyprland_instance()
    try:
        return subprocess.run(
            ["hyprctl"] + list(args),
            capture_output=True,
            text=True,
            check=check,
            env=os.environ,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as e:
        _debug(f"hyprctl {args[:2]} failed: {e}")
        return None


def hyprctl_json(args: List[str], default: Any = None, timeout: float = 1.0) -> Any:
    """Runs `hyprctl <args>` and parses JSON stdout, returning `default` on any error."""
    res = run_hyprctl(args, timeout=timeout, check=False)
    if res is None or res.returncode != 0:
        return default
    raw = (getattr(res, "stdout", "") or "").strip()
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError as e:
        _debug(f"hyprctl JSON parse failed ({args[:2]}): {e}")
        return default


def eval_lua(lua_code: str, timeout: float = 3.0) -> bool:
    """Executes Lua expressions in Hyprland compositor with error checking."""
    if not lua_code.strip() or compositor_mutation_disabled():
        return True
    _ensure_hyprland_instance()
    try:
        res = subprocess.run(
            ["hyprctl", "eval", lua_code],
            capture_output=True,
            text=True,
            check=False,
            env=os.environ,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as e:
        print(f"Hyprland eval exception: {e}", file=sys.stderr)
        return False
    out = (getattr(res, "stdout", "") or "").strip()
    if res.returncode != 0:
        print(f"Hyprland eval failed (exit {res.returncode}): {out}", file=sys.stderr)
        return False
    if out.startswith("error:") or "runtime error:" in out.lower():
        print(f"Hyprland eval error: {out}", file=sys.stderr)
        return False
    return True


def eval_lua_strict(lua_code: str, timeout: float = 3.0) -> bool:
    """Like eval_lua, but only an exact `ok` reply from hyprctl counts as success."""
    if not lua_code.strip() or compositor_mutation_disabled():
        return True
    _ensure_hyprland_instance()
    try:
        res = subprocess.run(
            ["hyprctl", "eval", lua_code],
            capture_output=True,
            text=True,
            check=False,
            env=os.environ,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as e:
        print(f"Hyprland eval exception: {e}", file=sys.stderr)
        return False
    out = (getattr(res, "stdout", "") or "").strip()
    if res.returncode == 0 and out == "ok":
        return True
    err = getattr(res, "stderr", "")
    print(
        f"Hyprland strict eval failed: rc={res.returncode} stdout={res.stdout!r} "
        f"stderr={err!r} code={lua_code[:400]!r}",
        file=sys.stderr,
    )
    return False


def reload_config_only(timeout: float = 3.0) -> bool:
    """Reloads compositor config without wiping all Lua state unless required."""
    if compositor_mutation_disabled():
        return True
    _ensure_hyprland_instance()
    try:
        res = subprocess.run(
            ["hyprctl", "reload", "config-only"],
            capture_output=True,
            text=True,
            check=False,
            env=os.environ,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as e:
        print(f"Hyprland config reload failed: {e}", file=sys.stderr)
        return False
    output = f"{getattr(res, 'stdout', '') or ''}\n{getattr(res, 'stderr', '') or ''}".lower()
    return res.returncode == 0 and "error" not in output


def reload_hyprland(timeout: float = 3.0) -> bool:
    """Full `hyprctl reload` with explicit timeout."""
    if compositor_mutation_disabled():
        return True
    _ensure_hyprland_instance()
    try:
        res = subprocess.run(
            ["hyprctl", "reload"],
            capture_output=True,
            text=True,
            check=False,
            env=os.environ,
            timeout=timeout,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError) as e:
        print(f"hyprctl reload failed: {e}", file=sys.stderr)
        return False


def hypr_dispatch(lua_cmd: str, legacy_args: List[str], timeout: float = 0.5) -> bool:
    """Dispatches via Lua API (hl.dsp.*) first, falling back to legacy hyprctl dispatch."""
    if compositor_mutation_disabled():
        return True
    if not shutil.which("hyprctl"):
        return False
    _ensure_hyprland_instance()

    def _dispatch(args: List[str]) -> bool:
        try:
            res = subprocess.run(
                ["hyprctl", "dispatch"] + args,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            return res.returncode == 0 and (getattr(res, "stdout", "") or "").strip() == "ok"
        except (OSError, subprocess.SubprocessError) as e:
            _debug(f"hyprctl dispatch {args} failed: {e}")
            return False

    if lua_cmd and _dispatch([lua_cmd]):
        return True
    if legacy_args:
        return _dispatch(legacy_args)
    return False


def query_binds(timeout: float = 2.0) -> Optional[List[Dict[str, Any]]]:
    """Queries `hyprctl binds -j`; returns list or None on error."""
    data = hyprctl_json(["binds", "-j"], default=None, timeout=timeout)
    return data if isinstance(data, list) else None


def query_clients(timeout: float = 0.5) -> List[Dict[str, Any]]:
    data = hyprctl_json(["clients", "-j"], default=[], timeout=timeout)
    return data if isinstance(data, list) else []


def query_monitors(timeout: float = 0.5) -> List[Dict[str, Any]]:
    data = hyprctl_json(["monitors", "-j"], default=[], timeout=timeout)
    return data if isinstance(data, list) else []


def query_workspaces(timeout: float = 0.5) -> List[Dict[str, Any]]:
    data = hyprctl_json(["workspaces", "-j"], default=[], timeout=timeout)
    return data if isinstance(data, list) else []


def query_active_workspace(timeout: float = 0.5) -> Dict[str, Any]:
    data = hyprctl_json(["activeworkspace", "-j"], default={}, timeout=timeout)
    return data if isinstance(data, dict) else {}


def query_active_window(timeout: float = 0.5) -> Optional[Dict[str, Any]]:
    data = hyprctl_json(["activewindow", "-j"], default=None, timeout=timeout)
    return data if isinstance(data, dict) and data.get("address") else None


def query_cursor_pos(timeout: float = 0.5) -> Optional[Tuple[float, float]]:
    res = run_hyprctl(["cursorpos"], timeout=timeout, check=False)
    if res is None or res.returncode != 0:
        return None
    raw = (getattr(res, "stdout", "") or "").strip()
    if "," not in raw:
        return None
    try:
        cx, cy = [float(p.strip()) for p in raw.split(",", 1)]
        return (cx, cy)
    except ValueError:
        return None


def query_option(option: str, timeout: float = 2.0) -> Optional[Dict[str, Any]]:
    data = hyprctl_json(["getoption", option, "-j"], default=None, timeout=timeout)
    return data if isinstance(data, dict) else None


def query_plugins(timeout: float = 0.5) -> Optional[List[Dict[str, Any]]]:
    data = hyprctl_json(["plugin", "list", "-j"], default=None, timeout=timeout)
    return data if isinstance(data, list) else None


def _native_stash_lua(combo: str, natives: List[Dict[str, Any]], expected: int) -> Optional[str]:
    """Lua that copies the handlers of a combo's native Lua binds into the registry stash."""
    if len(natives) != expected or not natives:
        return None
    entries = []
    for nb in natives:
        if nb.get("dispatcher") != "__lua" or not str(nb.get("arg", "")).isdigit():
            return None
        opts = [f'description = {lua_str(nb.get("description") or "")}']
        opts += [f"{lua} = true" for js, lua in _FLAG_OPTS if nb.get(js)]
        entries.append(f'{{ h = R[{int(nb["arg"])}], o = {{ {", ".join(opts)} }} }}')
    c = lua_str(combo)
    return (
        f"do local R = debug.getregistry(); R.omnipal_stash = R.omnipal_stash or {{}}; "
        f'R.omnipal_stash[{c}] = {{ {", ".join(entries)} }} end'
    )


def _native_unstash_lua(combo: str, present: Optional[int] = 0) -> str:
    """Lua that rebinds a combo's stashed native handlers; errors when stash is missing so reload fallback runs."""
    c = lua_str(combo)
    n = 1 if present is None else max(0, int(present))
    pre = "".join(f"hl.unbind({c}); " for _ in range(n))
    return (
        f"do local R = debug.getregistry(); local S = R.omnipal_stash and R.omnipal_stash[{c}]; "
        f'if not S or #S == 0 then error("omnipal: missing stash") end; '
        f'for _, e in ipairs(S) do if e.h == nil then error("omnipal: lost native handler") end end; '
        f"{pre}"
        f'for _, e in ipairs(S) do if e.h == nil then error("omnipal: lost native handler") end; '
        f"hl.bind({c}, e.h, e.o) end; R.omnipal_stash[{c}] = nil end"
    )


def _dedupe_binds_lua(details: Dict[Tuple[int, str], List[Dict[str, Any]]]) -> List[str]:
    """Lua that collapses identical duplicate `__lua` binds to one per handler (self-heal)."""
    ops = []
    for sig, lst in details.items():
        if not find_duplicate_binds(lst):
            continue
        if any(b.get("dispatcher") != "__lua" or not str(b.get("arg", "")).isdigit() for b in lst):
            continue
        keep, seen = [], set()
        for b in lst:
            k = (b.get("description") or "", tuple(bool(b.get(f)) for f, _ in _FLAG_OPTS))
            if k not in seen:
                seen.add(k)
                keep.append(b)
        key = bind_key_name(lst[0])
        if not key or any(bind_key_name(b) != key for b in lst):
            continue
        c = lua_str(_sig_combo((sig[0], key)))
        locs = "; ".join(f'local h{i} = R[{int(b["arg"])}]' for i, b in enumerate(keep))
        check = " and ".join(f'type(h{i}) == "function"' for i in range(len(keep)))
        unb = " ".join(f"hl.unbind({c});" for _ in lst)
        binds = []
        for i, b in enumerate(keep):
            opts = [f'description = {lua_str(b.get("description") or "")}']
            opts += [f"{lua} = true" for js, lua in _FLAG_OPTS if b.get(js)]
            binds.append(f'hl.bind({c}, h{i}, {{ {", ".join(opts)} }})')
        ops.append(f'do local R = debug.getregistry(); {locs}; if {check} then {unb} {"; ".join(binds)} end end')
    return ops


def live_bind_details_checked(timeout: float = 2.0) -> Tuple[Dict[Tuple[int, str], List[Dict[str, Any]]], bool]:
    """Live keyboard binds grouped by (modmask, KEY) plus whether the compositor query succeeded."""
    out: Dict[Tuple[int, str], List[Dict[str, Any]]] = {}
    if compositor_mutation_disabled():
        return out, True
    binds = query_binds(timeout=timeout)
    if binds is None:
        return out, False
    for b in binds:
        if not isinstance(b, dict) or b.get("mouse") or b.get("release") or b.get("submap"):
            continue
        sig = bind_signature(b)
        if sig is not None:
            out.setdefault(sig, []).append(b)
    return out, True


def live_bind_details(timeout: float = 2.0) -> Dict[Tuple[int, str], List[Dict[str, Any]]]:
    """Live keyboard binds grouped by (modmask, KEY) from a single `hyprctl binds -j` call."""
    details, _ = live_bind_details_checked(timeout=timeout)
    return details


_SEMANTIC_BASELINE_KW = (
    "close window", "killactive", "togglefloating", "fullscreen",
    "launcher", "menu", "terminal", "file manager", "lock screen",
    "clipboard", "screenshot", "emoji", "cheatsheet", "overview",
)


def capture_baseline_bindings(
    binds: List[Dict[str, Any]],
    overlapping_sigs: Set[Tuple[int, str]],
    action_matchers: Set[str],
) -> Dict[str, List[Dict[str, Any]]]:
    """Extracts native Hyprland bindings matching OmniPal profiles/actions (preserving collisions as lists)."""
    captured: Dict[str, List[Dict[str, Any]]] = {}
    for b in binds:
        if not isinstance(b, dict) or b.get("submap") or b.get("mouse") or b.get("release"):
            continue
        modmask = b.get("modmask", 0)
        key = bind_key_name(b)
        if not key:
            continue
        mods = [name for bit, name in ((64, "SUPER"), (4, "CTRL"), (8, "ALT"), (1, "SHIFT")) if modmask & bit]
        mod_str = " ".join(mods)
        combo = format_combo(mod_str, key)
        sig = combo_signature(combo)
        desc = (b.get("description") or "").strip()
        disp = (b.get("dispatcher") or "").strip()
        desc_lower = desc.lower()
        if (
            sig in overlapping_sigs
            or desc_lower in action_matchers
            or (disp and disp.lower() in action_matchers)
            or any(kw in desc_lower for kw in _SEMANTIC_BASELINE_KW)
        ):
            captured.setdefault(combo, []).append({
                "combo": combo, "mod": mod_str, "key": key, "modmask": modmask,
                "description": desc, "dispatcher": disp,
                "arg": str(b.get("arg", "")), "submap": b.get("submap", ""),
            })
    return captured


def build_dynamic_restore_lua(
    baseline_bindings: Dict[str, Any],
    filter_combos: Optional[Set[str]] = None,
    native_counts: Optional[Dict[Tuple[int, str], int]] = None,
) -> Optional[str]:
    """Builds Lua statements to restore captured baseline bindings (list or legacy dict)."""
    counts_known = bool(native_counts)
    native_counts = native_counts or {}
    if not baseline_bindings:
        return None
    norm_sigs = {combo_signature(c) for c in filter_combos} if filter_combos is not None else None
    lua_ops = ["local reg = debug.getregistry()"]

    for combo_key_entry, entry in baseline_bindings.items():
        items = entry if isinstance(entry, list) else ([entry] if isinstance(entry, dict) else [])
        if not items:
            continue
        sample_combo = str(items[0].get("combo") or combo_key_entry)
        sig = combo_signature(sample_combo)
        if norm_sigs is not None and sig not in norm_sigs:
            continue
        if counts_known and native_counts.get(sig, 0) > 0:
            continue
        if not counts_known:
            lua_ops.append(f"hl.unbind({lua_str(sample_combo)})")

        for b in items:
            if not isinstance(b, dict):
                continue
            combo = str(b.get("combo") or sample_combo)
            c_lit = lua_str(combo)
            disp = str(b.get("dispatcher") or "").strip()
            arg = str(b.get("arg", "")).strip()
            desc_lit = lua_str(b.get("description") or "")

            if disp == "__lua" and arg.isdigit():
                arg_num = int(arg)
                opts = [f"description = {desc_lit}"] + [f"{lua} = true" for js, lua in _FLAG_OPTS if b.get(js)]
                lua_ops.append(
                    f"local fn_{arg_num} = reg and reg[{arg_num}]; "
                    f'if type(fn_{arg_num}) == "function" then hl.bind({c_lit}, fn_{arg_num}, {{ {", ".join(opts)} }}) end'
                )
            elif disp == "exec" and arg:
                lua_ops.append(f"o.bind({c_lit}, {desc_lit}, {lua_str(arg)})")
            elif disp == "killactive":
                lua_ops.append(f"o.bind({c_lit}, {desc_lit}, hl.dsp.window.close())")
            elif disp == "togglefloating":
                lua_ops.append(f'o.bind({c_lit}, {desc_lit}, hl.dsp.window.float({{ action = "toggle" }}))')
            elif disp == "fullscreen":
                lua_ops.append(f'o.bind({c_lit}, {desc_lit}, hl.dsp.window.fullscreen({{ mode = "fullscreen" }}))')
            elif disp == "workspace" and arg:
                lua_ops.append(f"o.bind({c_lit}, {desc_lit}, hl.dsp.focus({{ workspace = {lua_str(arg)} }}))")
            elif disp == "movefocus" and arg:
                lua_ops.append(f"o.bind({c_lit}, {desc_lit}, hl.dsp.focus({{ direction = {lua_str(arg)} }}))")
            elif disp == "cyclenext":
                expr = "hl.dsp.window.cycle_next({ next = false })" if arg == "prev" else "hl.dsp.window.cycle_next()"
                lua_ops.append(f"o.bind({c_lit}, {desc_lit}, {expr})")
            elif disp:
                cmd = f"hyprctl dispatch {shlex.quote(disp)}" + (f" {shlex.quote(arg)}" if arg else "")
                lua_ops.append(f"o.bind({c_lit}, {desc_lit}, function() hl.exec_cmd({lua_str(cmd)}) end)")

    return "; ".join(lua_ops) if len(lua_ops) > 1 else None


def strip_overlay_from_details(
    details: Dict[Tuple[int, str], List[Dict[str, Any]]],
    own_overlay: Optional[List[Dict[str, Any]]],
) -> Optional[Dict[Tuple[int, str], List[Dict[str, Any]]]]:
    """Removes OmniPal's own overlay entries from live bind details.

    Returns ``None`` when an overlay entry cannot be identified in the live
    table (no description match). Guessing with ``list.pop()`` would delete a
    real native bind, so callers must treat ``None`` as "live table unknown"
    and fall back to a compositor reload instead.
    """
    for b in own_overlay or []:
        sig = combo_signature(b.get("combo", ""))
        lst = details.get(sig)
        if not lst:
            continue
        name = b.get("name", "")
        for i, nb in enumerate(lst):
            if (nb.get("description") or "") == name:
                del lst[i]
                break
        else:
            _debug(
                f"cannot identify own overlay bind {b.get('combo')!r} "
                f"(description {name!r}); refusing to guess"
            )
            return None
        if not lst:
            del details[sig]
    return details


def strip_overlay_from_counts(
    counts: Dict[Tuple[int, str], int],
    own_overlay: Optional[List[Dict[str, Any]]],
) -> Dict[Tuple[int, str], int]:
    """Removes OmniPal's own overlay entries from live bind counts."""
    for b in own_overlay or []:
        sig = combo_signature(b.get("combo", ""))
        if counts.get(sig, 0) > 0:
            counts[sig] -= 1
            if counts[sig] == 0:
                del counts[sig]
    return counts


def snapshot_profile_baseline(
    profiles: Dict[str, Dict[str, Any]],
    fixed_bindings: List[Dict[str, Any]],
    core_bindings: List[Dict[str, Any]],
    actions_catalog: Dict[str, Dict[str, Any]],
    own_overlay: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """Queries Hyprland binds and extracts those overlapping profiles/actions.

    ``own_overlay`` lists binds OmniPal itself injected (active overlay records
    plus fixed entry points); they are stripped so they can never be captured
    as "native" baseline binds.
    """
    binds = query_binds(timeout=1.0)
    if not binds:
        return {}
    if own_overlay:
        grouped: Dict[Tuple[int, str], List[Dict[str, Any]]] = {}
        for b in binds:
            sig = bind_signature(b)
            if sig is not None:
                grouped.setdefault(sig, []).append(b)
        stripped = strip_overlay_from_details(grouped, own_overlay)
        if stripped is None:
            # Fail-safe: drop every bind on a combo OmniPal claims rather than
            # risk snapshotting our own handler as a native bind.
            own_sigs = {combo_signature(b.get("combo", "")) for b in own_overlay}
            binds = [b for b in binds if bind_signature(b) not in own_sigs]
        else:
            binds = [b for lst in stripped.values() for b in lst]
    overlapping_sigs = {
        combo_signature(format_combo(b.get("mod", ""), b.get("key", "")))
        for b in ([x for p in profiles.values() for x in p.get("bindings", [])] + fixed_bindings + core_bindings)
        if b.get("key")
    }
    action_matchers: Set[str] = set()
    for a_id, a in actions_catalog.items():
        action_matchers.add(a_id.lower())
        if a.get("name"):
            action_matchers.add(a["name"].strip().lower())
        disp_cmd = a.get("dispatcher", "").strip().lower()
        if disp_cmd and disp_cmd != "exec":
            action_matchers.add(disp_cmd)
    return capture_baseline_bindings(binds, overlapping_sigs, action_matchers)
