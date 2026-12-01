"""Small shared helpers: Lua escaping, JSON atomic writes, locks, combo keys, debug."""

import contextlib
import datetime
import fcntl
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine.omnipal import paths

MOD_ALIASES: Dict[str, str] = {
    "WIN": "SUPER",
    "MOD4": "SUPER",
    "LOGO": "SUPER",
    "META": "SUPER",
    "CONTROL": "CTRL",
    "OPT": "ALT",
    "OPTION": "ALT",
}

KEY_ALIASES: Dict[str, str] = {
    "ESC": "ESCAPE",
    "ENTER": "RETURN",
    "/": "SLASH",
    ",": "COMMA",
    ".": "PERIOD",
    "-": "MINUS",
    "=": "EQUAL",
    "[": "BRACKETLEFT",
    "]": "BRACKETRIGHT",
}


def normalize_modifier(mod: str) -> str:
    u = str(mod or "").strip().upper()
    return MOD_ALIASES.get(u, u)


def normalize_key_name(key: str) -> str:
    k = str(key or "").strip().upper()
    return KEY_ALIASES.get(k, k)


def compositor_mutation_disabled() -> bool:
    """Returns True when tests or maintenance tools request a non-mutating dry run."""
    return os.environ.get("OMNIPAL_DRY_RUN", "").strip().lower() in ("1", "true", "yes")


def lua_str(value: Any) -> str:
    """Returns a safely quoted Lua string literal (prevents broken batches and Lua injection)."""
    text = "" if value is None else str(value)
    out = []
    for ch in text:
        o = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif o < 32 or o == 127:
            out.append("\\%03d" % o)
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


_lock_local = threading.local()
# flock() is only re-entrant for the same *thread*: two threads in one process
# opening the lock file separately would otherwise block/fail against each
# other. This process-wide RLock serializes them before they reach flock.
_proc_lock = threading.RLock()

# The default must exceed the worst-case critical section (several hyprctl /
# omarchy-shell subprocesses with up to 3s timeouts each), otherwise a CLI
# invocation and the daemon turn ordinary contention into TimeoutError.
_ENGINE_LOCK_TIMEOUT = 8.0


@contextlib.contextmanager
def engine_lock(timeout: Optional[float] = None):
    """Acquires a re-entrant inter-process lock on paths.LOCK_FILE using fcntl.flock."""
    if timeout is None:
        timeout = _ENGINE_LOCK_TIMEOUT
    depth = getattr(_lock_local, "depth", 0)
    if depth > 0:
        _lock_local.depth = depth + 1
        try:
            yield
        finally:
            _lock_local.depth -= 1
        return

    deadline = time.monotonic() + max(0.0, timeout)
    if not _proc_lock.acquire(timeout=max(0.0, timeout)):
        raise TimeoutError(
            f"Failed to acquire in-process engine lock for {paths.LOCK_FILE} within {timeout}s"
        )
    try:
        run_dir = paths._resolve_run_dir()
        lock_file = paths.LOCK_FILE
        run_dir.mkdir(parents=True, exist_ok=True)
        f = None
        try:
            f = open(lock_file, "a+", encoding="utf-8")
            acquired = False
            while True:
                try:
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    acquired = True
                    break
                except (BlockingIOError, OSError):
                    if time.monotonic() >= deadline:
                        break
                    time.sleep(0.02)
            if not acquired:
                raise TimeoutError(f"Failed to acquire engine lock on {lock_file} within {timeout}s")
        except (OSError, TimeoutError):
            if f:
                try:
                    f.close()
                except OSError:
                    pass
            raise

        _lock_local.depth = 1
        try:
            yield
        finally:
            _lock_local.depth = 0
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            if f:
                try:
                    f.close()
                except OSError:
                    pass
    finally:
        _proc_lock.release()


def _escape_lua_string(s: str) -> str:
    """Escapes string content safely for embedding in Lua double-quoted literals."""
    return lua_str(s)[1:-1]


