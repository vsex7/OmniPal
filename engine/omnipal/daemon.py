"""Daemon entry points: socket watcher, persisted-profile restore, run_daemon."""

import fcntl
import os
import signal
import socket
import sys
import threading
import time
from typing import Optional

from engine.omnipal import paths
from engine.omnipal.core import OmniPalEngine
from engine.omnipal.hypr_ipc import find_socket2_path, hyprland_socket_ready
from engine.omnipal.util import _debug, engine_lock


def wait_for_hyprland(
    timeout: float = 30.0,
    interval: float = 0.5,
    stop_event: Optional[threading.Event] = None,
) -> bool:
    """Bounded wait for a Hyprland instance socket to appear under $XDG_RUNTIME_DIR/hypr/."""
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        if hyprland_socket_ready():
            return True
        if time.monotonic() >= deadline or (stop_event is not None and stop_event.is_set()):
            return False
        if stop_event is not None:
            if stop_event.wait(interval):
                return False
        else:
            time.sleep(interval)


def resolve_reapply_mode(engine: "OmniPalEngine") -> str:
    """Mode the daemon should (re-)apply: live state mode if present, else persisted profile."""
    if paths.STATE_FILE.exists():
        mode = engine.get_state().get("mode", "omarchy")
        if mode in engine.profiles:
            return mode
    persisted = engine.get_persisted_profile()
    if persisted and persisted in engine.profiles:
        return persisted
    return "omarchy"


def restore_persisted_profile(
    engine: "OmniPalEngine",
    attempts: int = 4,
    base_delay: float = 1.0,
    wait_timeout: float = 30.0,
    sleep=time.sleep,
    stop_event: Optional[threading.Event] = None,
) -> bool:
    """Waits for Hyprland, then applies the persisted profile with retry + exponential backoff."""
    mode = engine.get_persisted_profile()
    if not mode or mode == "omarchy":
        # Native mode still gets the fixed OmniPal entry points.
        if wait_for_hyprland(timeout=wait_timeout, stop_event=stop_event):
            engine.apply_fixed_bindings()
        return True
    if not wait_for_hyprland(timeout=wait_timeout, stop_event=stop_event):
        print(
            f"⚠️ Hyprland socket not found after {wait_timeout:.0f}s; will restore '{mode}' when the socket appears.",
            file=sys.stderr,
            flush=True,
        )
        return False
    print(f"🔌 Hyprland ready (HYPRLAND_INSTANCE_SIGNATURE={os.environ.get('HYPRLAND_INSTANCE_SIGNATURE')}).", flush=True)
    delay = base_delay
    for attempt in range(1, attempts + 1):
        if stop_event is not None and stop_event.is_set():
            return False
        print(f"📦 Restoring persisted profile on startup: {mode} (attempt {attempt}/{attempts})", flush=True)
        try:
            if engine.switch_mode(mode, sync_persistence=False):
                print(f"✅ Restored persisted profile '{mode}'.", flush=True)
                return True
        except Exception as e:
            # Broad: switch_mode() may raise arbitrary errors; retry loop must survive them.
            print(f"Warning: Failed to restore persisted profile '{mode}': {e}", file=sys.stderr, flush=True)
        if attempt < attempts:
            print(f"Warning: restore of '{mode}' failed; retrying in {delay:.1f}s", file=sys.stderr, flush=True)
            if sleep is time.sleep and stop_event is not None:
                if stop_event.wait(delay):
                    return False
            else:
                sleep(delay)
            delay *= 2
    print(f"❌ Giving up restoring persisted profile '{mode}' after {attempts} attempts.", file=sys.stderr, flush=True)
    return False


def _settle_on_connect(engine: OmniPalEngine) -> None:
    """Re-verifies active bindings, window policy, and titlebars after connecting to socket2."""
    with engine_lock():
        engine._sync_state_from_disk()
        curr_mode = resolve_reapply_mode(engine)
        if curr_mode != "omarchy":
            if engine.get_state().get("mode") != curr_mode or not engine.verify_overlay_bindings():
                print(
                    f"🔄 Socket connected: verified overlay bindings missing for '{curr_mode}'. Re-applying...",
                    flush=True,
                )
                engine.switch_mode(curr_mode, sync_persistence=False)
            else:
                engine._apply_window_policy(force=True)
        else:
            engine._snapshot_baseline_bindings(force=True)
            engine.apply_fixed_bindings()
            engine._apply_window_policy(force=True)
        persisted_tb = engine.get_persisted_titlebars()
        if persisted_tb is not None:
            engine.set_titlebars(persisted_tb, sync_persistence=False)