LUA_RESTORE_BASELINE = (
    'local mods = {"applications", "clipboard", "dictation", "input-method", "jis", "media", "tiling", "utilities"}; '
    'for _, m in ipairs(mods) do '
    '  package.loaded["default.hypr.bindings." .. m] = nil; '
    '  pcall(require, "default.hypr.bindings." .. m); '
    'end; '
    'package.loaded["hypr.bindings"] = nil; '
    'pcall(require, "hypr.bindings")'
)


def atomic_write_json(path: Path, data: Any, indent: int = 2, fsync: Optional[bool] = None) -> bool:
    """Atomically writes JSON to path using a process+thread-unique temporary file.

    Persistent files outside RUN_DIR are fsync'd before rename so a power loss
    cannot leave an empty or truncated file. Ephemeral runtime files under
    RUN_DIR (tmpfs, wiped on reboot) skip fsync to keep hot-switch latency low.
    """
    tmp_path = path.parent / f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    if fsync is None:
        try:
            fsync = not path.resolve().is_relative_to(paths.RUN_DIR.resolve())
        except OSError:
            fsync = True
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=indent, ensure_ascii=False)
            f.flush()
            if fsync:
                os.fsync(f.fileno())
        tmp_path.replace(path)
        return True
    except (OSError, ValueError, TypeError) as e:
        print(f"Warning: Failed to atomic write {path}: {e}", file=sys.stderr)
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        return False


def write_state_json(path: Path, data: Any, indent: int = 2) -> bool:
    """Atomically writes JSON state so concurrent readers never observe truncated JSON."""
    return atomic_write_json(path, data, indent=indent)


def _debug(msg) -> None:
    """Prints swallowed errors to stderr when OMNIPAL_DEBUG=1."""
    if os.environ.get("OMNIPAL_DEBUG") == "1":
        import traceback
        caller = traceback.extract_stack(limit=2)[0]
        print(f"[omnipal debug] {caller.name}:{caller.lineno}: {msg!r}", file=sys.stderr)


def spawn_background(cmd: List[str], detach: bool = True) -> Optional[subprocess.Popen]:
    """Spawns a short-lived background helper and reaps it asynchronously to prevent zombies."""
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=detach,
        )
    except (OSError, subprocess.SubprocessError) as e:
        _debug(e)
        return None

    def _reap(p: subprocess.Popen) -> None:
        try:
            p.wait(timeout=15.0)
        except Exception:
            pass

    t = threading.Thread(target=_reap, args=(proc,), daemon=True)
    t.start()
    return proc


_MODMASK = {
    "SHIFT": 1, "CAPS": 2, "CTRL": 4, "CONTROL": 4, "ALT": 8, "OPT": 8, "OPTION": 8,
    "MOD2": 16, "MOD3": 32, "SUPER": 64, "WIN": 64, "MOD4": 64, "LOGO": 64, "META": 64, "MOD5": 128,
}


def combo_signature(combo: str) -> Tuple[int, str]:
    """(modmask, KEY) for a combo like 'SUPER + SHIFT + TAB', comparable with `hyprctl binds -j`."""
    parts = [p.strip() for p in str(combo or "").split("+") if p.strip()]
    if not parts:
        return (0, "")
    mask = 0
    for m in parts[:-1]:
        mask |= _MODMASK.get(normalize_modifier(m), 0)
    return (mask, normalize_key_name(parts[-1]))


# Sentinel: keep the current auto-switch marker only if it still describes the target mode.
_KEEP = object()


def notify_user(title: str, body: str = "") -> None:
    """Short desktop notice via notify-send (mako on Omarchy). Silent no-op when unavailable."""
    if compositor_mutation_disabled() or not shutil.which("notify-send"):
        return
    spawn_background(["notify-send", "-a", "OmniPal", "-t", "5000", title] + ([body] if body else []))


def format_combo(mod: str, key: str) -> str:
    parts = []
    if mod:
        for m in mod.replace("+", " ").split():
            nm = normalize_modifier(m)
            if nm:
                parts.append(nm)
    raw_key = str(key or "").strip()
    norm_key = raw_key
    low = raw_key.lower()
    if len(raw_key) == 1:
        norm_key = raw_key.upper()
    elif raw_key.upper().startswith("F") and raw_key[1:].isdigit():
        norm_key = raw_key.upper()
    elif low in ("space", "tab", "left", "right", "up", "down", "period",
                 "return", "enter", "comma", "slash", "print", "escape",
                 "grave", "minus", "equal", "backspace", "delete", "home", "end"):
        norm_key = raw_key.upper()
    parts.append(norm_key)
    return " + ".join(parts)


_FLAG_OPTS = (("locked", "locked"), ("repeat", "repeating"), ("non_consuming", "non_consuming"))


def bind_key_name(b: Dict[str, Any]) -> str:
    """Key of a `hyprctl binds -j` entry as a combo key: the keysym, else `code:N`, else ""."""
    key = str(b.get("key", "") or "")
    if key:
        return key
    try:
        code = int(b.get("keycode", 0) or 0)
    except (TypeError, ValueError):
        code = 0
    return f"code:{code}" if code > 0 else ""


def bind_signature(b: Dict[str, Any]) -> Optional[Tuple[int, str]]:
    """(modmask, KEY) comparable with combo_signature(); None for binds we can't identify."""
    key = bind_key_name(b)
    if not key:
        return None
    return (int(b.get("modmask", 0) or 0), normalize_key_name(key))


_MODMASK_NAMES = ((64, "SUPER"), (4, "CTRL"), (8, "ALT"), (1, "SHIFT"))


def _sig_combo(sig: Tuple[int, str]) -> str:
    mask, key = sig
    mods = [n for bit, n in _MODMASK_NAMES if mask & bit]
    return " + ".join(mods + [key])


def find_duplicate_binds(binds: List[Dict[str, Any]]) -> Dict[Tuple[int, str], int]:
    """(modmask, KEY) -> extra copies of an identical bind (same handler description/dispatcher/flags)."""
    groups: Dict[Tuple[Any, ...], int] = {}
    for b in binds:
        if not isinstance(b, dict) or b.get("mouse") or b.get("release") or b.get("submap"):
            continue
        sig = bind_signature(b)
        if sig is None:
            continue
        k = (sig, b.get("description") or "", b.get("dispatcher") or "",
             "" if b.get("dispatcher") == "__lua" else str(b.get("arg", "")),
             tuple(bool(b.get(f)) for f, _ in _FLAG_OPTS))
        groups[k] = groups.get(k, 0) + 1
    out: Dict[Tuple[int, str], int] = {}
    for k, n in groups.items():
        if n > 1:
            out[k[0]] = out.get(k[0], 0) + n - 1
    return out


def _policy_caller() -> str:
    """Who asked: $OMNIPAL_SOURCE (set by the bar menu / settings panel), else parent process."""
    src = os.environ.get("OMNIPAL_SOURCE", "").strip()
    try:
        parent = Path(f"/proc/{os.getppid()}/comm").read_text(encoding="utf-8").strip()
    except Exception:
        parent = "?"
    return f"{src or 'unknown'} (pid {os.getpid()}, parent {parent})"


def log_policy_write(what: str, old: Any, new: Any, source: str) -> None:
    """Audit trail for every global window-policy write (journal + policy-audit.log)."""
    line = (f"{datetime.datetime.now().astimezone().isoformat(timespec='seconds')} {what}: "
            f"{old} -> {new} source={source} caller={_policy_caller()}")
    print(f"🪟 window policy {line}", file=sys.stderr, flush=True)
    try:
        path = paths.policy_audit_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 256 * 1024:
            path.replace(path.with_suffix(".log.1"))
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception as e:
        _debug(f"policy audit log failed: {e}")