def _handle_config_reload(engine: OmniPalEngine) -> None:
    """Re-snapshots clean native binds after config reload and reapplies active overlay/policy."""
    with engine_lock():
        if hasattr(engine, "_load_catalog"):
            engine._load_catalog()
        engine._sync_state_from_disk()
        engine._snapshot_baseline_bindings(force=True)
        curr_mode = resolve_reapply_mode(engine)
        if curr_mode != "omarchy":
            print(f"🔄 Hyprland config reload detected. Re-applying {curr_mode} overlay...", flush=True)
            engine._reinject_active_bindings(curr_mode)
        else:
            engine.apply_fixed_bindings()
        eff_mode = engine.get_effective_window_mode()
        if eff_mode in ("floating", "scrolling"):
            print(f"🔄 Hyprland config reload detected. Re-applying {eff_mode} window policy...", flush=True)
        engine._apply_window_policy(force=True)
        persisted_tb = engine.get_persisted_titlebars()
        if persisted_tb is not None:
            engine.set_titlebars(persisted_tb, sync_persistence=False)


def _workspace_id_from_event(line: str) -> Optional[str]:
    """Parses workspace>>NAME / workspacev2>>ID,NAME into a bare workspace id."""
    if line.startswith("workspacev2>>"):
        payload = line[len("workspacev2>>"):]
        return payload.split(",", 1)[0].strip() or None
    if line.startswith("workspace>>"):
        return line[len("workspace>>"):].strip() or None
    return None


def _log_lock_timeout(what: str, error: BaseException) -> None:
    print(f"⚠️ {what}: engine lock timeout, event skipped ({error})", file=sys.stderr, flush=True)


def _watch_hyprland_socket2(
    engine: OmniPalEngine,
    stop_event: threading.Event,
    reload_settle_delay: float = 0.35,
):
    """Watches Hyprland socket2 for focus changes (app rules) and config reloads."""
    settle_delay = max(0.0, float(reload_settle_delay))
    while not stop_event.is_set():
        socket_path = find_socket2_path()
        if not socket_path or not socket_path.exists():
            os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
            stop_event.wait(2.0)
            continue
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.connect(str(socket_path))
                s.settimeout(2.0)
                raw_buf = b""
                last_class: Optional[str] = None
                last_ws_id: Optional[str] = None
                pending_reload_deadline: Optional[float] = None

                try:
                    _settle_on_connect(engine)
                except TimeoutError as e:
                    # Lock contention must not tear down the socket: the next
                    # event (or reconnect) will retry the settle.
                    _log_lock_timeout("socket settle", e)

                while not stop_event.is_set():
                    if pending_reload_deadline is not None:
                        remaining = pending_reload_deadline - time.monotonic()
                        if remaining <= 0:
                            pending_reload_deadline = None
                            try:
                                _handle_config_reload(engine)
                            except TimeoutError as e:
                                _log_lock_timeout("config reload handling", e)
                            continue
                        s.settimeout(min(0.05, max(0.005, remaining)))
                    else:
                        s.settimeout(2.0)
                    try:
                        data = s.recv(4096)
                        if not data:
                            break
                        raw_buf += data
                        while b"\n" in raw_buf:
                            raw_line, raw_buf = raw_buf.split(b"\n", 1)
                            line = raw_line.decode("utf-8", errors="replace").strip()
                            if line.startswith("activewindow>>"):
                                win_class = line[len("activewindow>>"):].split(",", 1)[0]
                                if win_class != last_class:
                                    last_class = win_class
                                    try:
                                        switched = engine.apply_app_rule(win_class)
                                    except TimeoutError as e:
                                        _log_lock_timeout(f"app rule for {win_class!r}", e)
                                        switched = None
                                    if switched:
                                        print(f"🎯 {win_class} -> {switched}", flush=True)
                            elif line.startswith("workspace>>") or line.startswith("workspacev2>>"):
                                ws_id = _workspace_id_from_event(line)
                                if ws_id and ws_id != last_ws_id:
                                    last_ws_id = ws_id
                                    try:
                                        engine.apply_window_policy_to_workspace(ws_id)
                                    except TimeoutError as e:
                                        _log_lock_timeout(f"workspace policy for {ws_id}", e)
                            elif line == "configreloaded>>":
                                pending_reload_deadline = time.monotonic() + settle_delay
                    except socket.timeout:
                        continue
                    except Exception:
                        # Broad: unexpected socket error tears down connection; outer loop reconnects.
                        break
        except Exception:
            # Broad: watcher must never die; drop cached signature and pause via stop_event.
            os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
            stop_event.wait(2.0)


def run_daemon():
    """Runs OmniPal Engine as a foreground daemon with socket2 listener and signal safety."""
    stop_event = threading.Event()

    def sig_handler(signum, frame):
        # Async-signal-safe: only set the shutdown event; main thread handles teardown.
        stop_event.set()

    signal.signal(signal.SIGINT, sig_handler)
    signal.signal(signal.SIGTERM, sig_handler)
    signal.signal(signal.SIGHUP, sig_handler)
    try:
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    except (ValueError, AttributeError, OSError):
        pass

    paths._resolve_run_dir()
    engine = OmniPalEngine()
    engine._ensure_run_dir()

    pid_fh = open(paths.PID_FILE, "a+", encoding="utf-8")
    try:
        fcntl.flock(pid_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        pid_fh.seek(0)
        existing = pid_fh.read().strip()
        pid_fh.close()
        suffix = f" (PID: {existing})" if existing else ""
        print(f"⚠️ OmniPal Engine daemon is already running{suffix}. Exiting cleanly.", flush=True)
        return

    pid_fh.seek(0)
    pid_fh.truncate()
    pid_fh.write(str(os.getpid()))
    pid_fh.flush()

    print(f"🚀 OmniPal Engine daemon started (PID: {os.getpid()}). Watching for signals & Hyprland events...", flush=True)

    worker: Optional[threading.Thread] = None
    cleaned = False

    def cleanup():
        nonlocal cleaned
        if cleaned:
            return
        cleaned = True
        stop_event.set()
        if worker is not None and worker.is_alive():
            worker.join(timeout=5.0)
        try:
            engine.teardown()
        except Exception as _e:
            _debug(f"daemon teardown failed: {_e}")
        try:
            if paths.PID_FILE.exists():
                paths.PID_FILE.unlink()
        except OSError:
            pass
        try:
            fcntl.flock(pid_fh.fileno(), fcntl.LOCK_UN)
            pid_fh.close()
        except OSError:
            pass

    try:
        for line in engine.migrate_retired_modes():
            print(f"📦 Migrated retired mode: {line}", flush=True)

        persisted_status = engine.get_persistence_status()
        persisted_policy = engine.get_persisted_window_policy()
        persisted_fsize = engine.get_persisted_floating_size()
        persisted_mode = engine.get_persisted_profile()

        if persisted_fsize and persisted_fsize != engine.get_floating_size():
            print(f"📦 Restoring persisted floating size on startup: {persisted_fsize}", flush=True)
            engine.set_floating_size(persisted_fsize, source="daemon-startup (persisted choice)", sync_persistence=False)

        if persisted_policy and (
            persisted_policy != "follow-profile" or engine.get_window_policy() != "follow-profile"
        ):
            print(f"📦 Restoring persisted window policy on startup: {persisted_policy}", flush=True)
            engine.set_window_policy(persisted_policy, source="daemon-startup (persisted choice)")
        elif persisted_status.get("enabled"):
            engine.set_persistence(True, source="daemon-startup")

        if engine.get_effective_window_mode() in ("floating", "scrolling"):
            try:
                engine._apply_window_policy(force=True)
            except Exception as _e:
                _debug(f"startup window-policy apply failed: {_e}")

        if not stop_event.is_set():
            if persisted_mode and persisted_mode != "omarchy":
                restore_persisted_profile(engine, stop_event=stop_event)
            elif persisted_mode == "omarchy":
                engine._write_state("omarchy", 0, policy=engine.get_window_policy())
                if wait_for_hyprland(timeout=30.0, stop_event=stop_event):
                    engine.apply_fixed_bindings()
            else:
                if persisted_status.get("enabled"):
                    cur_mode = engine.get_state().get("mode") or "windows"
                    engine.set_persistence(True, profile=cur_mode)
                if wait_for_hyprland(timeout=30.0, stop_event=stop_event):
                    engine.apply_fixed_bindings()

        persisted_titlebars = engine.get_persisted_titlebars()
        if persisted_titlebars is not None and not stop_event.is_set():
            try:
                label = "enabled" if persisted_titlebars else "disabled"
                print(f"📦 Restoring persisted window titlebars on startup: {label}", flush=True)
                engine.set_titlebars(persisted_titlebars, sync_persistence=False)
            except Exception as _e:
                _debug(f"startup titlebars apply failed: {_e}")

        if not stop_event.is_set():
            worker = threading.Thread(target=_watch_hyprland_socket2, args=(engine, stop_event), daemon=True)
            worker.start()

        while not stop_event.is_set():
            stop_event.wait(1.0)
    except KeyboardInterrupt:
        stop_event.set()
    finally:
        print("\n🛑 Shutting down OmniPal Engine daemon; restoring Hyprland keybindings...", flush=True)
        cleanup()
        print("✅ Restored successfully. Exiting cleanly.", flush=True)
