#!/usr/bin/env python3
"""
OmniPal Automated Unit Tests
Tests schema consistency, state management, profile parsing, and plugin compliance.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Reference checkout of the Omarchy repo used by the reference-dependent
# tests (qmllint, default-bind collisions, fixed-entry freeness). Point
# OMARCHY_REF at any clone (CI checks out omacom/omarchy); the historical
# default is the maintainer's local reference clone.
def _resolve_omarchy_ref() -> Path:
    for cand in (
        os.environ.get("OMARCHY_REF"),
        "/usr/share/omarchy",
        os.environ.get("OMARCHY_PATH"),
        "/workspace/ref/omarchy",
    ):
        if cand and Path(cand).is_dir():
            return Path(cand)
    return Path("/usr/share/omarchy")


OMARCHY_REF = _resolve_omarchy_ref()

import shutil as _shutil
# Test isolation: by default, unit tests prepend tests/fakebin to PATH so tests
# run safely in CI or without altering the developer's live Hyprland desktop.
# Set OMNIPAL_FAKE_HYPRCTL=0 to run tests against the live running compositor.
if not _shutil.which("hyprctl") or os.environ.get("OMNIPAL_FAKE_HYPRCTL") != "0":
    os.environ["PATH"] = str(Path(__file__).resolve().parent / "fakebin") + os.pathsep + os.environ.get("PATH", "")
if not os.environ.get("XDG_RUNTIME_DIR") or not os.path.isdir(os.environ["XDG_RUNTIME_DIR"]):
    os.environ["XDG_RUNTIME_DIR"] = tempfile.mkdtemp(prefix="omnipal-test-")

# Isolate both config and run directories before loading engine to prevent mutating host desktop state
_GLOBAL_TEST_CONFIG_DIR = tempfile.TemporaryDirectory()
os.environ["OMNIPAL_CONFIG_DIR"] = _GLOBAL_TEST_CONFIG_DIR.name
_GLOBAL_TEST_RUN_DIR = tempfile.TemporaryDirectory()
os.environ["OMNIPAL_RUN_DIR"] = _GLOBAL_TEST_RUN_DIR.name
os.environ["OMNIPAL_DRY_RUN"] = "1"

import engine.engine as engine_module
from engine.engine import OmniPalEngine, format_combo
# NOTE(structure): engine internals moved to the engine.omnipal package;
# monkeypatch seams now target the namespace where names are looked up.
from engine.omnipal import core as _engine_core
from scripts.check_consistency import check_consistency

def _ensure_global_test_env():
    global _GLOBAL_TEST_CONFIG_DIR, _GLOBAL_TEST_RUN_DIR
    if _GLOBAL_TEST_CONFIG_DIR is None:
        _GLOBAL_TEST_CONFIG_DIR = tempfile.TemporaryDirectory()
    if _GLOBAL_TEST_RUN_DIR is None:
        _GLOBAL_TEST_RUN_DIR = tempfile.TemporaryDirectory()
    os.environ["OMNIPAL_CONFIG_DIR"] = _GLOBAL_TEST_CONFIG_DIR.name
    os.environ["OMNIPAL_RUN_DIR"] = _GLOBAL_TEST_RUN_DIR.name
    os.environ["OMNIPAL_DRY_RUN"] = "1"
    engine_module._resolve_run_dir()
    # The durable layout ledger lives in the (shared) test config dir; clear
    # it between tests so one test's workspace bookkeeping cannot leak.
    try:
        (Path(_GLOBAL_TEST_CONFIG_DIR.name) / "workspace_layouts_ledger.json").unlink(missing_ok=True)
    except OSError:
        pass

def setUpModule():
    _ensure_global_test_env()

def tearDownModule():
    global _GLOBAL_TEST_CONFIG_DIR, _GLOBAL_TEST_RUN_DIR
    os.environ.pop("OMNIPAL_CONFIG_DIR", None)
    os.environ.pop("OMNIPAL_RUN_DIR", None)
    os.environ.pop("OMNIPAL_DRY_RUN", None)
    if _GLOBAL_TEST_CONFIG_DIR:
        _GLOBAL_TEST_CONFIG_DIR.cleanup()
        _GLOBAL_TEST_CONFIG_DIR = None
    if _GLOBAL_TEST_RUN_DIR:
        _GLOBAL_TEST_RUN_DIR.cleanup()
        _GLOBAL_TEST_RUN_DIR = None

class BaseOmniTestCase(unittest.TestCase):
    """Base test case ensuring test isolation and preventing desktop environment leakage."""
    def setUp(self):
        super().setUp()
        _ensure_global_test_env()

    def tearDown(self):
        super().tearDown()
        _ensure_global_test_env()

class TestOmniPal(BaseOmniTestCase):
    def setUp(self):
        super().setUp()
        self.engine = OmniPalEngine(PROJECT_ROOT)

    def tearDown(self):
        super().tearDown()
        if hasattr(self.engine, "_last_summon_proc") and self.engine._last_summon_proc:
            try:
                self.engine._last_summon_proc.wait(timeout=0.2)
            except Exception:
                pass

    def test_schema_and_profile_consistency(self):
        """Validates that all profiles and plugins strictly adhere to specs."""
        self.assertTrue(check_consistency(PROJECT_ROOT))

    def test_format_combo(self):
        """Verifies modifier string formatting into standard Hyprland combos."""
        self.assertEqual(format_combo("ALT", "F4"), "ALT + F4")
        self.assertEqual(format_combo("SUPER", "Left"), "SUPER + LEFT")
        self.assertEqual(format_combo("SUPER SHIFT", "s"), "SUPER + SHIFT + S")
        self.assertEqual(format_combo("SUPER CTRL", "q"), "SUPER + CTRL + Q")
        self.assertEqual(format_combo("SUPER ALT", "d"), "SUPER + ALT + D")
        self.assertEqual(format_combo("SUPER", "comma"), "SUPER + COMMA")
        self.assertEqual(format_combo("SUPER", "slash"), "SUPER + SLASH")

    def test_profiles_loaded(self):
        """Ensures all default profiles are registered."""
        self.assertIn("omarchy", self.engine.profiles)
        self.assertIn("windows", self.engine.profiles)
        self.assertIn("mac", self.engine.profiles)

    def test_cheatsheet_generation(self):
        """Checks cheatsheet data extraction from single source of truth."""
        win_sheet = self.engine.cheatsheet("windows")
        self.assertGreater(len(win_sheet), 0)
        self.assertTrue(any("F4" in item["key"] for item in win_sheet))
        self.assertTrue(any("I" in item["key"] for item in win_sheet))

        mac_sheet = self.engine.cheatsheet("mac")
        self.assertGreater(len(mac_sheet), 0)
        self.assertTrue(any("Q" in item["key"] for item in mac_sheet))
        self.assertTrue(any("D" in item["key"] for item in mac_sheet))
        self.assertTrue(any("snap" == item["category"] for item in mac_sheet))
        self.assertTrue(any("ALT + LEFT" in item["key"] for item in mac_sheet))
        self.assertTrue(any("ALT + Z" in item["key"] for item in mac_sheet))

    def test_all_plugins_exist(self):
        """Validates that all required Quickshell plugins exist with entry points."""
        expected_plugins = [
            "omni.mode-indicator",
            "omni.cheat-sheet",
            "omni.settings",
            "omni.snap-feedback",
            "omni.overview",
            "omni.cascade-badges",
        ]
        plugins_dir = PROJECT_ROOT / "plugins"
        for p_name in expected_plugins:
            p_path = plugins_dir / p_name
            self.assertTrue(p_path.exists(), f"Missing plugin directory: {p_name}")
            manifest = p_path / "manifest.json"
            self.assertTrue(manifest.exists(), f"Missing manifest.json for: {p_name}")
            with open(manifest, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(data.get("schemaVersion"), 1)
            self.assertEqual(data.get("id"), p_name)
            for ep_type, ep_file in data.get("entryPoints", {}).items():
                self.assertTrue((p_path / ep_file).exists(), f"Entry point {ep_file} not found in {p_name}")

    def test_cascade_badges_model_and_qml_safety(self):
        """Executes omni.cascade-badges/Model.js in Node.js and checks QML safety contracts."""
        plugin_dir = PROJECT_ROOT / "plugins" / "omni.cascade-badges"
        model_file = plugin_dir / "Model.js"
        svc_qml = (plugin_dir / "CascadeBadges.qml").read_text(encoding="utf-8")
        badge_qml = (plugin_dir / "BadgeWindow.qml").read_text(encoding="utf-8")

        self.assertIn("WlrLayer.Bottom", badge_qml)
        self.assertIn("Text.PlainText", badge_qml)
        self.assertIn("badgeSize: 42", badge_qml)
        self.assertIn("width: 28", badge_qml)
        self.assertIn("height: 28", badge_qml)
        self.assertNotIn("Style.font.xs", badge_qml)
        self.assertIn("omni-profile", svc_qml)
        self.assertIn("--no-warp", svc_qml)
        self.assertNotIn("hyprctl", svc_qml)
        self.assertNotIn("Hyprland.dispatch", svc_qml)

        js_code = f"""
        const fs = require('fs');
        const vm = require('vm');
        const content = fs.readFileSync('{model_file}', 'utf-8').replace('.pragma library', '');
        const ctx = {{}};
        vm.createContext(ctx);
        vm.runInContext(content, ctx);

        if (ctx.normalizeWindowAddress('address:0xAbC123') !== '0xAbC123') throw new Error('addr norm');
        if (ctx.normalizeWindowAddress('bad;rm -rf') !== '') throw new Error('bad addr');
        const cands = ctx.iconCandidates('', 'antigravity-app');
        if (cands[0] !== 'antigravity-app' || !cands.includes('antigravity')) throw new Error('cands: ' + JSON.stringify(cands));

        const mon = {{ x: 0, y: 0, width: 2560, height: 1440, reservedLeft: 0, reservedTop: 26, reservedRight: 0, reservedBottom: 0 }};
        const clients = [
          {{ address: '0x1', cls: 'google-chrome', title: 'Chrome', workspaceId: 1, at: [393, 143], size: [1582, 989], floating: true, focusHistoryID: 3 }},
          {{ address: '0x2', cls: 'chatgpt', title: 'ChatGPT', workspaceId: 1, at: [441, 191], size: [1582, 989], floating: true, focusHistoryID: 2 }},
          {{ address: '0x3', cls: 'command-code', title: 'Code', workspaceId: 1, at: [489, 239], size: [1582, 989], floating: true, focusHistoryID: 1 }},
          {{ address: '0x4', cls: 'antigravity-app', title: 'AGY', workspaceId: 1, at: [537, 287], size: [1582, 989], floating: true, focusHistoryID: 0 }},
          {{ address: '0x5', cls: 'polkit-gnome', title: 'Auth', workspaceId: 1, at: [600, 300], size: [400, 260], floating: true, focusHistoryID: 4 }},
          {{ address: '0x6', cls: 'tiny', title: 'Tiny', workspaceId: 1, at: [600, 300], size: [100, 80], floating: true, focusHistoryID: 5 }},
          {{ address: '0x7', cls: 'edge-win', title: 'Edge', workspaceId: 1, at: [960, 200], size: [1590, 800], floating: true, focusHistoryID: 6 }},
          {{ address: '0x8', cls: 'tiled-win', title: 'Tiled', workspaceId: 1, at: [0, 26], size: [1200, 1400], floating: false, focusHistoryID: 7 }},
        ];
        const badges = ctx.computeBadges(clients, mon, 1);
        if (badges.length !== 4) throw new Error('expected 4 badges, got ' + badges.length);
        const byAddr = Object.fromEntries(badges.map(b => [b.address, b]));
        if (byAddr['0x1'].x !== 1983 || byAddr['0x1'].y !== 145) throw new Error('0x1 pos: ' + JSON.stringify(byAddr['0x1']));
        if (byAddr['0x4'].x !== 2127 || byAddr['0x4'].y !== 289 || !byAddr['0x4'].focused) throw new Error('0x4 pos: ' + JSON.stringify(byAddr['0x4']));

        const fsRes = ctx.computeBadges(clients.concat([{{ address: '0x9', cls: 'mpv', workspaceId: 1, at: [0, 0], size: [2560, 1440], floating: true, fullscreen: 2 }}]), mon, 1);
        if (fsRes.length !== 0) throw new Error('fullscreen should hide badges');

        const samePos = [
          {{ address: '0xa', cls: 'a', workspaceId: 1, at: [400, 200], size: [800, 600], floating: true, focusHistoryID: 0 }},
          {{ address: '0xb', cls: 'b', workspaceId: 1, at: [400, 200], size: [800, 600], floating: true, focusHistoryID: 1 }},
        ];
        const nudged = ctx.computeBadges(samePos, mon, 1);
        if (nudged.length !== 2 || nudged[0].y === nudged[1].y) throw new Error('collision nudge failed: ' + JSON.stringify(nudged));
        """
        res = subprocess.run(["node", "-e", js_code], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"Node execution error: {res.stderr}")

    def test_window_action_focus_raises_floating_window(self):
        """window_action('focus', ...) focuses and raises floating windows to top, with fallback."""
        from unittest.mock import patch
        e = self.engine
        dispatches = []
        evals = []

        def fake_dispatch(lua_cmd, legacy_args):
            dispatches.append((lua_cmd, legacy_args))
            return True

        def fake_eval(lua_code):
            evals.append(lua_code)
            return True

        with patch.object(e, "_hypr_dispatch", side_effect=fake_dispatch), \
             patch.object(e, "_eval_lua", side_effect=fake_eval):
            self.assertTrue(e.window_action("focus", "0x55ca01e262a0"))

        self.assertEqual(len(dispatches), 1)
        self.assertEqual(dispatches[0][0], 'hl.dsp.focus({ window = "address:0x55ca01e262a0" })')
        self.assertEqual(dispatches[0][1], ["focuswindow", "address:0x55ca01e262a0"])
        self.assertEqual(len(evals), 1)
        self.assertIn('hl.get_window("address:0x55ca01e262a0")', evals[0])
        self.assertIn("w.floating", evals[0])
        self.assertIn('alter_zorder({ mode = "top", window = w })', evals[0])

        # Fallback to _hypr_dispatch alter_zorder when _eval_lua returns False
        dispatches.clear()
        with patch.object(e, "_hypr_dispatch", side_effect=fake_dispatch), \
             patch.object(e, "_eval_lua", return_value=False):
            self.assertTrue(e.window_action("focus", "0x55ca01e262a0"))
        self.assertEqual(len(dispatches), 2)
        self.assertIn('alter_zorder({ mode = "top", window = "address:0x55ca01e262a0" })', dispatches[1][0])
        self.assertEqual(dispatches[1][1], ["alterzorder", "top,address:0x55ca01e262a0"])

        # When focus itself fails, do not raise
        evals.clear()
        with patch.object(e, "_hypr_dispatch", return_value=False), \
             patch.object(e, "_eval_lua", side_effect=fake_eval):
            self.assertFalse(e.window_action("focus", "0x55ca01e262a0"))
        self.assertEqual(evals, [])

        # no_warp=True uses atomic _eval_lua with cursor.no_warps guard and restore
        evals.clear()
        dispatches.clear()
        with patch.object(e, "_hypr_dispatch", side_effect=fake_dispatch), \
             patch.object(e, "_eval_lua", side_effect=fake_eval):
            self.assertTrue(e.window_action("focus", "0x55ca01e262a0", no_warp=True))
        self.assertEqual(dispatches, [])
        self.assertEqual(len(evals), 1)
        self.assertIn('hl.get_config("cursor.no_warps")', evals[0])
        self.assertIn("no_warps = true", evals[0])
        self.assertIn("pcall(function()", evals[0])
        self.assertIn("hl.dsp.focus", evals[0])
        self.assertIn("alter_zorder", evals[0])
        self.assertIn("no_warps = prev", evals[0])

        # Fallback to _hypr_dispatch when _eval_lua fails in no_warp mode
        dispatches.clear()
        with patch.object(e, "_hypr_dispatch", side_effect=fake_dispatch), \
             patch.object(e, "_eval_lua", return_value=False):
            self.assertTrue(e.window_action("focus", "0x55ca01e262a0", no_warp=True))
        self.assertEqual(len(dispatches), 2)
        self.assertEqual(dispatches[0][1], ["focuswindow", "address:0x55ca01e262a0"])

    def test_hard_stop_compliance(self):
        """Ensures that engine runtime state files are strictly confined to tmpfs (/run/user/)."""
        from engine.engine import _resolve_run_dir, STATE_FILE, OVERLAY_FILE, RUN_DIR
        orig_run_dir = os.environ.pop("OMNIPAL_RUN_DIR", None)
        try:
            default_dir = _resolve_run_dir()
            expected_base = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
            self.assertEqual(str(default_dir), str(Path(expected_base) / "omnipal"))
        finally:
            _ensure_global_test_env()
        self.assertTrue(str(RUN_DIR).startswith("/run/user/") or str(RUN_DIR).startswith(tempfile.gettempdir()) or "/tmp" in str(RUN_DIR))
        self.assertTrue(str(STATE_FILE).startswith("/run/user/") or str(STATE_FILE).startswith(tempfile.gettempdir()) or "/tmp" in str(STATE_FILE))
        self.assertTrue(str(OVERLAY_FILE).startswith("/run/user/") or str(OVERLAY_FILE).startswith(tempfile.gettempdir()) or "/tmp" in str(OVERLAY_FILE))
        # Ensure no configuration directories are referenced as write targets
        self.assertNotIn(".config/hypr", str(STATE_FILE))
        self.assertNotIn("shell.json", str(STATE_FILE))

    def test_snap_execution(self):
        """Validates that snap method writes to snap.json in tmpfs and dispatches correctly."""
        from engine.engine import SNAP_FILE
        success = self.engine.snap("left")
        self.assertTrue(success)
        self.assertTrue(SNAP_FILE.exists())
        with open(SNAP_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data.get("zone"), "left")
        if hasattr(self.engine, "_last_summon_proc") and self.engine._last_summon_proc:
            try:
                self.engine._last_summon_proc.wait(timeout=0.5)
            except Exception:
                pass

    def test_benchmark_metrics(self):
        """Verifies benchmark latency execution and reporting structure."""
        metrics = self.engine.benchmark()
        self.assertIn("parse_ms", metrics)
        self.assertIn("switch_windows_ms", metrics)
        self.assertIn("switch_mac_ms", metrics)
        self.assertIn("restore_ms", metrics)
        self.assertIn("state_write_ms", metrics)
        self.assertIs(metrics.get("dry_run"), True)

    def test_doctor_diagnostics(self):
        """Validates doctor diagnostic engine reports structured health metrics."""
        diag = self.engine.doctor()
        self.assertIn("healthy", diag)
        self.assertIn("version", diag)
        self.assertIn("daemon", diag)
        self.assertIn("socket2", diag)
        self.assertIn("state", diag)
        self.assertIn("overlay", diag)
        self.assertIn("consistency", diag)
        self.assertTrue(diag["consistency"])

    def test_idempotent_switch_and_restore(self):
        """Ensures that repeated switch and restore calls remain idempotent and safe."""
        for _ in range(3):
            self.assertTrue(self.engine.switch_mode("windows"))
            state = self.engine.get_state()
            self.assertEqual(state["mode"], "windows")
            self.assertEqual(state["active_bindings_count"], len(self.engine.profiles["windows"]["bindings"]))

        for _ in range(2):
            self.assertTrue(self.engine.restore())
            state = self.engine.get_state()
            self.assertEqual(state["mode"], "omarchy")
            self.assertEqual(state["active_bindings_count"], 0)

    def test_snap_extended_zones(self):
        """Validates all new snap layout zones: center, thirds, and two-thirds."""
        from engine.engine import SNAP_FILE
        extended_zones = [
            "center",
            "third-left",
            "third-right",
            "two-thirds-left",
            "two-thirds-right"
        ]
        eval_codes = []
        original_eval = self.engine._eval_lua
        try:
            self.engine._eval_lua = lambda code: (eval_codes.append(code) or True)
            for zone in extended_zones:
                success = self.engine.snap(zone)
                if hasattr(self.engine, "_last_summon_proc") and self.engine._last_summon_proc:
                    try:
                        self.engine._last_summon_proc.wait(timeout=0.5)
                    except Exception:
                        pass
                self.assertTrue(success, f"Snap zone {zone} failed")
                self.assertTrue(SNAP_FILE.exists())
                with open(SNAP_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.assertEqual(data.get("zone"), zone)
            
            # Verify that Lua code contains geometry calculations
            self.assertEqual(len(eval_codes), len(extended_zones))
            self.assertTrue(any("math.floor(rw * 0.6)" in code for code in eval_codes))
            self.assertTrue(any("0.333" in code for code in eval_codes))
            self.assertTrue(any("0.667" in code for code in eval_codes))
        finally:
            self.engine._eval_lua = original_eval

    def test_snap_layouts_flyout(self):
        """Validates that snap('layouts') triggers the interactive flyout and records state."""
        from engine.engine import SNAP_FILE
        success = self.engine.snap("layouts")
        if hasattr(self.engine, "_last_summon_proc") and self.engine._last_summon_proc:
            try:
                self.engine._last_summon_proc.wait(timeout=0.5)
            except Exception:
                pass
        self.assertTrue(success)
        self.assertTrue(SNAP_FILE.exists())
        with open(SNAP_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data.get("zone"), "layouts")
        self.assertTrue(data.get("interactive"))

    def test_user_custom_profiles(self):
        """Validates user custom profile loading, overriding, cycling order, and validation."""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp_dir:
            user_dir = Path(tmp_dir)
            # 1. Create a brand new custom profile 'gnome'
            gnome_file = user_dir / "gnome.json"
            gnome_data = {
                "id": "gnome",
                "name": "GNOME 模式",
                "description": "User custom GNOME bindings",
                "bindings": [
                    {"action": "file_manager", "mod": "CTRL ALT", "key": "e"}
                ]
            }
            with open(gnome_file, "w", encoding="utf-8") as f:
                json.dump(gnome_data, f)

            # 2. Create an override profile for 'windows'
            win_override_file = user_dir / "windows.json"
            win_override_data = {
                "id": "windows",
                "name": "Windows (Custom Overridden)",
                "description": "Overridden windows profile",
                "bindings": [
                    {"action": "lock_screen", "mod": "SUPER", "key": "l"}
                ]
            }
            with open(win_override_file, "w", encoding="utf-8") as f:
                json.dump(win_override_data, f)

            user_engine = OmniPalEngine(PROJECT_ROOT, user_profiles_dir=user_dir)
            profiles_meta = {p["id"]: p for p in user_engine.list_profiles()}

            self.assertIn("gnome", user_engine.profiles)
            self.assertEqual(profiles_meta["gnome"]["source"], "user")
            self.assertFalse(profiles_meta["gnome"]["override"])

            self.assertIn("windows", user_engine.profiles)
            self.assertEqual(profiles_meta["windows"]["source"], "user")
            self.assertTrue(profiles_meta["windows"]["override"])
            self.assertEqual(user_engine.profiles["windows"]["name"], "Windows (Custom Overridden)")

            # Test dynamic cycling order: omarchy -> windows -> mac -> gnome -> omarchy
            user_engine.switch_mode("omarchy")
            self.assertEqual(user_engine.cycle_mode(), "windows")
            self.assertEqual(user_engine.cycle_mode(), "mac")
            self.assertEqual(user_engine.cycle_mode(), "gnome")
            self.assertEqual(user_engine.cycle_mode(), "omarchy")

            # Test consistency checker passes on valid user profiles
            self.assertTrue(check_consistency(PROJECT_ROOT, user_profiles_dir=user_dir))

            # 3. Add an invalid profile and ensure consistency check catches it
            invalid_file = user_dir / "bad.json"
            with open(invalid_file, "w", encoding="utf-8") as f:
                json.dump({
                    "id": "bad",
                    "name": "Bad Profile",
                    "bindings": [{"action": "non_existent_action_xyz", "mod": "SUPER", "key": "x"}]
                }, f)
            self.assertFalse(check_consistency(PROJECT_ROOT, user_profiles_dir=user_dir))

    def test_display_metadata_and_reverse_cycle(self):
        """Validates display metadata presence and reverse mode cycling."""
        profiles = {p["id"]: p for p in self.engine.list_profiles()}
        self.assertIn("windows", profiles)
        self.assertIn("display", profiles["windows"])
        self.assertEqual(profiles["windows"]["display"].get("icon"), "⊞")
        self.assertEqual(profiles["windows"]["display"].get("brief"), "WIN")
        self.assertEqual(profiles["windows"]["display"].get("color"), "#3892d6")

        self.assertIn("mac", profiles)
        self.assertEqual(profiles["mac"]["display"].get("icon"), "◆")

        self.assertIn("omarchy", profiles)
        self.assertEqual(profiles["omarchy"]["display"].get("icon"), "⊡")
        self.assertEqual(set(profiles), {"windows", "mac", "omarchy"})

        # Test state includes display
        self.engine.switch_mode("windows")
        state = self.engine.get_state()
        self.assertEqual(state.get("display", {}).get("icon"), "⊞")

        # Test reverse cycle: windows -> omarchy -> mac -> windows
        self.assertEqual(self.engine.cycle_mode(reverse=True), "omarchy")
        self.assertEqual(self.engine.cycle_mode(reverse=True), "mac")
        self.assertEqual(self.engine.cycle_mode(reverse=True), "windows")

    def test_rollback_on_eval_failure(self):
        """Verifies that engine rolls back to clean state when Hyprland eval fails."""
        original_eval = self.engine._eval_lua
        try:
            # Force eval to return False to simulate Hyprland error
            self.engine._eval_lua = lambda code: False
            success = self.engine.switch_mode("windows")
            self.assertFalse(success)
            state = self.engine.get_state()
            # Must roll back to baseline omarchy mode
            self.assertEqual(state["mode"], "omarchy")
            self.assertEqual(state["active_bindings_count"], 0)
        finally:
            self.engine._eval_lua = original_eval

    def test_restore_failure_retains_overlay_and_state(self):
        """A failed compositor restore must remain retryable without losing tracking."""
        from engine.engine import OVERLAY_FILE
        overlay = [{"action": "window_close", "combo": "ALT + F4", "name": "Close Window"}]
        self.engine._write_active_overlay(overlay)
        self.engine._write_state("windows", len(overlay))
        original_eval = self.engine._eval_lua
        try:
            self.engine._eval_lua = lambda code: False
            self.assertFalse(self.engine.restore())
            self.assertTrue(OVERLAY_FILE.exists())
            self.assertEqual(self.engine.get_state().get("mode"), "windows")

            self.engine._eval_lua = lambda code: True
            self.assertTrue(self.engine.restore())
            self.assertFalse(OVERLAY_FILE.exists())
            self.assertEqual(self.engine.get_state().get("mode"), "omarchy")
        finally:
            self.engine._eval_lua = original_eval

    def test_restore_reload_failure_retains_overlay_and_floating_state(self):
        """A successful Lua restore must not report success until policy reload succeeds."""
        from engine.engine import APPLIED_WINDOW_MODE_FILE, OVERLAY_FILE

        overlay = [{"action": "window_close", "combo": "ALT + F4", "name": "Close Window"}]
        self.engine._write_active_overlay(overlay)
        self.engine._write_state("windows", len(overlay))
        self.engine._set_applied_window_mode("floating")

        original_eval = self.engine._eval_lua
        original_reload = self.engine._reload_config_only
        try:
            self.engine._eval_lua = lambda code: True
            self.engine._eval_lua_strict = lambda code: False
            self.engine._reload_config_only = lambda: False
            self.assertFalse(self.engine.restore())
            self.assertTrue(OVERLAY_FILE.exists())
            self.assertEqual(APPLIED_WINDOW_MODE_FILE.read_text(encoding="utf-8"), "floating")
            self.assertEqual(self.engine.get_state().get("mode"), "windows")

            self.engine._reload_config_only = lambda: True
            self.assertTrue(self.engine.restore())
            self.assertFalse(OVERLAY_FILE.exists())
            self.assertEqual(APPLIED_WINDOW_MODE_FILE.read_text(encoding="utf-8"), "tiled")
            self.assertEqual(self.engine.get_state().get("mode"), "omarchy")
        finally:
            self.engine._eval_lua = original_eval
            self.engine._reload_config_only = original_reload

    def test_compositor_mutation_dry_run(self):
        """Tests can execute Engine code without sending Lua to the live compositor."""
        from unittest.mock import patch
        with patch("engine.omnipal.hypr_ipc.subprocess.run", side_effect=AssertionError("live eval attempted")):
            self.assertTrue(self.engine._eval_lua("hl.unbind('SUPER + X')"))

    def test_snap_model_and_dimensions(self):
        """Validates that SnapFeedback Model and QML define two-stage navigation and dimension calculations."""
        model_file = PROJECT_ROOT / "plugins" / "omni.snap-feedback" / "Model.js"
        self.assertTrue(model_file.exists())
        content = model_file.read_text(encoding="utf-8")
        self.assertIn("calculateBox", content)
        self.assertIn("dim:", content)
        self.assertIn("loadSchemaJson", content)

        qml_file = PROJECT_ROOT / "plugins" / "omni.snap-feedback" / "SnapFeedback.qml"
        self.assertTrue(qml_file.exists())
        qml_content = qml_file.read_text(encoding="utf-8")
        self.assertIn("focusedTemplateIndex", qml_content)
        self.assertIn("focusedSlotIndex", qml_content)
        self.assertIn("infoPill", qml_content)
        self.assertIn("Key_1", qml_content)
        self.assertIn("Key_Left", qml_content)
        self.assertIn("effectiveTemplates", qml_content)
        self.assertIn("currentReserved", qml_content)

    def test_snap_layouts_single_source_of_truth(self):
        """Validates that schema/snap_layouts.json is the single source of truth for zones and templates."""
        from engine.engine import SNAP_LAYOUTS_FILE
        schema_file = PROJECT_ROOT / "schema" / "snap_layouts.json"
        self.assertTrue(schema_file.exists())
        with open(schema_file, "r", encoding="utf-8") as f:
            schema_data = json.load(f)
        
        self.assertIn("zones", schema_data)
        self.assertIn("templates", schema_data)
        self.assertGreaterEqual(len(schema_data["zones"]), 15)
        self.assertEqual(len(schema_data["templates"]), 6)

        # Verify engine loaded from schema and wrote to tmpfs
        zones = self.engine.get_snap_zones()
        layouts = self.engine.get_snap_layouts()
        self.assertEqual(len(zones), len(schema_data["zones"]))
        self.assertEqual(len(layouts), len(schema_data["templates"]))
        # Construction is read-only; the HUD cache is written lazily when a
        # snap actually summons the HUD (or explicitly on demand).
        self.engine._write_snap_layouts_cache()
        self.assertTrue(SNAP_LAYOUTS_FILE.exists())
        cached = json.loads(SNAP_LAYOUTS_FILE.read_text(encoding="utf-8"))
        self.assertEqual(len(cached["templates"]), len(schema_data["templates"]))

    def test_snap_unfloat_restore(self):
        """Validates that snap('restore') safely un-floats window back into tiling tree instead of forcing coordinates."""
        eval_codes = []
        original_eval = self.engine._eval_lua
        try:
            self.engine._eval_lua = lambda code: (eval_codes.append(code) or True)
            self.engine.snap("restore")
            self.assertEqual(len(eval_codes), 1)
            code = eval_codes[0]
            # Must check if window is floating and toggle float back to tiling
            self.assertIn("w.floating", code)
            self.assertIn("hl.dsp.window.float", code)
            self.assertIn("toggle", code)
        finally:
            self.engine._eval_lua = original_eval

    def test_snap_no_hud_flag(self):
        """Validates that snap with no_hud=True does not spawn shell summon process."""
        self.engine._last_summon_proc = None
        success = self.engine.snap("right", no_hud=True)
        self.assertTrue(success)
        self.assertIsNone(self.engine._last_summon_proc)

    def test_resolve_run_dir_precedence(self):
        """Validates that _resolve_run_dir honors OMNIPAL_RUN_DIR > XDG_RUNTIME_DIR > /run/user/<uid>."""
        from engine.engine import _resolve_run_dir
        orig_run_dir = os.environ.get("OMNIPAL_RUN_DIR")
        orig_xdg = os.environ.get("XDG_RUNTIME_DIR")
        try:
            # 1. Custom OMNIPAL_RUN_DIR
            os.environ["OMNIPAL_RUN_DIR"] = "/tmp/custom_omnipal_test"
            self.assertEqual(str(_resolve_run_dir()), "/tmp/custom_omnipal_test")

            # 2. Fallback to XDG_RUNTIME_DIR
            os.environ.pop("OMNIPAL_RUN_DIR", None)
            os.environ["XDG_RUNTIME_DIR"] = "/tmp/mock_xdg"
            self.assertEqual(str(_resolve_run_dir()), "/tmp/mock_xdg/omnipal")

            # 3. Fallback to /run/user/<uid>/omnipal
            os.environ.pop("XDG_RUNTIME_DIR", None)
            self.assertEqual(str(_resolve_run_dir()), f"/run/user/{os.getuid()}/omnipal")
        finally:
            if orig_xdg is not None:
                os.environ["XDG_RUNTIME_DIR"] = orig_xdg
            else:
                os.environ.pop("XDG_RUNTIME_DIR", None)
            _ensure_global_test_env()

    def test_verify_overlay_bindings(self):
        """Verifies that verify_overlay_bindings correctly detects missing vs present bindings."""
        import subprocess
        # In omarchy mode, always returns True
        self.engine._write_state("omarchy", 0)
        self.assertTrue(self.engine.verify_overlay_bindings())

        # In windows mode with no overlay file, returns False
        self.engine._write_state("windows", 10)
        from engine.engine import OVERLAY_FILE
        if OVERLAY_FILE.exists():
            OVERLAY_FILE.unlink()
        self.assertFalse(self.engine.verify_overlay_bindings())

        # Write mock overlay
        self.engine._write_active_overlay([
            {"action": "window_close", "combo": "ALT + F4", "name": "Close Window"}
        ])

        # Mock hyprctl binds -j returning matching or missing description
        orig_run = subprocess.run
        try:
            class MockCompletedProcess:
                def __init__(self, stdout):
                    self.stdout = stdout
                    self.returncode = 0

            # Missing description
            subprocess.run = lambda *args, **kwargs: MockCompletedProcess('[{"description": "Other Action"}]')
            self.assertFalse(self.engine.verify_overlay_bindings())

            # Present description
            subprocess.run = lambda *args, **kwargs: MockCompletedProcess('[{"description": "Close Window"}]')
            self.assertTrue(self.engine.verify_overlay_bindings())
        finally:
            subprocess.run = orig_run
            self.engine.restore()

class TestPersistenceManager(BaseOmniTestCase):
    """Validates the opt-in profile persistence isolated via OMNIPAL_CONFIG_DIR."""

    def setUp(self):
        super().setUp()
        self._tmp_dir = tempfile.TemporaryDirectory()
        os.environ["OMNIPAL_CONFIG_DIR"] = self._tmp_dir.name
        self.engine = OmniPalEngine(PROJECT_ROOT)
        self.persist_path = Path(self._tmp_dir.name) / "persistence.json"
        # Neutralize live Hyprland eval side effects for persistence flows.
        self._orig_eval = self.engine._eval_lua
        self.engine._eval_lua = lambda code: True

    def tearDown(self):
        self.engine._eval_lua = self._orig_eval
        self._tmp_dir.cleanup()
        super().tearDown()

    def test_default_state_is_enabled(self):
        """Fresh environment defaults to enabled persistence to remember last configuration across reboots."""
        status = self.engine.get_persistence_status()
        self.assertTrue(status["enabled"])
        self.assertIsNone(status["profile"])
        self.assertIsNone(status["window_policy"])
        self.assertIsNone(status["updated_at"])
        self.assertEqual(status["path"], str(self.persist_path))
        self.assertFalse(self.persist_path.exists(), "惰性写入：首次配置变更前不强行创建文件")
        self.assertIsNone(self.engine.get_persisted_profile())
        self.assertIsNone(self.engine.get_persisted_window_policy())

    def test_enable_disable_and_invalid_profile(self):
        """Enable/disable round-trip, window policy stored, rejection of unknown profiles."""
        self.assertTrue(self.engine.set_persistence(True, "mac", "floating"))
        status = self.engine.get_persistence_status()
        self.assertTrue(status["enabled"])
        self.assertEqual(status["profile"], "mac")
        self.assertIsNotNone(status["updated_at"])
        self.assertTrue(self.persist_path.exists())
        self.assertEqual(status["window_policy"], "floating")
        self.assertEqual(json.loads(self.persist_path.read_text(encoding="utf-8"))["window_policy"], "floating")
        self.assertEqual(self.engine.get_persisted_profile(), "mac")
        self.assertEqual(self.engine.get_persisted_window_policy(), "floating")

        # Illegal profile must be refused without touching the stored state
        self.assertFalse(self.engine.set_persistence(True, "nonexistent_bogus"))
        status = self.engine.get_persistence_status()
        self.assertTrue(status["enabled"])
        self.assertEqual(status["profile"], "mac")

        self.assertTrue(self.engine.set_persistence(False))
        status = self.engine.get_persistence_status()
        self.assertFalse(status["enabled"])
        self.assertIsNone(status["profile"])
        self.assertIsNone(status["window_policy"])
        self.assertIsNone(self.engine.get_persisted_profile())
        self.assertIsNone(self.engine.get_persisted_window_policy())

    def test_switch_mode_autosync(self):
        """switch_mode must mirror into persistence.json when persistence is enabled."""
        self.assertTrue(self.engine.switch_mode("windows"))
        status = self.engine.get_persistence_status()
        self.assertTrue(status["enabled"])
        self.assertEqual(status["profile"], "windows")
        self.assertEqual(self.engine.get_persisted_profile(), "windows")

        self.assertTrue(self.engine.switch_mode("mac"))
        self.assertEqual(self.engine.get_persistence_status()["profile"], "mac")

        self.assertTrue(self.engine.switch_mode("omarchy"))
        self.assertEqual(self.engine.get_persistence_status()["profile"], "omarchy")

        # Disabled persistence stays fully inert during switches
        self.assertTrue(self.engine.set_persistence(False))
        self.assertTrue(self.engine.switch_mode("windows"))
        self.assertIsNone(self.engine.get_persisted_profile())

    def test_enable_without_profile_uses_active_mode(self):
        """Enabling with no explicit profile persists the currently active mode."""
        self.assertTrue(self.engine.switch_mode("mac"))
        self.assertTrue(self.engine.set_persistence(True))
        self.assertEqual(self.engine.get_persistence_status()["profile"], "mac")

    def test_restore_autosyncs_persistence(self):
        """Direct restore (CLI/bar/settings path) must mirror omarchy into persistence.json."""
        self.assertTrue(self.engine.switch_mode("windows"))
        self.assertEqual(self.engine.get_persisted_profile(), "windows")

        self.assertTrue(self.engine.restore())
        self.assertEqual(self.engine.get_state().get("mode"), "omarchy")
        self.assertEqual(self.engine.get_persistence_status()["profile"], "omarchy")
        self.assertEqual(self.engine.get_persisted_profile(), "omarchy")
        self.assertEqual(
            json.loads(self.persist_path.read_text(encoding="utf-8"))["profile"],
            "omarchy",
        )

        # Disabled persistence stays inert during restore
        self.assertTrue(self.engine.set_persistence(False))
        self.assertTrue(self.engine.switch_mode("windows"))
        self.assertTrue(self.engine.restore())
        self.assertIsNone(self.engine.get_persisted_profile())
        self.assertFalse(self.engine.get_persistence_status()["enabled"])

    def test_titlebars_persistence(self):
        """set_titlebars and toggle_titlebars must mirror into persistence.json."""
        self.assertIsNone(self.engine.get_persisted_titlebars())
        self.assertTrue(self.engine.set_titlebars(True))
        self.assertTrue(self.engine.get_persisted_titlebars())
        data = json.loads(self.persist_path.read_text(encoding="utf-8"))
        self.assertTrue(data.get("titlebars"))

        self.assertTrue(self.engine.set_titlebars(False))
        self.assertFalse(self.engine.get_persisted_titlebars())
        data = json.loads(self.persist_path.read_text(encoding="utf-8"))
        self.assertFalse(data.get("titlebars"))

        new_st = self.engine.toggle_titlebars()
        self.assertTrue(new_st)
        self.assertTrue(self.engine.get_persisted_titlebars())

    def test_restore_can_skip_persistence_sync(self):
        """Daemon shutdown restore must not overwrite the last chosen persisted profile."""
        self.assertTrue(self.engine.switch_mode("windows"))
        self.assertEqual(self.engine.get_persisted_profile(), "windows")

        self.assertTrue(self.engine.restore(sync_persistence=False))
        self.assertEqual(self.engine.get_state().get("mode"), "omarchy")
        self.assertEqual(self.engine.get_persisted_profile(), "windows")
        self.assertEqual(
            json.loads(self.persist_path.read_text(encoding="utf-8"))["profile"],
            "windows",
        )

    def test_enable_snapshots_current_over_stale_persisted(self):
        """persist enable without --profile prefers live mode over a stale persisted profile."""
        self.assertTrue(self.engine.set_persistence(True, "windows", "tiled"))
        # Simulate a restore that failed to sync (or sync_persistence=False), leaving stale profile.
        self.assertTrue(self.engine.restore(sync_persistence=False))
        self.assertEqual(self.engine.get_state().get("mode"), "omarchy")
        self.assertEqual(self.engine.get_persisted_profile(), "windows")

        self.assertTrue(self.engine.set_persistence(True))
        self.assertEqual(self.engine.get_persistence_status()["profile"], "omarchy")
        self.assertEqual(self.engine.get_persisted_profile(), "omarchy")

    def test_env_config_dir_isolation(self):
        """OMNIPAL_CONFIG_DIR must fully isolate every persistence read/write."""
        self.assertTrue(self.engine.set_persistence(True, "windows"))
        self.assertTrue(self.persist_path.exists())

        with tempfile.TemporaryDirectory() as other_dir:
            os.environ["OMNIPAL_CONFIG_DIR"] = other_dir
            status = self.engine.get_persistence_status()
            self.assertEqual(status["path"], str(Path(other_dir) / "persistence.json"))
            self.assertFalse((Path(other_dir) / "persistence.json").exists())
            self.assertIsNone(self.engine.get_persisted_profile())
        os.environ["OMNIPAL_CONFIG_DIR"] = self._tmp_dir.name
        self.assertEqual(self.engine.get_persisted_profile(), "windows")

    def test_reboot_restoration_across_clean_tmpfs(self):
        """Simulate reboot: tmpfs state wiped, engine reconstructs the persisted mode."""
        self.assertTrue(self.engine.switch_mode("windows"))
        self.assertEqual(self.engine.get_persisted_profile(), "windows")
        self.engine.restore()
        self.engine.set_persistence(True, "windows")

        with tempfile.TemporaryDirectory() as fresh_run_dir:
            orig_run_dir_env = os.environ.get("OMNIPAL_RUN_DIR")
            os.environ["OMNIPAL_RUN_DIR"] = fresh_run_dir
            engine_module._resolve_run_dir()
            try:
                self.assertFalse(engine_module.STATE_FILE.exists())
                fresh_engine = OmniPalEngine(PROJECT_ROOT)
                self.assertEqual(fresh_engine.get_persisted_profile(), "windows")
            finally:
                if orig_run_dir_env is not None:
                    os.environ["OMNIPAL_RUN_DIR"] = orig_run_dir_env
                else:
                    os.environ.pop("OMNIPAL_RUN_DIR", None)
                engine_module._resolve_run_dir()

    def test_stored_window_policy_is_kept_and_restored(self):
        """No startup migration: a stored global policy survives and is honoured (follow-profile restored)."""
        from engine.engine import STATE_FILE
        self.assertFalse(hasattr(self.engine, "migrate_legacy_window_policy"))
        self.persist_path.write_text(json.dumps({"enabled": True, "profile": "windows", "window_policy": "floating"}), encoding="utf-8")
        STATE_FILE.write_text(json.dumps({"mode": "windows", "window_policy": "floating"}), encoding="utf-8")
        state = self.engine.get_state()
        self.assertEqual(state["window_policy"], "floating")
        self.assertEqual(state["effective_window_mode"], "floating")
        self.assertEqual(self.engine.get_persisted_window_policy(), "floating")
        self.assertEqual(json.loads(self.persist_path.read_text(encoding="utf-8"))["window_policy"], "floating")
        STATE_FILE.write_text(json.dumps({"mode": "omarchy", "window_policy": "follow-profile"}), encoding="utf-8")
        self.engine.window_policy = "follow-profile"

class TestWindowPolicyAndModeIndicator(BaseOmniTestCase):
    """Validates window policy management, state synchronization, and Mode Indicator UI architecture."""

    def setUp(self):
        super().setUp()
        # Pretend a compositor socket exists so window-policy paths run without a live Hyprland (CI)
        from unittest.mock import patch
        fd, sock_path = tempfile.mkstemp(prefix="omnipal-fake-socket2-")
        os.close(fd)
        self._fake_sock = Path(sock_path)
        self._sock_patch = patch.object(_engine_core, "find_socket2_path", return_value=self._fake_sock)
        self._sock_patch.start()
        self.engine = OmniPalEngine(PROJECT_ROOT)
        # Neutralize live Hyprland eval side effects
        self._orig_eval = self.engine._eval_lua
        self.engine._eval_lua = lambda code: True

    def tearDown(self):
        self.engine._eval_lua = self._orig_eval
        self._sock_patch.stop()
        self._fake_sock.unlink(missing_ok=True)
        super().tearDown()

    def test_window_policy_api_and_stats_removed(self):
        """Global policy API is back; usage-stats API stays removed."""
        for present in ("set_window_policy", "get_window_policy", "get_persisted_window_policy"):
            self.assertTrue(hasattr(self.engine, present), present)
        for gone in ("get_stats", "reset_stats", "record_switch", "record_snap", "record_action", "_record_stat",
                     "migrate_legacy_window_policy"):
            self.assertFalse(hasattr(self.engine, gone), gone)
        state = self.engine.get_state()
        self.assertIn("window_policy", state)
        self.assertIn("effective_window_mode", state)

    def test_set_window_policy_overrides_and_follows(self):
        """tiled/floating override every mode's window_mode; follow-profile hands it back."""
        try:
            self.assertTrue(self.engine.switch_mode("windows"))
            self.assertTrue(self.engine.set_window_policy("floating"))
            st = self.engine.get_state()
            self.assertEqual(st["window_policy"], "floating")
            self.assertEqual(st["effective_window_mode"], "floating")
            self.assertEqual(self.engine.get_persistence_status()["window_policy"], "floating")
            # survives a mode switch
            self.assertTrue(self.engine.switch_mode("mac"))
            self.assertEqual(self.engine.get_state()["window_policy"], "floating")
            self.assertTrue(self.engine.set_window_policy("tiled"))
            self.assertEqual(self.engine.get_state()["effective_window_mode"], "tiled")
            self.assertTrue(self.engine.set_window_policy("scrolling"))
            self.assertEqual(self.engine.get_state()["window_policy"], "scrolling")
            self.assertEqual(self.engine.get_state()["effective_window_mode"], "scrolling")
            self.assertEqual(self.engine.get_persistence_status()["window_policy"], "scrolling")
            self.assertTrue(self.engine.set_window_policy("follow-profile"))
            self.assertEqual(self.engine.get_state()["effective_window_mode"], "floating")  # mac's own
            self.assertFalse(self.engine.set_window_policy("bogus"))
            self.assertEqual(self.engine.get_window_policy(), "follow-profile")
        finally:
            self.engine.set_window_policy("follow-profile")
            self.engine.restore()

    def test_rejected_policy_rolls_back(self):
        self.engine.set_window_policy("follow-profile")
        orig = self.engine._apply_window_policy
        self.engine._apply_window_policy = lambda *a, **k: False
        try:
            self.assertFalse(self.engine.set_window_policy("floating"))
            self.assertEqual(self.engine.get_window_policy(), "follow-profile")
        finally:
            self.engine._apply_window_policy = orig

    def test_tiled_disables_float_rules_without_reload(self):
        from engine.engine import APPLIED_WINDOW_MODE_FILE
        self.engine._write_state("windows", 1)
        APPLIED_WINDOW_MODE_FILE.write_text("floating", encoding="utf-8")
        self.engine._saved_workspace_layouts = {"1": "dwindle"}
        calls = []
        orig = (self.engine._reload_config_only, self.engine._eval_lua_strict, _engine_core.find_socket2_path)
        try:
            with tempfile.TemporaryDirectory() as tmp_state:
                self.engine._reload_config_only = lambda timeout=3.0: calls.append("reload") or True
                self.engine._eval_lua_strict = lambda code: calls.append(code) or True
                _engine_core.find_socket2_path = lambda: Path("/")
                with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp_state}):
                    self.assertTrue(self.engine._apply_window_policy(force=True))
            self.assertNotIn("reload", calls)
            self.assertTrue(any('o.workspace_mode({ workspace = "1", mode = "dwindle" })' in c for c in calls))
            self.assertEqual(self.engine._get_applied_window_mode(), "tiled")
        finally:
            self.engine._reload_config_only, self.engine._eval_lua_strict, _engine_core.find_socket2_path = orig
            self.engine._saved_workspace_layouts = {}
            self.engine._write_state("omarchy", 0)
            APPLIED_WINDOW_MODE_FILE.write_text("tiled", encoding="utf-8")

    def test_follow_profile_reads_profile_window_mode(self):
        self.assertEqual(self.engine.get_effective_window_mode("mac"), "floating")
        self.assertEqual(self.engine.get_effective_window_mode("windows"), "tiled")
        self.engine.profiles["windows"]["window_mode"] = "floating"
        self.assertEqual(self.engine.get_effective_window_mode("windows"), "floating")
        self.assertEqual(self.engine.window_modes_by_profile()["windows"], "floating")
        self.assertEqual(self.engine.get_effective_window_mode("windows", "tiled"), "tiled")
        self.assertEqual(self.engine.get_effective_window_mode("mac", "follow-profile"), "floating")

    def test_follow_profile_effective_mode(self):
        """Each mode's own window_mode decides: floating on mac, tiled elsewhere."""

        self.assertTrue(self.engine.switch_mode("windows"))
        state = self.engine.get_state()
        self.assertEqual(state.get("effective_window_mode"), "tiled")

        self.assertTrue(self.engine.switch_mode("mac"))
        state = self.engine.get_state()
        self.assertEqual(state.get("effective_window_mode"), "floating")

        self.assertTrue(self.engine.switch_mode("omarchy"))
        state = self.engine.get_state()
        self.assertEqual(state.get("effective_window_mode"), "tiled")

    def test_policy_preserved_on_switch_and_restore(self):
        """A stored global policy is kept across switch and restore."""
        from engine.engine import STATE_FILE
        STATE_FILE.write_text(json.dumps({"mode": "omarchy", "window_policy": "floating"}), encoding="utf-8")
        try:
            self.assertTrue(self.engine.switch_mode("windows"))
            self.assertEqual(self.engine.get_state()["effective_window_mode"], "floating")
            self.assertEqual(json.loads(STATE_FILE.read_text(encoding="utf-8"))["window_policy"], "floating")
            self.assertTrue(self.engine.restore())
            self.assertEqual(self.engine.get_state()["window_policy"], "floating")
        finally:
            self.engine.set_window_policy("follow-profile")

    def test_display_metadata_persistence_in_state(self):
        """Verifies that state.json includes display metadata (icon, brief, color) for Mode Indicator."""
        self.assertTrue(self.engine.switch_mode("windows"))
        state = self.engine.get_state()
        self.assertIn("display", state)
        self.assertEqual(state["display"].get("icon"), "⊞")
        self.assertEqual(state["display"].get("brief"), "WIN")
        self.assertEqual(state["display"].get("color"), "#3892d6")

        self.assertTrue(self.engine.switch_mode("mac"))
        state = self.engine.get_state()
        self.assertEqual(state["display"].get("icon"), "◆")
        self.assertEqual(state["display"].get("brief"), "MAC")

        self.assertTrue(self.engine.restore())
        state = self.engine.get_state()
        self.assertEqual(state["display"].get("icon"), "⊡")
        self.assertEqual(state["display"].get("brief"), "OMA")

    def test_cli_window_policy_commands(self):
        """window-policy show + set <follow-profile|tiled|floating>; aliases, window-mode and stats stay removed."""
        bin_path = str(PROJECT_ROOT / "bin" / "omni-profile")
        env = dict(os.environ, OMNIPAL_DRY_RUN="1")
        p1 = subprocess.run([bin_path, "window-policy"], capture_output=True, text=True, env=env)
        self.assertEqual(p1.returncode, 0, p1.stderr)
        self.assertIn("OmniPal 窗口策略", p1.stdout)
        self.assertIn("(mac): 浮动", p1.stdout)

        p2 = subprocess.run([bin_path, "window-policy", "--json"], capture_output=True, text=True, env=env)
        self.assertEqual(p2.returncode, 0, p2.stderr)
        data = json.loads(p2.stdout)
        self.assertIn(data["window_policy"], ("follow-profile", "tiled", "floating", "scrolling"))
        self.assertIn("overridden", data)
        self.assertIn("effective_window_mode", data)
        self.assertEqual(data["window_modes"]["mac"], "floating")
        self.assertEqual(data["window_modes"]["windows"], "tiled")

        src = (PROJECT_ROOT / "bin" / "omni-profile").read_text(encoding="utf-8")
        self.assertIn('WINDOW_POLICY_CHOICES = ["follow-profile", "tiled", "scrolling", "floating"]', src)
        self.assertIn('p_p_enable.add_argument("--policy", choices=WINDOW_POLICY_CHOICES', src)
        self.assertIn("窗口策略: ⚠️ 已覆盖：全局", src)  # doctor warning
        self.assertIn("window-policy set follow-profile", src)
        self.assertNotIn("_warn_deprecated_alias", src)
        self.assertNotIn("DEPRECATED_POLICY_SUBCOMMANDS", src)

        for removed in (["window-mode"], ["window-policy", "tiled"], ["window-policy", "float"],
                        ["window-policy", "follow-profile"], ["window-policy", "follow"],
                        ["window-policy", "set", "float"], ["window-policy", "set", "follow"],
                        ["window-policy", "set", "tile"], ["stats"], ["stats", "--reset"],
                        ["persist", "enable", "--policy", "float"]):
            p = subprocess.run([bin_path, *removed], capture_output=True, text=True, env=env)
            self.assertNotEqual(p.returncode, 0, removed)

    def test_mode_indicator_model_helpers(self):
        """Model.js resolves policy names/effective mode; follow-profile reads each mode's window_mode."""
        content = (PROJECT_ROOT / "plugins" / "omni.mode-indicator" / "Model.js").read_text(encoding="utf-8")
        for present in ("effectiveWindowMode", "DEFAULT_POLICIES", "normalizePolicy", "computeEffectiveMode", "resolvePolicyName"):
            self.assertIn(present, content)
        self.assertNotIn('"name": "跟随",', content)

    def test_mode_indicator_model_execution_in_node(self):
        """Executes Model.js in Node.js to strictly test pure logic functions and fallback counts."""
        model_file = PROJECT_ROOT / "plugins" / "omni.mode-indicator" / "Model.js"
        js_code = f"""
        const fs = require('fs');
        const vm = require('vm');
        const content = fs.readFileSync('{model_file}', 'utf-8').replace('.pragma library', '');
        const ctx = {{}};
        vm.createContext(ctx);
        vm.runInContext(content, ctx);

        // Verify fallback profiles count
        const profs = ctx.fallbackProfiles();
        const win = profs.find(p => p.id === 'windows');
        const mac = profs.find(p => p.id === 'mac');
        if (!win || typeof win.bindings_count !== 'number' || win.bindings_count <= 0) throw new Error('windows binding count invalid: ' + (win ? win.bindings_count : null));
        if (!mac || typeof mac.bindings_count !== 'number' || mac.bindings_count <= 0) throw new Error('mac binding count invalid: ' + (mac ? mac.bindings_count : null));

        // Effective window mode follows each mode's window_mode
        if (ctx.effectiveWindowMode('mac', []) !== 'floating') throw new Error('mac != floating');
        if (ctx.effectiveWindowMode('windows', []) !== 'tiled') throw new Error('windows != tiled');
        if (ctx.effectiveWindowMode('windows', [{{id: 'windows', window_mode: 'floating'}}]) !== 'floating') throw new Error('window_mode ignored');
        if (ctx.effectiveWindowMode(null, null) !== 'tiled') throw new Error('null != tiled');
        // Global policy overrides; follow-profile defers to the mode
        if (ctx.computeEffectiveMode('floating', 'windows', []) !== 'floating') throw new Error('floating override');
        if (ctx.computeEffectiveMode('tiled', 'mac', []) !== 'tiled') throw new Error('tiled override');
        if (ctx.computeEffectiveMode('follow-profile', 'mac', []) !== 'floating') throw new Error('follow mac');
        if (ctx.normalizePolicy('') !== 'follow-profile') throw new Error('empty -> follow-profile');
        if (ctx.resolvePolicyName('follow-profile') !== '跟随模式') throw new Error('glossary name');
        """
        res = subprocess.run(["node", "-e", js_code], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"Node execution error: {res.stderr}")

    def test_mode_indicator_qml_and_ipc_structure(self):
        """Validates that BarWidget.qml is a native qs.Ui Panel with window policy controls and IPC."""
        qml_file = PROJECT_ROOT / "plugins" / "omni.mode-indicator" / "BarWidget.qml"
        self.assertTrue(qml_file.exists())
        content = qml_file.read_text(encoding="utf-8")
        self.assertIn("import qs.Ui", content)
        self.assertIn("KeyboardPanel", content)
        self.assertIn("BarIconButton", content)
        self.assertIn("IpcHandler", content)
        self.assertNotIn("ShellIpc", content)  # plugins standardize on Quickshell IpcHandler
        self.assertNotIn("PopupCard", content)
        self.assertIn("effectiveWindowMode", content)
        self.assertIn("compositorConnected", content)
        self.assertIn("effPolicyBadge", content)
        self.assertIn("getEffectiveWindowMode", content)
        for present in ("windowPolicy", "policyOptions", "setPolicy", "getWindowPolicy(): string",
                        "setWindowPolicy(policy: string): void", "policyOverridden", "已覆盖 · ",
                        '"omni-profile", "window-policy", "set", norm', '"scrolling"', "policyBase", '"当前"'):
            self.assertIn(present, content, present)
        for gone in ("切换下一模式", 'run: "cycle"'):
            self.assertNotIn(gone, content, gone)
        self.assertIn("closePanel", content)
        self.assertIn("panelOpen", content)

    def test_mode_indicator_manifest(self):
        """Validates manifest compliance and metadata."""
        manifest_file = PROJECT_ROOT / "plugins" / "omni.mode-indicator" / "manifest.json"
        self.assertTrue(manifest_file.exists())
        with open(manifest_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["schemaVersion"], 1)
        self.assertEqual(data["id"], "omni.mode-indicator")
        self.assertEqual(data["entryPoints"]["barWidget"], "BarWidget.qml")

    def test_floating_window_policy_enforcement(self):
        """Validates that _apply_window_policy delegates floating/scrolling/tiled to o.workspace_mode."""
        from engine.omnipal import paths as _paths
        e = OmniPalEngine(PROJECT_ROOT)
        with tempfile.TemporaryDirectory() as tmp_state:
            fd, sock_path = tempfile.mkstemp(prefix="omnipal-fake-sock-")
            os.close(fd)
            orig_sock = _engine_core.find_socket2_path
            _engine_core.find_socket2_path = lambda: Path(sock_path)
            evals = []
            strict_evals = []
            e._eval_lua = lambda code: evals.append(code) or True
            e._eval_lua_strict = lambda code: strict_evals.append(code) or True
            e.get_active_workspace_info = lambda: {"id": 1}
            e._default_workspace_layout = lambda: "dwindle"
            e._ensure_hyprbars_if_floating = lambda: None
            try:
                with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp_state}):
                    e._write_state("mac", 0)
                    self.assertTrue(e._apply_window_policy(force=True))
                    self.assertEqual(e._get_applied_window_mode(), "floating")
                    self.assertTrue(any('o.workspace_mode({ workspace = "1", mode = "floating" })' in c for c in evals))
                    lua_file = Path(tmp_state) / "omarchy" / "workspace-layouts" / "1.lua"
                    self.assertTrue(lua_file.exists())
                    self.assertIn('mode = "floating"', lua_file.read_text(encoding="utf-8"))
                    self.assertEqual(e._saved_workspace_layouts, {"1": "dwindle"})
                    self.assertFalse((_paths.RUN_DIR / "floated_by_omnipal.json").exists())

                    e._write_state("windows", 0)
                    self.assertTrue(e._apply_window_policy(force=True))
                    self.assertEqual(e._get_applied_window_mode(), "tiled")
                    self.assertTrue(any('o.workspace_mode({ workspace = "1", mode = "dwindle" })' in c for c in strict_evals))
                    self.assertFalse(lua_file.exists())
                    self.assertEqual(e._saved_workspace_layouts, {})
                    e._write_state("omarchy", 0)
            finally:
                _engine_core.find_socket2_path = orig_sock
                Path(sock_path).unlink(missing_ok=True)

    def test_special_window_classification(self):
        """Verifies exclusion and classification of PiP, scratchpad, micro-windows, and dialogs."""
        # 1. Picture-in-Picture
        self.assertTrue(engine_module.is_pip_window("google-chrome", "Picture-in-Picture"))
        self.assertTrue(engine_module.is_pip_window("firefox", "Video - Picture in picture"))
        self.assertTrue(engine_module.is_pip_window("pip", "Some Player"))
        self.assertTrue(engine_module.is_pip_window("firefox-pip", "Player"))
        self.assertFalse(engine_module.is_pip_window("pipewire-pulse", "Audio Settings"))
        self.assertFalse(engine_module.is_pip_window("google-chrome", "Google Search"))

        # 2. Scratchpad / special workspace
        self.assertTrue(engine_module.is_scratchpad_workspace("special:scratchpad", None))
        self.assertTrue(engine_module.is_scratchpad_workspace("special", None))
        self.assertTrue(engine_module.is_scratchpad_workspace("1", -98))
        self.assertTrue(engine_module.is_scratchpad_workspace("-99", None))
        self.assertFalse(engine_module.is_scratchpad_workspace("1", 1))
        self.assertFalse(engine_module.is_scratchpad_workspace("", None))

        # 3. Dialogs / prompts / popups
        for kw in ("polkit", "pinentry", "portal", "calc", "about", "dialog", "prompt", "steam_app_", "wlogout", "rofi"):
            self.assertTrue(engine_module.is_dialog_window(f"my-{kw}-app", "Window"), f"Failed for {kw} in class")
            self.assertTrue(engine_module.is_dialog_window("normal-app", f"Title with {kw}"), f"Failed for {kw} in title")
        self.assertFalse(engine_module.is_dialog_window("antigravity", "Coding session"))

        # 4. Micro-window
        self.assertTrue(engine_module.is_micro_window([150, 100]))
        self.assertTrue(engine_module.is_micro_window([250, 400]))
        self.assertTrue(engine_module.is_micro_window([800, 150]))
        self.assertFalse(engine_module.is_micro_window([800, 600]))
        self.assertFalse(engine_module.is_micro_window(None))

        # 5. Combined is_special_window
        # PiP -> skip=True, is_dialog=False
        skip, is_dlg = engine_module.is_special_window(cls_name="pip", title="Player")
        self.assertTrue(skip)
        self.assertFalse(is_dlg)

        # Scratchpad -> skip=True, is_dialog=False
        skip, is_dlg = engine_module.is_special_window(cls_name="alacritty", ws_name="special:term")
        self.assertTrue(skip)
        self.assertFalse(is_dlg)

        # Micro-window -> skip=True, is_dialog=False
        skip, is_dlg = engine_module.is_special_window(cls_name="alacritty", size=[100, 100])
        self.assertTrue(skip)
        self.assertFalse(is_dlg)

        # Dialog -> skip=False, is_dialog=True
        skip, is_dlg = engine_module.is_special_window(cls_name="polkit-agent", title="Auth Required")
        self.assertFalse(skip)
        self.assertTrue(is_dlg)

        # Normal window -> skip=False, is_dialog=False
        skip, is_dlg = engine_module.is_special_window(cls_name="firefox", title="Documentation", ws_name="2", ws_id=2, size=[1200, 800])
        self.assertFalse(skip)
        self.assertFalse(is_dlg)

    def test_scrolling_delegation_and_lua_sync_only_on_success(self):
        """scrolling policy uses o.workspace_mode and only writes .lua state after Lua succeeds."""
        e = OmniPalEngine(PROJECT_ROOT)
        with tempfile.TemporaryDirectory() as tmp_state:
            fd, sock_path = tempfile.mkstemp(prefix="omnipal-fake-sock-")
            os.close(fd)
            orig_sock = _engine_core.find_socket2_path
            _engine_core.find_socket2_path = lambda: Path(sock_path)
            e.get_active_workspace_info = lambda: {"id": 2}
            e._default_workspace_layout = lambda: "dwindle"
            lua_file = Path(tmp_state) / "omarchy" / "workspace-layouts" / "2.lua"
            try:
                with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp_state}):
                    # 1. Compositor Lua fails -> .lua file must NOT be written, saved layout rolled back
                    e._eval_lua = lambda code: False
                    e._write_state("windows", 0, policy="scrolling")
                    self.assertFalse(e._apply_window_policy(force=True))
                    self.assertFalse(lua_file.exists())
                    self.assertNotIn("2", e._saved_workspace_layouts)

                    # 2. Compositor Lua succeeds -> .lua file written and state persisted
                    evals = []
                    e._eval_lua = lambda code: evals.append(code) or True
                    self.assertTrue(e._apply_window_policy(force=True))
                    self.assertTrue(any('o.workspace_mode({ workspace = "2", mode = "scrolling" })' in c for c in evals))
                    self.assertTrue(lua_file.exists())
                    self.assertIn('mode = "scrolling"', lua_file.read_text(encoding="utf-8"))
                    self.assertEqual(e._saved_workspace_layouts.get("2"), "dwindle")

                    # 3. Restore keeps global scrolling policy; follow-profile/teardown restores layout and removes .lua
                    e._eval_lua_strict = lambda code: True
                    self.assertTrue(e.restore(sync_persistence=False))
                    self.assertTrue(lua_file.exists())
                    self.assertTrue(e.set_window_policy("follow-profile", sync_persistence=False))
                    self.assertFalse(lua_file.exists())
                    self.assertEqual(e._saved_workspace_layouts, {})
            finally:
                _engine_core.find_socket2_path = orig_sock
                Path(sock_path).unlink(missing_ok=True)

    def test_no_openwindow_cascade_and_no_floated_file(self):
        """Daemon must not run legacy openwindow>> cascade logic or write floated_by_omnipal.json."""
        daemon_src = (PROJECT_ROOT / "engine" / "omnipal" / "daemon.py").read_text(encoding="utf-8")
        self.assertNotIn("openwindow>>", daemon_src)
        self.assertNotIn("floated_by_omnipal", daemon_src)
        self.assertFalse(hasattr(self.engine, "_float_existing_windows"))
        self.assertFalse(hasattr(self.engine, "_apply_golden_cascade_geometry"))
        self.assertFalse(hasattr(self.engine, "_unfloat_existing_windows"))
        self.assertFalse(hasattr(self.engine, "_save_floated_addrs"))
        self.assertFalse(hasattr(self.engine, "_disable_float_rules"))

    def test_restore_and_teardown_restore_all_saved_workspaces(self):
        """restore()/teardown() restore every modified workspace, even when another workspace is active."""
        e = OmniPalEngine(PROJECT_ROOT)
        with tempfile.TemporaryDirectory() as tmp_state:
            layouts = Path(tmp_state) / "omarchy" / "workspace-layouts"
            layouts.mkdir(parents=True)
            (layouts / "1.lua").write_text('o.workspace_mode({ workspace = "1", mode = "floating" })\n', encoding="utf-8")
            (layouts / "3.lua").write_text('o.workspace_mode({ workspace = "3", mode = "floating" })\n', encoding="utf-8")
            e._saved_workspace_layouts = {"1": "dwindle", "3": "scrolling"}
            e._set_applied_window_mode("floating")
            e._default_workspace_layout = lambda: "dwindle"
            e.get_active_workspace_info = lambda: {"id": 2}
            strict_calls = []
            e._eval_lua = lambda code: True
            e._eval_lua_strict = lambda code: strict_calls.append(code) or True
            with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp_state}):
                e.window_policy = "floating"
                self.assertTrue(e.teardown())
            self.assertTrue(strict_calls)
            self.assertIn('workspace = "1", mode = "dwindle"', strict_calls[0])
            self.assertIn('workspace = "3", mode = "scrolling"', strict_calls[0])
            self.assertFalse((layouts / "1.lua").exists())
            self.assertIn('mode = "scrolling"', (layouts / "3.lua").read_text(encoding="utf-8"))
            self.assertEqual(e._saved_workspace_layouts, {})
            self.assertEqual(e._get_applied_window_mode(), "tiled")

    def test_qml_syntax_via_qmllint(self):
        """Lints every plugin QML against the Omarchy shell (qs.*) + Quickshell stubs."""
        qmllint_bin = os.environ.get("QMLLINT", "")
        if not qmllint_bin and os.path.exists("/usr/lib/qt6/bin/qmllint"):
            qmllint_bin = "/usr/lib/qt6/bin/qmllint"
        if not qmllint_bin:
            qmllint_bin = shutil.which("qmllint") or ""
        if not qmllint_bin:
            self.skipTest("qmllint not installed on system")
        shells = [os.environ.get("OMARCHY_SHELL", ""), str(OMARCHY_REF / "shell"),
                  "/usr/share/omarchy/shell"]
        if not any(s and os.path.isdir(os.path.join(s, "Commons")) for s in shells):
            self.skipTest("Omarchy shell source (qs.Commons/qs.Ui) not available")
        env = dict(os.environ, QMLLINT=qmllint_bin)
        p = subprocess.run(["bash", str(PROJECT_ROOT / "scripts" / "qmllint.sh")],
                           capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 0, f"qmllint failed: {p.stdout}{p.stderr}")

    def test_corrupted_state_policy_recovery(self):
        """Engine recovers safely when state.json is corrupted or holds a legacy policy value."""
        from engine.engine import STATE_FILE
        orig_state_text = STATE_FILE.read_text(encoding="utf-8") if STATE_FILE.exists() else None
        try:
            for raw in ("[1, 2, 3]", "NOT_VALID_JSON{{{",
                        json.dumps({"mode": "omarchy", "window_policy": "bogus"})):
                STATE_FILE.write_text(raw, encoding="utf-8")
                self.engine.window_policy = "follow-profile"
                self.assertEqual(self.engine.get_effective_window_mode(), "tiled")
                st = self.engine.get_state()
                self.assertEqual(st.get("effective_window_mode"), "tiled")
        finally:
            if orig_state_text is not None:
                STATE_FILE.write_text(orig_state_text, encoding="utf-8")
            elif STATE_FILE.exists():
                STATE_FILE.unlink()

    def test_snap_with_target_address(self):
        """Verifies that snap accepts target_address and records it in snap.json."""
        from engine.engine import SNAP_FILE
        test_addr = "0x12345678abcd"
        self.engine.snap("left", target_address=test_addr, no_hud=True)
        self.assertTrue(SNAP_FILE.exists())
        data = json.loads(SNAP_FILE.read_text(encoding="utf-8"))
        self.assertEqual(data.get("zone"), "left")
        self.assertEqual(data.get("target_window"), test_addr)

    def test_snap_layouts_target_window_record(self):
        """Verifies that snap layouts records target_window (either cursor-detected or None)."""
        from engine.engine import SNAP_FILE
        self.engine.snap("layouts", no_hud=True)
        self.assertTrue(SNAP_FILE.exists())
        data = json.loads(SNAP_FILE.read_text(encoding="utf-8"))
        self.assertEqual(data.get("zone"), "layouts")
        self.assertTrue(data.get("interactive"))
        self.assertIn("target_window", data)

    def test_get_window_under_cursor_robustness(self):
        """Ensures get_window_under_cursor executes without crashing under arbitrary environment."""
        res = self.engine.get_window_under_cursor()
        if res is not None:
            self.assertIsInstance(res, dict)
            self.assertIn("address", res)




class TestLuaEscaping(unittest.TestCase):
    def test_lua_str_escapes_quotes_backslashes_and_newlines(self):
        from engine.engine import lua_str
        self.assertEqual(lua_str('notify-send "hi"'), '"notify-send \\"hi\\""')
        self.assertEqual(lua_str("a\\b"), '"a\\\\b"')
        self.assertEqual(lua_str("x\ny"), '"x\\ny"')
        self.assertEqual(lua_str("\x01"), '"\\001"')
        self.assertEqual(lua_str("中文"), '"中文"')

    def test_switch_mode_escapes_user_command(self):
        from engine.engine import OmniPalEngine
        engine = OmniPalEngine()
        captured = []
        engine._eval_lua = lambda code: captured.append(code) or True
        payload = 'notify-send "hi"\nend os.execute("rm -rf ~") --'
        engine.profiles["evil"] = {"bindings": [{"action": "custom_cmd_x", "mod": "SUPER", "key": "Q", "arg": payload}]}
        self.assertTrue(engine.switch_mode("evil"))
        code = captured[-1]
        self.assertIn('notify-send \\"hi\\"\\nend os.execute(\\"rm -rf ~\\") --', code)
        self.assertNotIn('"hi"\n', code)
        engine.restore()


class TestSwitchRollback(unittest.TestCase):
    """A failed switch must land the user back in the mode they had before, not the native baseline."""

    def setUp(self):
        self.engine = OmniPalEngine(PROJECT_ROOT)
        self.engine.record_switch = lambda mode_id: None

    def test_failed_switch_restores_previous_mode(self):
        self.engine._eval_lua = lambda code: True
        self.assertTrue(self.engine.switch_mode("windows"))
        self.assertEqual(self.engine.get_state().get("mode"), "windows")

        calls = []

        def flaky_eval(code):
            calls.append(code)
            # Fail only the first batch (the switch to mac); restore and re-apply succeed.
            return len(calls) > 1

        self.engine._eval_lua = flaky_eval
        self.assertFalse(self.engine.switch_mode("mac"))
        self.assertEqual(self.engine.get_state().get("mode"), "windows")
        combos = {r["combo"] for r in self.engine._get_active_overlay()}
        expected = {format_combo(b.get("mod", "").strip(), b["key"].strip())
                    for b in self.engine.profiles["windows"]["bindings"] if b.get("key", "").strip()}
        self.assertEqual(combos, expected)

    def test_failed_rollback_does_not_recurse(self):
        self.engine._eval_lua = lambda code: True
        self.engine.switch_mode("windows")
        calls = []
        self.engine._eval_lua = lambda code: calls.append(code) or False
        self.assertFalse(self.engine.switch_mode("mac"))
        # failed switch + cleanup unbind + restore, then one rollback attempt (same 3) and no further recursion
        self.assertLessEqual(len(calls), 6)


class TestProfileExportImport(unittest.TestCase):
    """omni-profile export/import round-trip, validation and safety guards."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.env = dict(os.environ, OMNIPAL_USER_PROFILES_DIR=str(Path(self._tmp.name) / "profiles"))
        self.cli = [sys.executable, str(PROJECT_ROOT / "bin" / "omni-profile")]

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *args, stdin=None):
        return subprocess.run(self.cli + list(args), input=stdin, capture_output=True, text=True, env=self.env)

    def test_round_trip_with_new_id(self):
        out = Path(self._tmp.name) / "win.json"
        self.assertEqual(self.run_cli("export", "windows", "-o", str(out)).returncode, 0)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertFalse(any(k.startswith("_") for k in data))
        r = self.run_cli("import", str(out), "--id", "my-win")
        self.assertEqual(r.returncode, 0, r.stderr)
        saved = json.loads((Path(self.env["OMNIPAL_USER_PROFILES_DIR"]) / "my-win.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["id"], "my-win")
        self.assertEqual(saved["bindings"], data["bindings"])

    def test_refuses_builtin_name_bad_id_and_invalid_action(self):
        out = Path(self._tmp.name) / "win.json"
        self.run_cli("export", "windows", "-o", str(out))
        self.assertNotEqual(self.run_cli("import", str(out)).returncode, 0)
        self.assertNotEqual(self.run_cli("import", "-", stdin='{"id":"Bad ID","bindings":[]}').returncode, 0)
        bad = '{"id":"b","bindings":[{"action":"no_such_action","key":"A"}]}'
        self.assertNotEqual(self.run_cli("import", "-", stdin=bad).returncode, 0)
        self.assertFalse(Path(self.env["OMNIPAL_USER_PROFILES_DIR"]).joinpath("b.json").exists())

    def test_custom_command_requires_confirmation(self):
        prof = '{"id":"cmdp","bindings":[{"action":"snap_left","mod":"SUPER","key":"F9","arg":"echo hi"}]}'
        r = self.run_cli("import", "-", stdin=prof)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("echo hi", r.stdout)
        self.assertEqual(self.run_cli("import", "-", "--yes", stdin=prof).returncode, 0)


class TestDoctorInstallCheck(unittest.TestCase):
    """doctor's installation self-check: CLI/plugin links, systemd unit, token copies, with fixes."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        self.engine = OmniPalEngine(PROJECT_ROOT)
        self.root = PROJECT_ROOT.resolve()

    def tearDown(self):
        self._tmp.cleanup()

    def _install_links(self):
        (self.home / ".local" / "bin").mkdir(parents=True)
        (self.home / ".local" / "bin" / "omni-profile").symlink_to(self.root / "bin" / "omni-profile")
        pdir = self.home / ".config" / "omarchy" / "plugins"
        pdir.mkdir(parents=True)
        for src in sorted((self.root / "plugins").glob("omni.*")):
            (pdir / src.name).symlink_to(src)
        return pdir

    def test_fresh_home_reports_missing_with_reinstall_fix(self):
        info = self.engine.check_installation(home=self.home)
        self.assertEqual(info["cli"], "missing")
        self.assertTrue(all(v == "missing" for v in info["plugins"].values()))
        self.assertTrue(info["problems"])
        self.assertTrue(all("install.sh" in p["fix"] for p in info["problems"]))

    def test_clean_install_has_no_problems(self):
        self._install_links()
        info = self.engine.check_installation(home=self.home)
        self.assertEqual(info["cli"], "ok")
        self.assertTrue(info["tokens_in_sync"])
        self.assertEqual(info["problems"], [])
        # Zero symlinks inside plugins/omni.*
        for p_dir in (self.root / "plugins").glob("omni.*"):
            self.assertEqual([p for p in p_dir.rglob("*") if p.is_symlink()], [], p_dir.name)

    def test_broken_plugin_link_detected(self):
        pdir = self._install_links()
        victim = sorted(pdir.iterdir())[0]
        victim.unlink()
        victim.symlink_to(self.home / "gone")
        info = self.engine.check_installation(home=self.home)
        self.assertEqual(info["plugins"][victim.name], "broken")
        self.assertEqual(len(info["problems"]), 1)

    def test_legacy_shared_symlink_detected_and_fixed(self):
        pdir = self._install_links()
        legacy = pdir / "shared"
        legacy.symlink_to(self.root / "plugins" / "shared")
        info = self.engine.check_installation(home=self.home, fix=False)
        self.assertTrue(any("Legacy shared symlink" in p["problem"] for p in info["problems"]))
        self.assertTrue(legacy.is_symlink())
        fixed = self.engine.check_installation(home=self.home, fix=True)
        self.assertEqual(fixed["problems"], [])
        self.assertFalse(legacy.is_symlink())

    def test_symlink_inside_plugin_dir_detected(self):
        from engine.omnipal.profiles import check_plugin_shared_files
        with tempfile.TemporaryDirectory() as tmp_root:
            tr = Path(tmp_root)
            (tr / "plugins" / "shared").mkdir(parents=True)
            (tr / "plugins" / "shared" / "I18n.js").write_text("// ok\n", encoding="utf-8")
            pdir = tr / "plugins" / "omni.demo"
            pdir.mkdir(parents=True)
            (pdir / "I18n.js").symlink_to(tr / "plugins" / "shared" / "I18n.js")
            sym_bad, sync_bad = check_plugin_shared_files(tr)
            self.assertIn("omni.demo/I18n.js", sym_bad)
            self.assertIn("omni.demo/I18n.js", sync_bad)


class TestSettingsCounts(unittest.TestCase):
    def test_settings_panel_has_no_hardcoded_mode_metadata(self):
        """Mode name/description/count come only from profiles via `omni-profile list --json`."""
        import re
        qml = (PROJECT_ROOT / "plugins" / "omni.settings" / "SettingsPanel.qml").read_text(encoding="utf-8")
        self.assertRegex(qml, r"property var modeItems:\s*\[\s*\]")
        self.assertIn('["list", "--json"]', qml)
        for mid in ("windows", "mac"):
            prof = json.loads((PROJECT_ROOT / "profiles" / f"{mid}.json").read_text(encoding="utf-8"))
            self.assertNotIn(prof["name"], qml, mid)

    def test_profile_descriptions_follow_glossary(self):
        """docs/GLOSSARY.md: Super/Space spelled in English, 贴靠 not 吸附."""
        for f in (PROJECT_ROOT / "profiles").glob("*.json"):
            desc = json.loads(f.read_text(encoding="utf-8")).get("description", "")
            for bad in ("空格", "Meta+", "Win+", "吸附", "Snap"):
                self.assertNotIn(bad, desc, f.name)


class TestAppRules(unittest.TestCase):
    """Per-app auto switching: matching, persistence and return-to-base behavior."""
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("OMNIPAL_CONFIG_DIR")
        os.environ["OMNIPAL_CONFIG_DIR"] = self._tmp.name
        self.engine = OmniPalEngine(PROJECT_ROOT)
        self.engine.restore()

    def tearDown(self):
        self.engine.restore()
        if self._old is None:
            os.environ.pop("OMNIPAL_CONFIG_DIR", None)
        else:
            os.environ["OMNIPAL_CONFIG_DIR"] = self._old
        self._tmp.cleanup()

    def test_match_kinds_and_case(self):
        rules = {"enabled": True, "rules": [
            {"class": "Code", "mode": "mac"},
            {"class": "org.gnome.", "match": "prefix", "mode": "omarchy"},
            {"class": "^jetbrains-", "match": "regex", "mode": "windows"},
            {"class": "firefox", "mode": "mac", "enabled": False},
        ]}
        m = self.engine.match_app_rule
        self.assertEqual(m("code", rules)["mode"], "mac")
        self.assertEqual(m("org.gnome.Nautilus", rules)["mode"], "omarchy")
        self.assertEqual(m("jetbrains-idea", rules)["mode"], "windows")
        self.assertIsNone(m("firefox", rules))
        self.assertIsNone(m("code", {"enabled": False, "rules": rules["rules"]}))

    def test_save_rejects_unknown_mode(self):
        with self.assertRaises(ValueError):
            self.engine.save_app_rules({"enabled": True, "rules": [{"class": "x", "mode": "nope"}]})

    def test_save_rejects_nested_quantifier_regex(self):
        # catastrophic-backtracking shapes must never reach the daemon
        for pat in ("(a+)+$", "(a+)+", "(x*)*", "(.*)+", "(?:ab+)+",
                    "(?P<n>a+)+", "a*a*", ".*.*"):
            with self.assertRaises(ValueError, msg=pat):
                self.engine.save_app_rules(
                    {"enabled": True,
                     "rules": [{"class": pat, "match": "regex", "mode": "windows"}]})

    def test_save_rejects_overlong_regex(self):
        with self.assertRaises(ValueError):
            self.engine.save_app_rules(
                {"enabled": True,
                 "rules": [{"class": "a" * 201, "match": "regex", "mode": "windows"}]})
        # exactly at the cap is fine
        self.engine.save_app_rules(
            {"enabled": True,
             "rules": [{"class": "a" * 200, "match": "regex", "mode": "windows"}]})

    def test_save_rejects_invalid_regex(self):
        with self.assertRaises(ValueError):
            self.engine.save_app_rules(
                {"enabled": True,
                 "rules": [{"class": "(unclosed", "match": "regex", "mode": "windows"}]})

    def test_legit_regex_rules_unaffected(self):
        # escaped metachars / char classes are not quantifiers; ordinary
        # patterns must keep working end to end
        rules = {"enabled": True, "rules": [
            {"class": "^jetbrains-", "match": "regex", "mode": "windows"},
            {"class": r"firefox(\.exe)?", "match": "regex", "mode": "mac"},
            {"class": "[Cc]ode|kitty", "match": "regex", "mode": "omarchy"},
            {"class": "a*b*", "match": "regex", "mode": "mac"},  # 不同原子相邻量词是线性的
        ]}
        self.engine.save_app_rules(rules)
        m = self.engine.match_app_rule
        self.assertEqual(m("jetbrains-idea")["mode"], "windows")
        self.assertEqual(m("Firefox.exe")["mode"], "mac")
        self.assertEqual(m("kitty")["mode"], "omarchy")
        self.assertEqual(m("aaabbb")["mode"], "mac")

    def test_match_bounds_long_window_class(self):
        # a pathological window class is truncated before user regexes see it:
        # matching stays prompt and still works for ordinary patterns
        rules = {"enabled": True, "rules": [
            {"class": "^a+$", "match": "regex", "mode": "windows"},
        ]}
        self.assertEqual(self.engine.match_app_rule("a" * 5000, rules)["mode"], "windows")
        self.assertIsNone(self.engine.match_app_rule("b" * 5000, rules))

    def test_switch_and_return_to_manual_mode(self):
        self.engine.save_app_rules({"enabled": True, "default_mode": None,
                                    "rules": [{"class": "code", "mode": "mac"}]})
        self.assertTrue(self.engine.switch_mode("windows"))
        self.assertEqual(self.engine.apply_app_rule("code"), "mac")
        self.assertEqual(self.engine.get_state().get("mode"), "mac")
        self.assertEqual(self.engine.apply_app_rule("kitty"), "windows")
        self.assertEqual(self.engine.get_state().get("mode"), "windows")
        self.assertIsNone(self.engine.apply_app_rule("kitty"))

    def test_manual_switch_during_rule_becomes_new_base(self):
        self.engine.save_app_rules({"enabled": True, "rules": [{"class": "code", "mode": "mac"}]})
        self.assertTrue(self.engine.switch_mode("windows"))
        self.assertEqual(self.engine.apply_app_rule("code"), "mac")
        self.assertTrue(self.engine.switch_mode("omarchy"))  # user overrides by hand inside VS Code
        self.assertIsNone(self.engine.apply_app_rule("kitty"))  # stays on omarchy, not back to windows
        self.assertEqual(self.engine.get_state().get("mode"), "omarchy")

    def test_switch_retired_mode_lists_valid_modes(self):
        with self.assertRaises(ValueError) as cm:
            self.engine.switch_mode("kde")
        msg = str(cm.exception)
        self.assertIn("removed", msg)
        for mid in ("windows", "mac", "omarchy"):
            self.assertIn(mid, msg)

    def test_migrate_retired_mode_falls_back_to_windows(self):
        import engine.engine as em
        em.write_state_json(em.STATE_FILE, {"mode": "kde", "name": "KDE", "display": {},
                                            "auto": {"mode": "kde", "return_to": "mac"}})
        em.atomic_write_json(em.persistence_file_path(), {"enabled": True, "profile": "kde"})
        em.atomic_write_json(em.app_rules_file_path(), {"enabled": True, "default_mode": "kde", "rules": [
            {"class": "dolphin", "mode": "kde"}, {"class": "code", "mode": "mac"}]})
        logs = self.engine.migrate_retired_modes()
        self.assertEqual(len(logs), 3)
        state = json.loads(em.STATE_FILE.read_text())
        self.assertEqual(state["mode"], "windows")
        self.assertNotIn("auto", state)
        self.assertEqual(self.engine.get_persistence_status()["profile"], "windows")
        rules = self.engine.load_app_rules()
        self.assertEqual(rules["default_mode"], "windows")
        self.assertEqual([r["class"] for r in rules["rules"]], ["code"])
        self.assertEqual(self.engine.migrate_retired_modes(), [])  # idempotent


class TestRulesAddCurrent(unittest.TestCase):
    """rules add/test --current read the focused window's class (via the hyprctl stub)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        fakebin = str(PROJECT_ROOT / "tests" / "fakebin")
        self.env = dict(os.environ, OMNIPAL_CONFIG_DIR=self._tmp.name,
                        PATH=fakebin + os.pathsep + os.environ.get("PATH", ""))
        self.cli = [sys.executable, str(PROJECT_ROOT / "bin" / "omni-profile"), "rules"]

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *args):
        return subprocess.run(self.cli + list(args), capture_output=True, text=True, env=self.env)

    def test_add_current_uses_focused_class(self):
        r = self.run_cli("add", "--current", "mac", "--delay", "0")
        self.assertEqual(r.returncode, 0, r.stderr)
        rules = json.loads(self.run_cli("list", "--json").stdout)["rules"]
        self.assertEqual([(x["class"], x["mode"]) for x in rules], [("fake", "mac")])
        self.assertIn("fake -> mac", self.run_cli("test", "--current", "--delay", "0").stdout)

    def test_add_without_mode_is_rejected(self):
        self.assertNotEqual(self.run_cli("add", "code").returncode, 0)
        self.assertNotEqual(self.run_cli("add", "--current", "--delay", "0").returncode, 0)


class TestCheatSheetHighlight(unittest.TestCase):
    def test_highlight_escapes_and_marks_matches(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not available")
        js = PROJECT_ROOT / "plugins" / "omni.cheat-sheet" / "CheatSheetData.js"
        script = (
            "const fs=require('fs');eval(fs.readFileSync(process.argv[1],'utf8').replace('.pragma library',''));"
            "console.log(JSON.stringify([highlightMatches('关闭 <窗口> Close','clo','#e2a03f'),highlightMatches('abc','',null)]))"
        )
        out = subprocess.run(["node", "-e", script, str(js)], capture_output=True, text=True, check=True).stdout
        a, b = json.loads(out)
        self.assertEqual(a, '关闭 &lt;窗口&gt; <b><font color="#e2a03f">Clo</font></b>se')
        self.assertEqual(b, "abc")

    def test_build_matrix_groups_merges_and_filters(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not available")
        js = PROJECT_ROOT / "plugins" / "omni.cheat-sheet" / "CheatSheetData.js"
        script = (
            "const fs=require('fs');eval(fs.readFileSync(process.argv[1],'utf8').replace('.pragma library',''));"
            "const win=[{action:'close_window',key:'ALT + F4',name:'关闭当前窗口',category:'window'}];"
            "const mac=[{action:'close_window',key:'SUPER + Q',name:'关闭当前窗口',category:'window'}];"
            "const oma=[{action:'close_window',key:'SUPER + Q / SUPER + W',name:'关闭当前窗口',category:'window'}];"
            "const all=buildMatrixGroups(win,mac,oma,'','zh');"
            "const hit=buildMatrixGroups(win,mac,oma,'F4','zh');"
            "const miss=buildMatrixGroups(win,mac,oma,'nonexistent','zh');"
            "console.log(JSON.stringify({all,hit,miss,combos:splitComboGroups('SUPER + Q / SUPER + W')}));"
        )
        out = subprocess.run(["node", "-e", script, str(js)], capture_output=True, text=True, check=True).stdout
        res = json.loads(out)
        self.assertEqual(res["all"]["count"], 1)
        row = res["all"]["groups"][0]["items"][0]
        self.assertEqual(row["winKey"], "ALT + F4")
        self.assertEqual(row["macKey"], "SUPER + Q")
        self.assertEqual(row["omaKey"], "SUPER + Q / SUPER + W")
        self.assertEqual(res["hit"]["count"], 1)
        self.assertEqual(res["miss"]["count"], 0)
        self.assertEqual(res["combos"], [["SUPER", "Q"], ["SUPER", "W"]])


class TestAppRulesExportImport(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.env = dict(os.environ, OMNIPAL_CONFIG_DIR=self._tmp.name)
        self.cli = [sys.executable, str(PROJECT_ROOT / "bin" / "omni-profile")]

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *a, stdin=None):
        return subprocess.run(self.cli + list(a), env=self.env, capture_output=True, text=True, input=stdin)

    def test_roundtrip_merge_and_skip_unknown_mode(self):
        self.assertEqual(self.run_cli("rules", "add", "code", "mac").returncode, 0)
        exported = self.run_cli("rules", "export").stdout
        self.assertIn('"code"', exported)
        bundle = json.dumps({"rules": [{"class": "code", "mode": "windows"},
                                       {"class": "kitty", "mode": "omarchy"},
                                       {"class": "x", "mode": "does-not-exist"}]})
        res = self.run_cli("rules", "import", "-", stdin=bundle)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("跳过", res.stdout)
        data = json.loads((Path(self._tmp.name) / "app_rules.json").read_text())
        modes = {r["class"]: r["mode"] for r in data["rules"]}
        self.assertEqual(modes, {"code": "windows", "kitty": "omarchy"})

    def test_replace(self):
        self.run_cli("rules", "add", "code", "mac")
        res = self.run_cli("rules", "import", "-", "--replace", stdin=json.dumps({"rules": [{"class": "kitty", "mode": "mac"}]}))
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads((Path(self._tmp.name) / "app_rules.json").read_text())
        self.assertEqual([r["class"] for r in data["rules"]], ["kitty"])

class TestForwardShortcut(unittest.TestCase):
    """mac mode forwards Super+W etc. to the app via sendshortcut."""

    def setUp(self):
        self.engine = OmniPalEngine(PROJECT_ROOT)
        self.evals, self.calls = [], []
        self.engine._eval_lua = lambda code: self.evals.append(code) or True
        self.engine._reload_hyprland = lambda: self.calls.append("reload") or True
        self.engine._write_active_overlay = lambda recs: setattr(self, "overlay", recs)
        self.engine._get_active_overlay = lambda: getattr(self, "overlay", [])
        self.engine._write_state = lambda *a, **k: None
        self.engine.record_switch = lambda *a, **k: None
        self.engine.get_persistence_status = lambda: {"enabled": False}

    def test_parse_and_terminal(self):
        from engine.engine import parse_forward, forward_for_class
        self.assertEqual(parse_forward("ctrl shift t"), (["CTRL", "SHIFT"], "T"))
        self.assertEqual(forward_for_class("CTRL W", "firefox"), (["CTRL"], "W"))
        self.assertEqual(forward_for_class("CTRL W", "Alacritty"), (["CTRL", "SHIFT"], "W"))
        self.assertEqual(forward_for_class("CTRL SHIFT T", "kitty"), (["CTRL", "SHIFT"], "T"))
        for bad in ["", "CTRL W;rm", 'CTRL "x', "C-1 W"]:
            with self.assertRaises(ValueError):
                parse_forward(bad)

    def test_mac_unbinds_native_and_quotes_lua(self):
        from engine.engine import lua_str
        self.assertTrue(self.engine.switch_mode("mac"))
        lua = self.evals[-1]
        fw = [b for b in self.overlay if b.get("native_unbound")]
        self.assertGreaterEqual(len(fw), 10)
        for b in fw:
            self.assertIn(f"hl.unbind({lua_str(b['combo'])})", lua)
        self.assertNotIn("omni-profile send", lua)  # no external process per key
        self.assertIn("if hl.dsp and hl.dsp.send_key_state and hl.timer then", lua)
        self.assertIn("hl.dispatch(hl.dsp.send_key_state({ mods = m, key = k, state = 'down' }))", lua)
        self.assertIn("hl.timer(function() hl.dispatch(hl.dsp.send_key_state({ mods = m, key = k, state = 'up' })) end, { timeout = 50, type = 'oneshot' })", lua)
        self.assertIn("hl.dispatch(hl.dsp.send_shortcut({ mods = m, key = k }))", lua)
        self.assertIn('["alacritty"] = true', lua)

    def test_bad_forward_is_skipped(self):
        prof = self.engine.profiles["mac"]
        saved = list(prof["bindings"])
        prof["bindings"] = saved + [{"mod": "SUPER", "key": "F12", "action": "forward_shortcut", "forward": 'CTRL ")os.exit('}]
        try:
            self.engine.switch_mode("mac")
        finally:
            prof["bindings"] = saved
        self.assertNotIn("os.exit", self.evals[-1])

    def test_restore_and_switch_reload_natives(self):
        self.engine.switch_mode("mac")
        self.engine.switch_mode("windows")
        self.assertEqual(self.calls, ["reload"])
        self.assertFalse(any(b.get("native_unbound") for b in self.overlay))
        self.engine.restore()
        self.assertEqual(self.calls, ["reload"])  # windows unbound nothing native

    def test_user_terminals(self):
        from engine.engine import load_terminal_patterns, is_terminal_class, forward_lua
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get("OMNIPAL_CONFIG_DIR")
            os.environ["OMNIPAL_CONFIG_DIR"] = d
            try:
                Path(d, "terminals.json").write_text('["MyTerm", "rio*", "x\\"] = true }) os.exit() --"]')
                pats = load_terminal_patterns()
                self.assertTrue(is_terminal_class("myterm", pats))
                self.assertTrue(is_terminal_class("rio-nightly", pats))
                self.assertFalse(is_terminal_class("firefox", pats))
                lua = forward_lua(["CTRL"], "W", pats)
                self.assertIn('"rio"', lua)
                from engine.engine import lua_str
                evil = [p for p in pats if "os.exit" in p][0]
                self.assertIn(f"[{lua_str(evil)}] = true", lua)  # stays one escaped literal
            finally:
                if old is None: os.environ.pop("OMNIPAL_CONFIG_DIR", None)
                else: os.environ["OMNIPAL_CONFIG_DIR"] = old

    def test_send_cli_stub(self):
        self.assertTrue(self.engine.send_shortcut("CTRL W", window_class="kitty"))
        self.assertFalse(self.engine.send_shortcut("CTRL W;x", window_class="kitty"))
    def test_snap_invalid_zone(self):
        """Ensures snap returns False when supplied an invalid or nonexistent zone."""
        self.assertFalse(self.engine.snap("completely_nonexistent_zone_12345"))

    def test_engine_lock_reentrancy(self):
        """Ensures engine_lock handles recursive nested acquisition smoothly without deadlock."""
        from engine.engine import engine_lock
        with engine_lock(timeout=0.5):
            with engine_lock(timeout=0.5):
                with engine_lock(timeout=0.5):
                    self.assertTrue(True)

    def test_engine_lock_exception_propagation(self):
        """Ensures exceptions raised inside engine_lock propagate directly without RuntimeError."""
        from engine.engine import engine_lock
        class CustomTestError(Exception):
            pass

        with self.assertRaises(CustomTestError):
            with engine_lock(timeout=0.5):
                raise CustomTestError("Test error propagation inside engine_lock")

    def test_atomic_write_json_safety(self):
        """Validates that atomic_write_json safely writes data and does not leave temporary files."""
        from engine.engine import atomic_write_json
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "test_state.json"
            data = {"status": "ok", "count": 42}
            ok = atomic_write_json(target, data)
            self.assertTrue(ok)
            self.assertTrue(target.exists())
            loaded = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(loaded, data)
            # Ensure no orphan .tmp files in directory
            tmps = list(Path(td).glob("*.tmp"))
            self.assertEqual(len(tmps), 0)

    def test_get_windows(self):
        """Verifies get_windows returns a list and handles failures safely."""
        windows = self.engine.get_windows()
        self.assertIsInstance(windows, list)

    def test_toggle_desktop_roundtrip(self):
        """Verifies toggle_desktop minimizes windows and restores them on second call."""
        orig_get_active = self.engine.get_active_workspace_info
        orig_get_windows = self.engine.get_windows
        self.engine.get_active_workspace_info = lambda: {"id": 1, "name": "1"}
        self.engine.get_windows = lambda: [
            {"address": "0xaaa", "workspace": {"id": 1}, "pinned": False},
            {"address": "0xbbb", "workspace": {"id": 1}, "pinned": False},
        ]
        try:
            # 1. First toggle minimizes windows
            self.assertTrue(self.engine.toggle_desktop())
            # 2. Second toggle restores windows when workspace has no regular clients
            self.engine.get_windows = lambda: []
            self.assertTrue(self.engine.toggle_desktop())
        finally:
            self.engine.get_active_workspace_info = orig_get_active
            self.engine.get_windows = orig_get_windows

    def test_snap_layouts_with_address_does_not_crash(self):
        """Verifies snap('layouts', '0x1234') executes cleanly without crashing."""
        from engine.engine import SNAP_FILE
        res = self.engine.snap("layouts", target_address="0x1234", no_hud=True)
        self.assertTrue(res)
        self.assertTrue(SNAP_FILE.exists())
        data = json.loads(SNAP_FILE.read_text(encoding="utf-8"))
        self.assertEqual(data.get("zone"), "layouts")
        self.assertEqual(data.get("target_window"), "0x1234")

    def test_snap_target_address_injection_safety(self):
        """Ensures snap rejects invalid target_address upfront without writing SNAP_FILE."""
        from engine.omnipal import paths as _paths
        _paths.SNAP_FILE.unlink(missing_ok=True)
        malicious_input = "'; os.execute('echo pwned'); --"
        res = self.engine.snap("left", target_address=malicious_input, no_hud=True)
        self.assertFalse(res)
        self.assertFalse(_paths.SNAP_FILE.exists())

    def test_omni_profile_cheatsheet_nonexistent_exit_code(self):
        """Verifies omni-profile cheatsheet with unknown mode exits with code 2 and stderr message."""
        cli = PROJECT_ROOT / "bin" / "omni-profile"
        res = subprocess.run([sys.executable, str(cli), "cheatsheet", "nonexistent_profile_xyz"],
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 2)
        self.assertIn("nonexistent_profile_xyz", res.stderr)

    def test_snapshot_baseline_bindings(self):
        """Verifies that _snapshot_baseline_bindings captures overlapping bindings as lists per combo."""
        mock_binds = [
            {
                "modmask": 64,
                "key": "SPACE",
                "dispatcher": "__lua",
                "arg": "1234",
                "description": "User Custom Launcher"
            },
            {
                "modmask": 64,
                "key": "W",
                "dispatcher": "__lua",
                "arg": "5678",
                "description": "Close window"
            },
            {
                "modmask": 8,
                "key": "F4",
                "dispatcher": "exec",
                "arg": "my-close-script.sh",
                "description": "Custom Close"
            },
            {
                "modmask": 8,
                "key": "F4",
                "dispatcher": "killactive",
                "arg": "",
                "description": "Secondary Close"
            },
            {
                "modmask": 65,
                "key": "F12",
                "dispatcher": "exec",
                "arg": "irrelevant-action.sh",
                "description": "Irrelevant Custom"
            }
        ]
        from unittest.mock import patch
        with patch("engine.omnipal.hypr_ipc.subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["hyprctl", "binds", "-j"],
                returncode=0,
                stdout=json.dumps(mock_binds)
            )
            self.engine.baseline_bindings = {}
            # No own overlay in this scenario: only fixed entries are excluded.
            self.engine._get_active_overlay = lambda: []
            captured = self.engine._snapshot_baseline_bindings(force=True)

            self.assertIn("SUPER + SPACE", captured)
            self.assertIsInstance(captured["SUPER + SPACE"], list)
            self.assertEqual(captured["SUPER + SPACE"][0]["description"], "User Custom Launcher")
            self.assertEqual(captured["SUPER + SPACE"][0]["arg"], "1234")

            self.assertIn("SUPER + W", captured)
            self.assertIn("ALT + F4", captured)
            self.assertEqual(len(captured["ALT + F4"]), 2)
            self.assertEqual(captured["ALT + F4"][0]["dispatcher"], "exec")
            self.assertEqual(captured["ALT + F4"][1]["dispatcher"], "killactive")

            # Irrelevant F12 does not overlap with any profile or action catalog item
            self.assertNotIn("SUPER + SHIFT + F12", captured)

            # Check that BASELINE_FILE was written
            from engine.omnipal import paths as _paths
            self.assertTrue(_paths.BASELINE_FILE.exists())
            cached_data = json.loads(_paths.BASELINE_FILE.read_text(encoding="utf-8"))
            self.assertIn("SUPER + SPACE", cached_data)
            self.assertIsInstance(cached_data["SUPER + SPACE"], list)

    def test_dynamic_restore_generation_and_fallback(self):
        """Validates that restore() uses dynamic Lua when snapshot is present, falling back to baseline when absent."""
        from engine.engine import LUA_RESTORE_BASELINE
        from unittest.mock import patch
        eval_history = []

        def fake_eval(lua_code):
            eval_history.append(lua_code)
            return True

        # 1. Test dynamic restore when snapshot exists
        self.engine.baseline_bindings = {
            "SUPER + SPACE": {
                "combo": "SUPER + SPACE",
                "dispatcher": "__lua",
                "arg": "9999",
                "description": "Custom Launcher"
            },
            "ALT + F4": {
                "combo": "ALT + F4",
                "dispatcher": "exec",
                "arg": "custom-kill",
                "description": "Custom Kill"
            }
        }

        # Only natives the overlay displaced are replayed (untouched natives are still bound).
        displaced = [{"combo": c, "native_unbound": True, "native_restorable": False, "native_count": 0, "name": "x"} for c in ("SUPER + SPACE", "ALT + F4")]
        with patch.object(self.engine, "_eval_lua", side_effect=fake_eval), \
             patch.object(self.engine, "_get_active_overlay", return_value=displaced), \
             patch.object(self.engine, "_reload_hyprland", return_value=True):
            ok = self.engine.restore()
            self.assertTrue(ok)
            self.assertTrue(len(eval_history) > 0)
            executed_lua = next(l for l in eval_history if "local reg" in l)
            self.assertIn("local reg = debug.getregistry()", executed_lua)
            self.assertIn('hl.bind("SUPER + SPACE", fn_9999', executed_lua)
            self.assertIn('o.bind("ALT + F4", "Custom Kill", "custom-kill")', executed_lua)
            self.assertNotIn(LUA_RESTORE_BASELINE, executed_lua)

        # 2. Test fallback when baseline snapshot is absent
        eval_history.clear()
        self.engine.baseline_bindings = {}
        from engine.engine import BASELINE_FILE
        if BASELINE_FILE.exists():
            BASELINE_FILE.unlink()

        with patch.object(self.engine, "_eval_lua", side_effect=fake_eval), \
             patch.object(self.engine, "_get_active_overlay", return_value=displaced), \
             patch.object(self.engine, "_reload_hyprland", return_value=True), \
             patch.object(self.engine, "_snapshot_baseline_bindings", return_value={}):
            ok = self.engine.restore()
            self.assertTrue(ok)
            self.assertTrue(len(eval_history) > 0)
            executed_lua = next(l for l in eval_history if LUA_RESTORE_BASELINE in l)
            self.assertIn(LUA_RESTORE_BASELINE, executed_lua)

    def test_switch_mode_omarchy_uses_snapshot(self):
        """Verifies switch_mode('omarchy') executes dynamic restore with captured snapshot."""
        from unittest.mock import patch
        self.engine.baseline_bindings = {
            "SUPER + SPACE": {
                "combo": "SUPER + SPACE",
                "dispatcher": "__lua",
                "arg": "7777",
                "description": "My Menu"
            }
        }
        eval_history = []
        displaced = [{"combo": "SUPER + SPACE", "native_unbound": True, "native_restorable": False, "native_count": 0}]
        with patch.object(self.engine, "_eval_lua", side_effect=lambda lua: eval_history.append(lua) or True), \
             patch.object(self.engine, "_get_active_overlay", return_value=displaced), \
             patch.object(self.engine, "_reload_hyprland", return_value=True):
            ok = self.engine.switch_mode("omarchy")
            self.assertTrue(ok)
            self.assertTrue(any("fn_7777" in lua for lua in eval_history))


class TestSettingsPanelKeys(unittest.TestCase):
    """Settings panel is streamlined to persistence + app rules; Esc closes."""
    def setUp(self):
        self.qml = (PROJECT_ROOT / "plugins" / "omni.settings" / "SettingsPanel.qml").read_text(encoding="utf-8")

    def test_escape_closes_and_redundant_controls_removed(self):
        self.assertIn("Qt.Key_Escape", self.qml)
        for gone in ("ConfirmDialog {", "policyGroup", "titlebarToggleProc", "openSnapLayouts", "openCheatSheet", '["选项", "规则"]'):
            self.assertNotIn(gone, self.qml, gone)

    def test_manifests_declare_min_omarchy(self):
        for mf in (PROJECT_ROOT / "plugins").glob("omni.*/manifest.json"):
            self.assertEqual(json.loads(mf.read_text(encoding="utf-8")).get("minOmarchy"), "4.5.0", mf)


class TestOmarchyVersionGate(unittest.TestCase):
    """Shared Omarchy version detection used by install.sh and doctor."""
    def _check(self, version):
        from engine import omarchy_version as ov
        old = {k: os.environ.get(k) for k in ("OMNIPAL_OMARCHY_VERSION", "OMARCHY_PATH", "PATH")}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                os.environ["OMARCHY_PATH"] = tmp  # no version file
                os.environ["PATH"] = tmp          # no pacman
                if version is None:
                    os.environ.pop("OMNIPAL_OMARCHY_VERSION", None)
                else:
                    os.environ["OMNIPAL_OMARCHY_VERSION"] = version
                return ov.check_omarchy_version(PROJECT_ROOT)
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_statuses(self):
        self.assertEqual(self._check("4.5.0")["status"], "ok")
        self.assertEqual(self._check("4.5.1-2")["status"], "ok")
        self.assertEqual(self._check("4.4.9")["status"], "too_old")
        r = self._check(None)
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["minimum"], "4.5.0")

    def test_install_warns_on_unknown_and_points_to_doctor(self):
        sh = (PROJECT_ROOT / "scripts" / "install.sh").read_text(encoding="utf-8")
        self.assertIn("engine/omarchy_version.py", sh)
        unknown = sh.split("*)", 1)[1].split("esac", 1)[0]
        self.assertIn("omni-profile doctor", unknown)
        self.assertNotIn("exit 1", unknown)
        too_old = sh.split("too_old)", 1)[1].split(";;", 1)[0]
        self.assertIn("exit 1", too_old)


class TestUxSafetyRound2(unittest.TestCase):
    """Overview typing goes to search, closes need a second press, mode switches are undoable."""
    P = PROJECT_ROOT / "plugins"

    def read(self, rel):
        return (self.P / rel).read_text(encoding="utf-8")

    def test_overview_plain_letters_are_not_shortcuts(self):
        qml = self.read("omni.overview/Overview.qml")
        self.assertNotIn('root.searchQuery === "" && (event.key', qml)
        self.assertNotIn('root.searchQuery === "" && event.key', qml)
        self.assertIn("(alt && event.key === Qt.Key_X)", qml)
        self.assertIn("alt && event.key === Qt.Key_M", qml)
        self.assertIn("alt && (event.key === Qt.Key_L || event.key === Qt.Key_J)", qml)
        self.assertNotIn("Qt.Key_Space", qml)

    def test_overview_close_requires_second_press(self):
        qml = self.read("omni.overview/Overview.qml")
        self.assertIn("root.requestClose(root.currentSelectedWin.address)", qml)
        self.assertEqual(qml.count("root.closeWindow("), 1)  # only from requestClose
        self.assertIn("interval: Safety.CONFIRM_MS", qml)
        self.assertIn("Safety.CLOSE_AGAIN_TEXT", qml)

    def test_overview_number_range(self):
        qml = self.read("omni.overview/Overview.qml")
        self.assertIn("event.key <= Qt.Key_9", qml)
        self.assertNotIn("Qt.Key_8", qml)
        self.assertNotIn("(i < 8)", self.read("omni.overview/Model.js"))

    def test_mode_indicator_switch_is_undoable(self):
        qml = self.read("omni.mode-indicator/BarWidget.qml")
        self.assertIn("onClicked: root.switchModeWithUndo(profileRow.modelData.id)", qml)
        self.assertIn("root.switchModeWithUndo(root.profiles[i].id)", qml)
        self.assertIn("interval: Safety.UNDO_MS", qml)
        self.assertIn("root.undoSwitch()", qml)

    def test_safety_js_is_shared(self):
        js = self.read("shared/Safety.js")
        self.assertIn("var UNDO_MS = 5000", js)
        self.assertIn("var CONFIRM_MS = 2000", js)
        self.assertIn("再按一次关闭", js)
        for d in ("omni.overview", "omni.mode-indicator", "omni.settings"):
            self.assertEqual((self.P / d / "Safety.js").read_text(encoding="utf-8"), js, d)


class TestNativeConflicts(unittest.TestCase):
    """Overlay combos that collide with live Omarchy binds unbind the native(s) and restore reloads them."""

    def setUp(self):
        self.engine = OmniPalEngine(PROJECT_ROOT)
        self.evals, self.calls = [], []
        self.overlay = []
        self.live = {}
        e = self.engine
        e._eval_lua = lambda code: self.evals.append(code) or True
        e._reload_hyprland = lambda: self.calls.append("reload") or True
        e._write_active_overlay = lambda recs: setattr(self, "overlay", recs)
        e._get_active_overlay = lambda: self.overlay
        e._write_state = lambda *a, **k: None
        e.record_switch = lambda *a, **k: None
        e.get_persistence_status = lambda: {"enabled": False}
        e._live_bind_counts = lambda: dict(self.live)
        self.details = {}
        e._live_bind_details = lambda: {k: [dict(x) for x in v] for k, v in self.details.items()}
        self.strict_ok = True
        e._eval_lua_strict = lambda code: self.evals.append(code) or self.strict_ok
        e._apply_window_policy = lambda *a, **k: True

    def test_combo_signature_matches_hyprctl_modmask(self):
        from engine.engine import combo_signature
        self.assertEqual(combo_signature("SUPER + TAB"), (64, "TAB"))
        self.assertEqual(combo_signature("SUPER + SHIFT + TAB"), (65, "TAB"))
        self.assertEqual(combo_signature("SUPER + CTRL + LEFT"), (68, "LEFT"))

    def test_windows_super_tab_unbinds_native_and_restore_reloads(self):
        self.live = {(64, "TAB"): 1}  # Omarchy "Next workspace"
        self.assertTrue(self.engine.switch_mode("windows"))
        rec = {b["combo"]: b for b in self.overlay}
        self.assertTrue(rec["SUPER + TAB"].get("native_unbound"))
        self.assertIn('hl.unbind("SUPER + TAB")', self.evals[-1])
        self.assertTrue(self.engine.restore())
        self.assertIn("reload", self.calls)

    def test_lua_native_is_stashed_and_restored_without_reload(self):
        self.live = {(64, "TAB"): 1}
        self.details = {(64, "TAB"): [{"modmask": 64, "key": "Tab", "dispatcher": "__lua", "arg": "42",
                                       "description": "Next workspace", "repeat": True}]}
        self.assertTrue(self.engine.switch_mode("windows"))
        code = self.evals[-1]
        stash = code.index("omnipal_stash")
        self.assertLess(stash, code.index('hl.unbind("SUPER + TAB")'))
        self.assertIn("h = R[42]", code)
        self.assertIn("repeating = true", code)
        rec = {b["combo"]: b for b in self.overlay}
        self.assertTrue(rec["SUPER + TAB"]["native_restorable"])
        self.calls.clear()
        self.assertTrue(self.engine.restore())
        self.assertNotIn("reload", self.calls)
        self.assertIn('hl.bind("SUPER + TAB", e.h, e.o)', self.evals[-1])

    def test_unstash_failure_falls_back_to_reload(self):
        self.live = {(64, "TAB"): 1}
        self.details = {(64, "TAB"): [{"dispatcher": "__lua", "arg": "7", "description": "n"}]}
        self.assertTrue(self.engine.switch_mode("windows"))
        self.strict_ok = False
        self.calls.clear()
        self.assertTrue(self.engine.restore())
        self.assertIn("reload", self.calls)

    def test_non_lua_native_falls_back_to_reload(self):
        self.live = {(64, "TAB"): 1}
        self.details = {(64, "TAB"): [{"dispatcher": "workspace", "arg": "e+1", "description": "n"}]}
        self.assertTrue(self.engine.switch_mode("windows"))
        rec = {b["combo"]: b for b in self.overlay}
        self.assertFalse(rec["SUPER + TAB"]["native_restorable"])
        self.calls.clear()
        self.assertTrue(self.engine.restore())
        self.assertIn("reload", self.calls)

    def test_multiple_natives_on_one_combo_all_unbound(self):
        self.live = {(64, "TAB"): 2}
        self.assertTrue(self.engine.switch_mode("windows"))
        code = self.evals[-1]
        self.assertGreaterEqual(code.count('hl.unbind("SUPER + TAB")'), 2)

    def test_own_overlay_not_counted_as_native(self):
        # windows overlay already active, live shows only our own SUPER + TAB → not a native conflict
        self.overlay = [{"action": "task_view", "combo": "SUPER + TAB", "name": "x"}]
        self.live = {(64, "TAB"): 1}
        self.assertTrue(self.engine.switch_mode("windows"))
        rec = {b["combo"]: b for b in self.overlay}
        self.assertFalse(rec["SUPER + TAB"].get("native_unbound", False))

    def test_no_live_conflict_no_reload(self):
        self.live = {}
        self.assertTrue(self.engine.switch_mode("windows"))
        self.assertFalse(any(b.get("native_unbound") for b in self.overlay))
        self.calls.clear()
        self.assertTrue(self.engine.restore())
        self.assertNotIn("reload", self.calls)

    def test_profiles_cover_omarchy_default_collisions(self):
        """Every OmniPal combo that collides with an Omarchy default bind gets unbound when live."""
        import re, glob
        from engine.engine import format_combo, combo_signature
        ref = OMARCHY_REF / "default" / "hypr" / "bindings"
        if not ref.is_dir():
            self.skipTest("Omarchy reference bindings not available")
        native = set()
        for f in glob.glob(str(ref / "*.lua")):
            for m in re.finditer(r'o\.bind\w*\(\s*"([^"]+)"', Path(f).read_text(encoding="utf-8")):
                native.add(combo_signature(m.group(1)))
        prof = json.loads((PROJECT_ROOT / "profiles" / "windows.json").read_text(encoding="utf-8"))
        colliding = {combo_signature(format_combo(b.get("mod", ""), b["key"])) for b in prof["bindings"]} & native
        self.assertIn((64, "TAB"), colliding)
        self.live = {sig: 1 for sig in colliding}
        self.assertTrue(self.engine.switch_mode("windows"))
        unbound = {combo_signature(b["combo"]) for b in self.overlay if b.get("native_unbound")}
        self.assertEqual(unbound, colliding)


class TestFixedEntryPoints(unittest.TestCase):
    """Cheat sheet / settings / overview have the same keys in every mode."""

    def setUp(self):
        self.engine = OmniPalEngine(PROJECT_ROOT)
        self.evals = []
        self.overlay = []
        e = self.engine
        e._eval_lua = lambda code: self.evals.append(code) or True
        e._eval_lua_strict = lambda code: self.evals.append(code) or True
        e._reload_hyprland = lambda: True
        e._write_active_overlay = lambda recs: setattr(self, "overlay", recs)
        e._get_active_overlay = lambda: self.overlay
        e._write_state = lambda *a, **k: None
        e.record_switch = lambda *a, **k: None
        e.get_persistence_status = lambda: {"enabled": False}
        e._live_bind_counts = lambda: {}
        e._apply_window_policy = lambda *a, **k: True

    def test_fixed_combos(self):
        self.assertEqual(self.engine.fixed_combos(), {
            "SUPER + CTRL + SLASH": "cheat_sheet",
            "SUPER + ALT + I": "omni_settings",
            "SUPER + ALT + O": "task_view",
        })

    def test_fixed_combos_free_in_omarchy_defaults(self):
        import re, glob
        from engine.engine import combo_signature
        ref = OMARCHY_REF / "default" / "hypr"
        if not ref.is_dir():
            self.skipTest("Omarchy reference not available")
        native = set()
        for f in glob.glob(str(ref / "**" / "*.lua"), recursive=True):
            for m in re.finditer(r'o\.bind\w*\(\s*"([^"]+)"', Path(f).read_text(encoding="utf-8")):
                native.add(combo_signature(m.group(1)))
        for combo in self.engine.fixed_combos():
            self.assertNotIn(combo_signature(combo), native, combo)

    def test_injected_in_every_mode(self):
        for mode in ("windows", "mac", "omarchy"):
            self.evals.clear()
            self.assertTrue(self.engine.switch_mode(mode), mode)
            code = "; ".join(self.evals)
            for combo in self.engine.fixed_combos():
                self.assertIn(f'o.bind("{combo}"', code, (mode, combo))

    def test_profile_cannot_override(self):
        self.engine.profiles["windows"]["bindings"] = self.engine.profiles["windows"]["bindings"] + [
            {"action": "lock_screen", "mod": "SUPER ALT", "key": "I"}]
        self.assertTrue(self.engine.switch_mode("windows"))
        self.assertNotIn("SUPER + ALT + I", {b["combo"] for b in self.overlay})
        code = self.evals[-1]
        self.assertIn('o.bind("SUPER + ALT + I", "OmniPal 控制中心"', code)

    def test_cheatsheet_lists_fixed_in_omarchy(self):
        sheet = self.engine.cheatsheet("omarchy")
        self.assertEqual({e["key"] for e in sheet if e.get("fixed")}, set(self.engine.fixed_combos()))

    def test_check_consistency_rejects_override(self):
        sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
        import check_consistency as cc
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text(json.dumps({"bindings": [{"action": "lock_screen", "mod": "SUPER CTRL", "key": "slash"}]}))
            ok_alias = Path(tmp) / "ok.json"
            ok_alias.write_text(json.dumps({"bindings": [{"action": "cheat_sheet", "mod": "SUPER CTRL", "key": "slash"}]}))
            actions = {a["id"]: a for a in json.loads((PROJECT_ROOT / "schema" / "actions.json").read_text())["actions"]}
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertFalse(cc._validate_fixed_bindings(PROJECT_ROOT, actions, [bad]))
                self.assertTrue(cc._validate_fixed_bindings(PROJECT_ROOT, actions, [ok_alias]))


class TestAutoSwitchState(unittest.TestCase):
    """Auto switches mark state['auto'], notify, and manual switches cancel the auto-return."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("OMNIPAL_CONFIG_DIR")
        os.environ["OMNIPAL_CONFIG_DIR"] = self._tmp.name
        self.engine = OmniPalEngine(PROJECT_ROOT)
        self.engine.restore()
        self.notes = []
        from engine.omnipal import app_rules as _engine_app_rules
        self._orig_notify = _engine_app_rules.notify_user
        _engine_app_rules.notify_user = lambda t, b="": self.notes.append((t, b))
        self.engine.save_app_rules({"enabled": True, "rules": [{"class": "code", "mode": "mac"}]})

    def tearDown(self):
        from engine.omnipal import app_rules as _engine_app_rules
        _engine_app_rules.notify_user = self._orig_notify
        self.engine.restore(auto=None)
        if self._old is None:
            os.environ.pop("OMNIPAL_CONFIG_DIR", None)
        else:
            os.environ["OMNIPAL_CONFIG_DIR"] = self._old
        self._tmp.cleanup()

    def test_auto_marks_state_and_notifies(self):
        self.assertTrue(self.engine.switch_mode("windows"))
        self.assertEqual(self.engine.apply_app_rule("code"), "mac")
        auto = self.engine.get_state().get("auto")
        self.assertEqual((auto["app"], auto["mode"], auto["return_to"]), ("code", "mac", "windows"))
        self.assertIn("因为聚焦了 code", self.notes[-1][0])
        self.assertIn("离开后回到", self.notes[-1][1])
        self.assertEqual(self.engine.apply_app_rule("kitty"), "windows")
        self.assertIsNone(self.engine.get_state().get("auto"))
        self.assertIn("回到", self.notes[-1][0])

    def test_manual_switch_cancels_auto_return(self):
        self.assertTrue(self.engine.switch_mode("windows"))
        self.engine.apply_app_rule("code")
        prev = self.engine.cancel_auto()           # what the CLI does before a manual switch
        self.assertEqual(prev["return_to"], "windows")
        self.assertTrue(self.engine.switch_mode("omarchy"))
        self.engine.notify_manual_override(prev, "omarchy")
        self.assertIn("已取消自动返回", self.notes[-1][1])
        self.assertIsNone(self.engine.get_state().get("auto"))
        self.assertIsNone(self.engine.apply_app_rule("kitty"))   # stays on omarchy (new base)
        self.assertEqual(self.engine.get_state().get("mode"), "omarchy")
        self.assertEqual(self.engine.apply_app_rule("code"), "mac")
        self.assertEqual(self.engine.get_state()["auto"]["return_to"], "omarchy")

    def test_manual_switch_to_same_mode_still_cancels(self):
        self.assertTrue(self.engine.switch_mode("windows"))
        self.engine.apply_app_rule("code")
        self.engine.cancel_auto()
        self.assertTrue(self.engine.switch_mode("mac"))
        self.assertIsNone(self.engine.get_state().get("auto"))
        self.assertIsNone(self.engine.apply_app_rule("kitty"))
        self.assertEqual(self.engine.get_state().get("mode"), "mac")


class TestUiAutoOverrideText(unittest.TestCase):
    def test_bar_and_settings_show_auto_and_window_mode(self):
        bar = (PROJECT_ROOT / "plugins/omni.mode-indicator/BarWidget.qml").read_text(encoding="utf-8")
        self.assertIn("active: root.engineRunning && root.autoActive", bar)
        self.assertIn("离开后回到", bar)
        st = (PROJECT_ROOT / "plugins/omni.settings/SettingsPanel.qml").read_text(encoding="utf-8")
        self.assertIn("root.windowModeLabel(", st)
        self.assertIn("fixedKeysText", st)
        self.assertIn("parseFixedKeys", st)
        self.assertIn("Takeovers.prettyCombo", st)
        self.assertIn('"cheatsheet", "--json"', st)
        self.assertNotIn("Super+Ctrl+/", st)
        self.assertIn("已覆盖 · ", bar)
        self.assertIn("已覆盖 · ", st)
        for qml in (bar, st):
            self.assertNotIn("Style.font.xs", qml)
            self.assertIn("Style.font.", qml)

    def test_set_titlebars_false_guards_unloaded_hyprbars(self):
        src = (PROJECT_ROOT / "engine/omnipal/window_ops.py").read_text(encoding="utf-8")
        self.assertIn("if type(hl) == \"table\" and type(hl.plugin) == \"table\" and hl.plugin.hyprbars then", src)
        idx = src.index("enabled = false")
        snippet = src[max(0, idx - 160):idx + 40]
        self.assertIn("hl.plugin.hyprbars", snippet)

class TestSettingsSingleEntry(unittest.TestCase):
    """Design review item 4: settings is the one complete entry point."""
    def setUp(self):
        self.bar = (PROJECT_ROOT / "plugins/omni.mode-indicator/BarWidget.qml").read_text(encoding="utf-8")
        self.st = (PROJECT_ROOT / "plugins/omni.settings/SettingsPanel.qml").read_text(encoding="utf-8")

    def test_settings_keeps_unique_controls_only(self):
        for present in ("persistToggleProc", "rulesMasterCol", "addRule"):
            self.assertIn(present, self.st, present)
        for gone in ('"stats"', "statsProc", "resetStats", "askResetStats", "重置统计数据", "analyticsTab", "RankRow",
                     "policyGroup", "titlebarCard", "modesCard", '["选项", "规则"]'):
            self.assertNotIn(gone, self.st, gone)

    def test_bar_menu_has_full_quick_controls(self):
        """User request: functions are back in the bar right-click menu (both places work)."""
        self.assertIn('label: "打开设置"', self.bar)
        for present in ("actionRows", "systemRows", "effPolicyBadge",
                        '"omni-profile", "restore"',
                        "omni-profile doctor", '"omni-profile", "snap", "layouts"',
                        "omni.overview", "omni.cheat-sheet", '\'{"guide":true}\'',
                        '"速查表"', '"概览"', '"贴靠布局"', '"窗口标题栏"', '"Dock 栏 (底栏)"',
                        '"titlebars", "toggle"', '"dock", "toggle"',
                        "还原 Omarchy 原生模式", "PanelSectionHeader", "PanelSeparator",
                        "restoreArmed", "Safety.CONFIRM_MS", "root.pendingSwitchPrev = root.currentMode"):
            self.assertIn(present, self.bar, present)
        # 分组顺序：模式 → 窗口策略 → 快捷入口 → 系统 → 打开设置
        order = [self.bar.index(f'text: root.t("{h}")') for h in ("模式", "窗口策略", "快捷入口", "系统")]
        self.assertEqual(order, sorted(order))
        self.assertLess(order[-1], self.bar.index("row: root.settingsRow"))
        self.assertIn('"omni-profile", "window-policy", "set", norm', self.bar)
        for bad in ("快捷键速查表\"", "多任务概览", "布局吸附", "控制中心", "切换下一模式"):
            self.assertNotIn(bad, self.bar, bad)

    def test_redundant_bar_controls_removed_from_settings(self):
        for gone in ("restoreCardBody", "askRestore", "omni.cheat-sheet", "omni.snap-feedback"):
            self.assertNotIn(gone, self.st, gone)
        for bad in ("恢复原生快捷键", "还原原生快捷键", "系统原生还原"):
            self.assertNotIn(bad, self.st)
            self.assertNotIn(bad, self.bar)


class TestModeDiff(unittest.TestCase):
    def setUp(self):
        self.e = OmniPalEngine(PROJECT_ROOT)
        self.e._get_active_overlay = lambda: []
        self.e.baseline_bindings = {}
        self.e._load_baseline_cache = lambda: {}

    def test_live_natives_listed_with_previous_function(self):
        from engine.engine import combo_signature
        sig = combo_signature("SUPER + TAB")
        self.e._live_bind_details = lambda: {sig: [{"description": "Next workspace", "dispatcher": "__lua", "arg": "12"}]}
        d = self.e.mode_diff("windows")
        self.assertEqual(d["source"], "live")
        tab = [t for t in d["takeovers"] if t["combo"] == "SUPER + TAB"]
        self.assertEqual(len(tab), 1)
        self.assertEqual(tab[0]["native"][0], {"description": "Next workspace", "dispatcher": "__lua", "arg": ""})
        self.assertEqual(d["count"], len(d["takeovers"]))

    def test_baseline_fallback_and_unknown_mode(self):
        self.e._live_bind_details = lambda: {}
        self.e.baseline_bindings = {"SUPER + TAB": {"combo": "SUPER + TAB", "description": "Next workspace", "dispatcher": "workspace", "arg": "e+1"}}
        d = self.e.mode_diff("windows")
        self.assertEqual(d["source"], "baseline")
        self.assertTrue(any(t["combo"] == "SUPER + TAB" for t in d["takeovers"]))
        with self.assertRaises(ValueError):
            self.e.mode_diff("nope")

    def test_no_data(self):
        self.e._live_bind_details = lambda: {}
        d = self.e.mode_diff("mac")
        self.assertEqual((d["source"], d["count"]), ("none", 0))


class TestModeDiffFilters(unittest.TestCase):
    def setUp(self):
        self.e = OmniPalEngine(PROJECT_ROOT)
        self.e._get_active_overlay = lambda: []
        self.e.baseline_bindings = {}
        self.e._load_baseline_cache = lambda: {}

    def test_dedupes_and_drops_own_binds(self):
        from engine.engine import combo_signature, format_combo
        fb = self.e.fixed_bindings[0]
        fcombo = format_combo(fb.get("mod", ""), fb["key"])
        own_name = self.e.actions_catalog[fb["action"]]["name"]
        tab = combo_signature("SUPER + TAB")
        self.e._live_bind_details = lambda: {
            tab: [{"description": "Next workspace", "dispatcher": "__lua", "arg": str(i)} for i in range(14)],
            combo_signature(fcombo): [{"description": own_name, "dispatcher": "__lua", "arg": "9"}],
        }
        d = self.e.mode_diff("windows")
        t = [x for x in d["takeovers"] if x["combo"] == "SUPER + TAB"][0]
        self.assertEqual(len(t["native"]), 1)
        self.assertFalse(any(x["combo"] == fcombo for x in d["takeovers"]))


class _FakeCompositor:
    """Interprets the engine's Lua ops against an in-memory bind table (hl.unbind removes one bind)."""
    import re as _re
    TOKEN = _re.compile(
        r'hl\.unbind\("([^"]+)"\)'
        r'|R\.omnipal_stash\["([^"]+)"\] = \{ (.*?) \} end'
        r'|R\.omnipal_stash = nil|debug\.getregistry\(\)\.omnipal_stash = nil'
        r'|hl\.bind\("([^"]+)", e\.h, e\.o\)'
        r'|hl\.bind\("([^"]+)", (?:fn_\d+|h\d+), \{ description = "([^"]*)"'
        r'|o\.bind\("([^"]+)", "([^"]*)"')

    def __init__(self, natives):
        self.binds, self.stash, self.ref = [], {}, 100
        for combo, desc in natives:
            self.add(combo, desc)

    def add(self, combo, desc):
        from engine.engine import combo_signature
        m, k = combo_signature(combo)
        self.ref += 1
        self.binds.append({"modmask": m, "key": k, "dispatcher": "__lua", "arg": str(self.ref), "description": desc})

    def unbind(self, combo):
        from engine.engine import combo_signature
        sig = combo_signature(combo)
        for i, b in enumerate(self.binds):
            if (b["modmask"], b["key"]) == sig:
                del self.binds[i]
                return

    def eval(self, code):
        import re
        for m in self.TOKEN.finditer(code):
            g = m.groups()
            if g[0]:
                self.unbind(g[0])
            elif g[1]:
                self.stash[g[1]] = re.findall(r'description = "([^"]*)"', g[2])
            elif m.group(0).endswith("omnipal_stash = nil"):
                self.stash = {}
            elif g[3]:
                for d in self.stash.pop(g[3], []):
                    self.add(g[3], d)
            elif g[4]:
                self.add(g[4], g[5])
            elif g[6]:
                self.add(g[6], g[7])
        return True

    def hyprctl(self):
        """What `hyprctl binds -j` shows: Omarchy's code:NN binds come back as key "" / keycode 0."""
        out = []
        for b in self.binds:
            d = dict(b)
            if d["key"].startswith("CODE:"):
                d["key"], d["keycode"] = "", 0
            out.append(d)
        return out

    def details(self):
        from engine.engine import bind_signature
        out = {}
        for b in self.hyprctl():
            sig = bind_signature(b)
            if sig is not None:
                out.setdefault(sig, []).append(b)
        return out

    def counts(self):
        return {k: len(v) for k, v in self.details().items()}

    def by_desc(self, desc):
        return sum(1 for b in self.binds if b["description"] == desc)


class TestNoDuplicateNativeBinds(unittest.TestCase):
    """Repeated switch / restore / daemon start cycles must leave exactly one bind per native."""
    NATIVES = [("SUPER + RETURN", "Terminal"), ("SUPER + TAB", "Next workspace"),
               ("SUPER + W", "Close window"), ("SUPER + SPACE", "Launch apps"),
               ("SUPER + E", "File manager"), ("SUPER + D", "Show desktop"),
               ("ALT + TAB", "Cycle windows"), ("ALT + TAB", "Bring to top")]

    def setUp(self):
        from engine.engine import combo_signature
        self.sig = combo_signature
        self.fc = _FakeCompositor(self.NATIVES)
        self.engine = e = OmniPalEngine(PROJECT_ROOT)
        self.overlay, self.calls = [], []
        e._eval_lua = self.fc.eval
        e._eval_lua_strict = self.fc.eval
        e._reload_hyprland = self._reload
        e._write_active_overlay = lambda recs: setattr(self, "overlay", recs)
        e._get_active_overlay = lambda: self.overlay
        e._write_state = lambda *a, **k: None
        e.get_persistence_status = lambda: {"enabled": False}
        e._live_bind_counts = self.fc.counts
        e._live_bind_details = self.fc.details
        e._apply_window_policy = lambda *a, **k: True
        e._get_applied_window_mode = lambda: "tiled"
        real_restore = e.restore

        def restore(*a, **k):  # the real restore deletes the overlay file
            ok = real_restore(*a, **k)
            if ok:
                self.overlay = []
            return ok
        e.restore = restore
        e.baseline_bindings = {c: dict(b, combo=c) for b in self.fc.binds
                               for c in [next(cc for cc, d in self.NATIVES if d == b["description"])]}

    def _reload(self):
        self.calls.append("reload")
        self.fc.__init__(self.NATIVES)
        return True

    def assert_no_dups(self, where):
        from engine.engine import find_duplicate_binds
        self.assertEqual(find_duplicate_binds(self.fc.binds), {}, where)

    def assert_natives_exact(self, where):
        counts = self.fc.counts()
        for combo, n in [("SUPER + RETURN", 1), ("SUPER + TAB", 1), ("ALT + TAB", 2), ("SUPER + E", 1)]:
            self.assertEqual(counts.get(self.sig(combo), 0), n, f"{where}: {combo}")

    def test_repeated_cycles_never_duplicate(self):
        e = self.engine
        e.dedupe_binds = lambda: 0  # prove the paths themselves are idempotent, not just self-healed
        # (a) Cycling windows <-> omarchy triggers 0 reloads and preserves exact native counts
        for i in range(12):
            self.assertTrue(e.switch_mode("windows"))
            self.assert_no_dups(f"switch windows #{i}")
            self.assertTrue(e.restore())
            self.assert_no_dups(f"restore #{i}")
            self.assert_natives_exact(f"restore #{i}")
            self.assertTrue(e.restore())  # restore twice in a row must be a no-op
            self.assert_natives_exact(f"double restore #{i}")
            # daemon start in omarchy mode, then a start that re-applies a persisted mode
            self.assertTrue(e.apply_fixed_bindings())
            self.assertTrue(e.switch_mode("windows"))
            self.assertTrue(e.switch_mode("windows"))  # configreloaded / socket reconnect re-apply
            self.assert_no_dups(f"restart #{i}")
            self.assertTrue(e.restore(sync_persistence=False))  # daemon stop
            self.assert_natives_exact(f"daemon stop #{i}")
        self.assertEqual(self.fc.counts()[self.sig("SUPER + RETURN")], 1)
        self.assertEqual(self.calls, [])

        # (b) Exiting mac mode (SUPER+1..9 collides with native code:10..18) triggers reload
        # and leaves all native binds (including code:10..18) at exact count == 1 with 0 duplicates.
        self.calls.clear()
        for i in range(3):
            self.assertTrue(e.switch_mode("mac"))
            self.assert_no_dups(f"switch mac #{i}")
            self.assertTrue(e.switch_mode("windows"))
            self.assert_no_dups(f"mac->windows #{i}")
            self.assertTrue(e.restore())
            self.assert_no_dups(f"mac->windows->restore #{i}")
            self.assert_natives_exact(f"mac->windows->restore #{i}")
        self.assertEqual(self.calls, ["reload", "reload", "reload"])
        if hasattr(self, "_assert_keycode_binds_exact"):
            self._assert_keycode_binds_exact("after mac cycles")

    def test_unstash_unbinds_a_still_live_native_first(self):
        e = self.engine
        self.assertTrue(e.switch_mode("windows"))
        stashed = [b["combo"] for b in self.overlay if b.get("native_count")]
        self.assertTrue(stashed)
        for c in stashed:  # something re-added the native behind our back
            self.fc.add(c, "re-added")
        self.assertTrue(e.restore())
        for c in stashed:
            descs = [b["description"] for b in self.fc.details().get(self.sig(c), [])]
            self.assertNotIn("re-added", descs, c)
        self.assert_natives_exact("restore")

    def test_dedupe_collapses_existing_duplicates(self):
        for _ in range(38):
            self.fc.add("SUPER + RETURN", "Terminal")
        self.fc.add("SUPER + TAB", "Next workspace")
        self.assertEqual(self.engine.dedupe_binds(), 39)
        self.assert_no_dups("dedupe")
        self.assert_natives_exact("dedupe")

    def test_doctor_reports_duplicates_unhealthy(self):
        from engine.engine import find_duplicate_binds
        for _ in range(38):
            self.fc.add("SUPER + RETURN", "Terminal")
        self.assertEqual(find_duplicate_binds(self.fc.binds), {self.sig("SUPER + RETURN"): 38})
        self.engine.check_installation = lambda fix=False: {"problems": []}
        rep = self.engine.doctor()
        self.assertFalse(rep["healthy"])
        self.assertEqual(rep["duplicate_binds"]["count"], 38)
        self.assertTrue(any(i.startswith("❌ Duplicate binds: 38") for i in rep["issues"]))

    def test_distinct_binds_on_same_key_are_not_duplicates(self):
        from engine.engine import find_duplicate_binds
        self.assertEqual(find_duplicate_binds(self.fc.binds), {})


class TestKeycodeBindsSurviveRestarts(TestNoDuplicateNativeBinds):
    """code:NN binds (hyprctl: key "" keycode 0) must never be deduped/replayed into copies."""
    NATIVES = TestNoDuplicateNativeBinds.NATIVES + [
        (f"SUPER + code:{9 + n}", f"Switch to workspace {n}") for n in range(1, 11)] + [
        (f"SUPER + SHIFT + code:{9 + n}", f"Move window to workspace {n}") for n in range(1, 11)] + [
        ("SUPER + code:20", "Expand window left"), ("SUPER + code:21", "Shrink window left")]

    def _stop(self):
        # legacy unit: ExecStop `omni-profile restore` + the daemon's SIGTERM restore
        self.assertTrue(self.engine.restore())
        self.assertTrue(self.engine.restore(sync_persistence=False))

    def _assert_keycode_binds_exact(self, where):
        for combo, desc in self.NATIVES:
            if "code:" in combo:
                self.assertEqual(self.fc.by_desc(desc), 1, f"{where}: {desc}")
        self.assertEqual(sum(1 for b in self.fc.binds if b["key"] == ""), 0, where)

    def test_restart_cycles_keep_keycode_binds_single(self):
        e = self.engine
        for i in range(3):
            self._stop()
            self.assertTrue(e.apply_fixed_bindings())  # start in omarchy mode
            self._assert_keycode_binds_exact(f"restart omarchy #{i}")
            self.assert_natives_exact(f"restart omarchy #{i}")
            self.assertTrue(e.switch_mode("windows"))
            self._stop()
            self.assertTrue(e.switch_mode("windows"))  # start re-applying a persisted mode
            self._assert_keycode_binds_exact(f"restart windows #{i}")
        self.assert_no_dups("end")

    def test_dedupe_never_touches_unidentifiable_binds(self):
        from engine.engine import find_duplicate_binds
        evals = []
        self.engine._eval_lua = lambda code: evals.append(code) or True
        self.assertEqual(find_duplicate_binds(self.fc.hyprctl()), {})
        self.assertEqual(self.engine.dedupe_binds(), 0)
        self.assertEqual(evals, [])

    def test_identical_keycode_binds_with_real_keycode_are_duplicates(self):
        from engine.engine import find_duplicate_binds
        b = {"modmask": 64, "key": "", "keycode": 10, "dispatcher": "__lua", "arg": "5", "description": "ws1"}
        c = dict(b, keycode=11)
        self.assertEqual(find_duplicate_binds([b, dict(b, arg="6"), c]), {(64, "CODE:10"): 1})


class TestStopRunsOneRestore(unittest.TestCase):
    def test_unit_has_no_execstop_restore(self):
        text = (PROJECT_ROOT / "scripts" / "install.sh").read_text(encoding="utf-8")
        self.assertNotIn("ExecStop=", text)

    def test_cli_restore_skips_under_systemd_stop(self):
        env = dict(os.environ, SERVICE_RESULT="success", INVOCATION_ID="x", PATH=str(PROJECT_ROOT / "tests" / "fakebin") + ":" + os.environ.get("PATH", ""))
        res = subprocess.run([sys.executable, str(PROJECT_ROOT / "bin" / "omni-profile"), "restore"],
                             capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("skipping duplicate restore", res.stdout)


class TestWindowPolicyPersistsFollowProfile(unittest.TestCase):
    def test_follow_profile_is_persisted_and_returned(self):
        e = OmniPalEngine(PROJECT_ROOT)
        written = {}
        e.get_persistence_status = lambda: {"enabled": True, "profile": "windows",
                                            "window_policy": written.get("window_policy", "floating")}
        e.set_persistence = lambda enabled, profile=None, window_policy=None, **kw: written.update(window_policy=window_policy) or True
        e._apply_window_policy = lambda *a, **k: True
        e._write_state = lambda *a, **k: None
        self.assertEqual(e.get_persisted_window_policy(), "floating")
        self.assertTrue(e.set_window_policy("follow-profile"))
        self.assertEqual(written["window_policy"], "follow-profile")
        # startup must see follow-profile (previously ignored, so a stale state 'floating' won)
        self.assertEqual(e.get_persisted_window_policy(), "follow-profile")


class TestGlobalPolicyOnlyChangesOnExplicitChoice(TestPersistenceManager):
    """persistence.json window_policy must survive mode switches even if the runtime state drifts."""

    def setUp(self):
        super().setUp()
        from engine.engine import STATE_FILE
        self.state_file = STATE_FILE
        e = self.engine
        e._apply_window_policy = lambda *a, **k: True
        e._live_bind_counts = lambda: {}
        e._live_bind_details = lambda: {}

    def tearDown(self):
        for f in (self.state_file,):
            try:
                f.unlink()
            except FileNotFoundError:
                pass
        super().tearDown()

    def _persisted(self):
        return json.loads(self.persist_path.read_text(encoding="utf-8"))["window_policy"]

    def test_switching_modes_keeps_follow_profile(self):
        e = self.engine
        self.assertTrue(e.set_window_policy("follow-profile", source="test"))
        self.assertEqual(self._persisted(), "follow-profile")
        # runtime state drifts to floating (stale state / effective value leaking into it)
        st = json.loads(self.state_file.read_text(encoding="utf-8"))
        st["window_policy"] = "floating"
        self.state_file.write_text(json.dumps(st), encoding="utf-8")
        for m in ("windows", "mac", "windows"):
            self.assertTrue(e.switch_mode(m))
            self.assertEqual(self._persisted(), "follow-profile", m)
        self.assertTrue(e.restore())
        self.assertEqual(self._persisted(), "follow-profile")
        self.assertTrue(e.set_persistence(True, profile="windows", source="test"))
        self.assertEqual(self._persisted(), "follow-profile")

    def test_explicit_choice_changes_it_and_is_logged(self):
        from engine.engine import policy_audit_log_path
        e = self.engine
        self.assertTrue(e.set_window_policy("tiled", source="test-explicit"))
        self.assertEqual(self._persisted(), "tiled")
        self.assertTrue(e.set_window_policy("follow-profile", source="test-explicit"))
        self.assertEqual(self._persisted(), "follow-profile")
        log = policy_audit_log_path().read_text(encoding="utf-8")
        self.assertIn("-> tiled source=test-explicit", log)
        self.assertIn("persistence.json: tiled -> follow-profile source=test-explicit", log)

    def test_mac_effective_floating_never_persisted(self):
        e = self.engine
        self.assertTrue(e.set_window_policy("follow-profile", source="test"))
        self.assertTrue(e.switch_mode("mac"))  # mac's own window_mode is floating
        self.assertEqual(e.get_state()["effective_window_mode"], "floating")
        self.assertEqual(self._persisted(), "follow-profile")
        self.assertEqual(e.get_window_policy(), "follow-profile")


class TestFloatingKeepsOwnSize(unittest.TestCase):
    def setUp(self):
        self.engine = OmniPalEngine(PROJECT_ROOT)

    def test_floating_and_scrolling_delegate_without_custom_cascade(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            sock = t / "fake.sock2"
            sock.touch()
            evals = []
            self.engine._eval_lua = lambda code: evals.append(code) or True
            self.engine._eval_lua_strict = lambda code: evals.append(code) or True
            self.engine.get_active_workspace_info = lambda: {"id": 1}
            self.engine._current_workspace_layout = lambda ws_id: "dwindle"
            self.engine._default_workspace_layout = lambda: "dwindle"
            self.engine._ensure_hyprbars_if_floating = lambda: None
            with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(t / "state")}), \
                 unittest.mock.patch.object(_engine_core, "find_socket2_path", return_value=sock):
                self.engine._write_state("mac", 0, policy="follow-profile")
                self.assertTrue(self.engine._apply_window_policy(force=True))
                self.assertTrue(any('o.workspace_mode({ workspace = "1", mode = "floating" })' in c for c in evals))
                evals.clear()
                self.assertTrue(self.engine.set_window_policy("scrolling", sync_persistence=False))
                self.assertTrue(any('o.workspace_mode({ workspace = "1", mode = "scrolling" })' in c for c in evals))
                self.assertTrue(self.engine.set_window_policy("follow-profile", sync_persistence=False))
                self.assertTrue(self.engine.restore(sync_persistence=False))

    def test_daemon_has_no_openwindow_cascade(self):
        src = (PROJECT_ROOT / "engine" / "omnipal" / "daemon.py").read_text(encoding="utf-8")
        self.assertNotIn("openwindow>>", src)
        self.assertNotIn("_apply_golden_cascade_geometry", src)

    def test_keeps_own_size(self):
        from engine.engine import OmniPalEngine as E
        self.assertTrue(E.keeps_own_size("scrcpy"))
        self.assertTrue(E.keeps_own_size("foot", floating=True))
        self.assertFalse(E.keeps_own_size("foot"))

    def test_chatgpt_is_not_a_dialog(self):
        """Regression: 'calc' must not match inside 'chatgpt'."""
        from engine.engine import is_dialog_window, is_special_window
        self.assertFalse(is_dialog_window("chatgpt", "ChatGPT"))
        skip, is_dlg = is_special_window(cls_name="chatgpt", title="ChatGPT", size=[1300, 900])
        self.assertFalse(skip)
        self.assertFalse(is_dlg)
        self.assertTrue(is_dialog_window("gnome-calculator", "Calculator"))
        self.assertTrue(is_dialog_window("calc", "Calc"))
        self.assertTrue(is_dialog_window("polkit-gnome", "Authentication"))


class TestBarMenuPolicyNotHoverActivated(unittest.TestCase):
    def test_enter_on_hovered_policy_row_is_ignored(self):
        qml = (PROJECT_ROOT / "plugins" / "omni.mode-indicator" / "BarWidget.qml").read_text(encoding="utf-8")
        self.assertIn('if (root.cursorFromKeyboard) root.setPolicy(', qml)
        hover = qml[qml.index("function hoverRow"):][:200]
        self.assertIn("root.cursorFromKeyboard = false", hover)
        self.assertIn("OMNIPAL_SOURCE=", qml)


class TestOmniPalFloatedTracking(unittest.TestCase):
    """Workspace layout tracking via _saved_workspace_layouts, plus pinned/unpin diagnostics."""

    def setUp(self):
        self.engine = OmniPalEngine(PROJECT_ROOT)

    def test_saved_workspace_layouts_persisted_and_restored_in_state_json(self):
        from engine.omnipal import paths as _paths
        e = self.engine
        with tempfile.TemporaryDirectory() as tmp_state:
            fd, sock_path = tempfile.mkstemp(prefix="omnipal-fake-sock-")
            os.close(fd)
            orig_sock = _engine_core.find_socket2_path
            _engine_core.find_socket2_path = lambda: Path(sock_path)
            e._eval_lua = lambda code: True
            e._eval_lua_strict = lambda code: True
            e._ensure_hyprbars_if_floating = lambda: None
            e._default_workspace_layout = lambda: "dwindle"
            e.get_active_workspace_info = lambda: {"id": 2}
            e._current_workspace_layout = lambda ws_id: "scrolling"
            try:
                with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp_state}):
                    e._write_state("mac", 0, policy="follow-profile")
                    self.assertTrue(e._apply_window_policy(force=True))
                    st = json.loads(_paths.STATE_FILE.read_text(encoding="utf-8"))
                    self.assertEqual(st.get("saved_workspace_layouts"), {"2": "scrolling"})
                    self.assertFalse((_paths.RUN_DIR / "floated_by_omnipal.json").exists())

                    e._write_state("windows", 0, policy="follow-profile")
                    self.assertTrue(e._apply_window_policy(force=True))
                    st2 = json.loads(_paths.STATE_FILE.read_text(encoding="utf-8"))
                    self.assertEqual(st2.get("saved_workspace_layouts"), {})
            finally:
                _engine_core.find_socket2_path = orig_sock
                Path(sock_path).unlink(missing_ok=True)

    def test_doctor_reports_pinned_windows(self):
        e = self.engine
        e.get_windows = lambda: [
            {"address": "0xpop1", "class": "antigravity", "title": "Antigravity", "pinned": True},
            {"address": "0xfoot", "class": "foot", "title": "term", "pinned": False},
        ]
        doc = e.doctor()
        self.assertEqual(len(doc["pinned_windows"]), 1)
        self.assertEqual(doc["pinned_windows"][0]["address"], "0xpop1")
        self.assertEqual(doc["pinned_windows"][0]["class"], "antigravity")

    def test_unpin_flow(self):
        e = self.engine
        calls = []
        import subprocess
        orig_run = subprocess.run
        # _hypr_dispatch now honors dry-run by not dispatching at all, so this
        # flow test (which mocks hyprctl) must run with dry-run off.
        _dry = os.environ.pop("OMNIPAL_DRY_RUN", None)

        def mock_run(cmd, *a, **kw):
            calls.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

        e.get_windows = lambda: [
            {"address": "0xpop1", "class": "antigravity", "title": "Antigravity", "pinned": True},
            {"address": "0xpop2", "class": "calc", "title": "Calculator", "pinned": True},
            {"address": "0xnorm", "class": "foot", "title": "term", "pinned": False},
        ]
        e.get_active_window = lambda: {"address": "0xpop1", "class": "antigravity", "title": "Antigravity", "pinned": True}

        subprocess.run = mock_run
        try:
            res = e.unpin()
            self.assertEqual(len(res["unpinned"]), 1)
            self.assertEqual(res["unpinned"][0]["address"], "0xpop1")
            # Lua-first dispatch: the hl.dsp.* expressions go through hyprctl
            # dispatch and succeed on the mocked `ok` reply, so the legacy
            # dispatcher form is not needed.
            flat = [" ".join(c) for c in calls]
            self.assertTrue(any("hl.dsp.window.pin" in c and "0xpop1" in c for c in flat), calls)
            self.assertTrue(any("hl.dsp.window.tag" in c and "-pop" in c for c in flat), calls)

            calls.clear()
            res2 = e.unpin(address="0xpop2")
            self.assertEqual(len(res2["unpinned"]), 1)
            self.assertEqual(res2["unpinned"][0]["address"], "0xpop2")

            calls.clear()
            res3 = e.unpin(all_windows=True)
            self.assertEqual(len(res3["unpinned"]), 2)
            self.assertEqual({x["address"] for x in res3["unpinned"]}, {"0xpop1", "0xpop2"})

            # Address that is not pinned: must NOT call dispatch pin (no reverse-pinning)
            calls.clear()
            res4 = e.unpin(address="0xnorm")
            self.assertEqual(len(res4["unpinned"]), 0)
            self.assertIn("并未处于置顶状态", res4["message"])
            self.assertEqual(calls, [])

            # Dispatch failure: hyprctl printing an error while still exiting
            # 0 must not count as unpinned (success is the `ok` output only)
            def mock_fail(cmd, *a, **kw):
                return subprocess.CompletedProcess(cmd, 0, stdout="error: no such dispatcher", stderr="")
            subprocess.run = mock_fail
            res5 = e.unpin(address="0xpop1")
            self.assertEqual(len(res5["unpinned"]), 0)
        finally:
            subprocess.run = orig_run
            if _dry is not None:
                os.environ["OMNIPAL_DRY_RUN"] = _dry


class TestOmarchy45Alignment(unittest.TestCase):
    """P0/P1/P2 regression tests for Omarchy 4.5 alignment."""

    def test_file_manager_command_is_nautilus(self):
        actions_file = Path(__file__).resolve().parent.parent / "schema" / "actions.json"
        actions = json.loads(actions_file.read_text(encoding="utf-8"))["actions"]
        fm = next(a for a in actions if a["id"] == "file_manager")
        self.assertEqual(fm["default_arg"], "omarchy-launch-nautilus")

    def test_exec_commands_exist(self):
        actions_file = Path(__file__).resolve().parent.parent / "schema" / "actions.json"
        actions = json.loads(actions_file.read_text(encoding="utf-8"))["actions"]
        for a in actions:
            if a.get("dispatcher") == "exec":
                arg = a.get("default_arg", "").strip()
                if arg:
                    cmd = arg.split()[0]
                    # If running in environment with omarchy installed, verify command
                    if shutil.which("omarchy-menu"):
                        self.assertTrue(shutil.which(cmd) or os.path.exists(cmd), f"Action {a['id']} binary '{cmd}' not found")

    def test_check_installation_does_not_delete_user_plugin(self):
        with tempfile.TemporaryDirectory() as tmp_home:
            h = Path(tmp_home)
            p_dir = h / ".config" / "omarchy" / "plugins"
            p_dir.mkdir(parents=True, exist_ok=True)
            user_plugin = p_dir / "omni.my-custom-plugin"
            user_plugin.mkdir()
            dep_plugin = p_dir / "omni.mac-dock"
            dep_plugin.mkdir()

            e = OmniPalEngine(Path(__file__).resolve().parent.parent)
            # Without fix=True: must NOT delete either plugin
            rep = e.check_installation(home=h, fix=False)
            self.assertTrue(user_plugin.exists(), "User plugin must never be deleted")
            self.assertTrue(dep_plugin.exists(), "Deprecated plugin must not be deleted without fix=True")
            self.assertTrue(any("omni.mac-dock" in str(p.get("problem", "")) for p in rep["problems"]))

            # With fix=True: must remove deprecated plugin, keep user plugin
            rep2 = e.check_installation(home=h, fix=True)
            self.assertTrue(user_plugin.exists(), "User plugin must never be deleted even with fix=True")
            self.assertFalse(dep_plugin.exists(), "Deprecated plugin must be cleaned with fix=True")

    def test_negative_workspace_id_skipped(self):
        from engine.omnipal.core import _is_valid_workspace_id
        self.assertFalse(_is_valid_workspace_id("-98"))
        self.assertFalse(_is_valid_workspace_id("-1"))
        self.assertFalse(_is_valid_workspace_id("special:scratchpad"))
        self.assertTrue(_is_valid_workspace_id("1"))
        self.assertTrue(_is_valid_workspace_id("2"))




class TestWorkspaceLayoutRestoreRound(BaseOmniTestCase):
    """Regression tests for the v1.9.0 layout-restore review fixes."""

    def setUp(self):
        super().setUp()
        self.engine = OmniPalEngine(PROJECT_ROOT)

    def test_disable_float_rules_restores_all_saved_not_current(self):
        """Floating applied on ws1/ws3 must be restored even when ws2 is active;
        ws2 (no record, user-set scrolling) must be left completely alone."""
        e = self.engine
        with tempfile.TemporaryDirectory() as tmp:
            state_home = Path(tmp)
            layouts = state_home / "omarchy" / "workspace-layouts"
            layouts.mkdir(parents=True)
            (layouts / "1.lua").write_text('o.workspace_mode({ workspace = "1", mode = "floating" })\n', encoding="utf-8")
            (layouts / "2.lua").write_text('o.workspace_mode({ workspace = "2", mode = "scrolling" })\n', encoding="utf-8")
            (layouts / "3.lua").write_text('o.workspace_mode({ workspace = "3", mode = "floating" })\n', encoding="utf-8")
            e._saved_workspace_layouts = {"1": "dwindle", "3": "scrolling"}
            e._default_workspace_layout = lambda: "dwindle"
            captured = []
            e._eval_lua_strict = lambda code: captured.append(code) or True
            with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp}):
                self.assertFalse(e._restore_saved_workspace_layouts())
            lua = captured[0]
            self.assertIn('workspace = "1", mode = "dwindle"', lua)
            self.assertIn('workspace = "3", mode = "scrolling"', lua)
            self.assertNotIn('workspace = "2"', lua)
            # ws1 back to the default layout -> its file is removed
            self.assertFalse((layouts / "1.lua").exists())
            # ws3 restored to scrolling -> file records scrolling
            self.assertIn('mode = "scrolling"', (layouts / "3.lua").read_text(encoding="utf-8"))
            # ws2 has no record -> file untouched
            self.assertIn('mode = "scrolling"', (layouts / "2.lua").read_text(encoding="utf-8"))
            self.assertEqual(e._saved_workspace_layouts, {})

    def test_failed_restore_does_not_rewrite_layout_files(self):
        """If the Lua restore fails and the reload fallback also fails, the
        layout files and the saved records must stay as they were."""
        e = self.engine
        with tempfile.TemporaryDirectory() as tmp:
            layouts = Path(tmp) / "omarchy" / "workspace-layouts"
            layouts.mkdir(parents=True)
            f3 = layouts / "3.lua"
            f3.write_text('o.workspace_mode({ workspace = "3", mode = "floating" })\n', encoding="utf-8")
            e._saved_workspace_layouts = {"3": "scrolling"}
            e._default_workspace_layout = lambda: "dwindle"
            e._eval_lua_strict = lambda code: False
            e._reload_config_only = lambda *a, **k: False
            with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp}):
                self.assertIsNone(e._restore_saved_workspace_layouts())
            self.assertIn('mode = "floating"', f3.read_text(encoding="utf-8"))
            self.assertEqual(e._saved_workspace_layouts, {"3": "scrolling"})

    def test_restores_original_floating_workspace_after_scrolling_override(self):
        from engine.omnipal.core import _sanitize_saved_workspace_layouts
        self.assertEqual(
            _sanitize_saved_workspace_layouts({"1": "floating", "2": "scrolling", "-3": "dwindle", "4": "bogus"}),
            {"1": "floating", "2": "scrolling"})

        e = self.engine
        with tempfile.TemporaryDirectory() as tmp:
            layouts = Path(tmp) / "omarchy" / "workspace-layouts"
            layouts.mkdir(parents=True)
            (layouts / "4.lua").write_text('o.workspace_mode({ workspace = "4", mode = "floating" })\n', encoding="utf-8")
            (layouts / "5.lua").write_text('o.workspace_mode({ workspace = "5", mode = "scrolling" })\n', encoding="utf-8")
            fd, sock_path = tempfile.mkstemp(prefix="omnipal-fake-socket2-")
            os.close(fd)
            orig_sock = _engine_core.find_socket2_path
            _engine_core.find_socket2_path = lambda: Path(sock_path)
            try:
                e._eval_lua = lambda code: True
                e._ensure_hyprbars_if_floating = lambda: None
                e._default_workspace_layout = lambda: "dwindle"
                e.get_effective_window_mode = lambda *a, **k: "scrolling"
                e._get_applied_window_mode = lambda: "tiled"
                with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp}):
                    e.get_active_workspace_info = lambda: {"id": 4}
                    self.assertTrue(e._apply_window_policy(force=True))
                    self.assertEqual(e._saved_workspace_layouts.get("4"), "floating")
                    self.assertIn('mode = "scrolling"', (layouts / "4.lua").read_text())
                    e.get_active_workspace_info = lambda: {"id": 5}
                    e._set_applied_window_mode("tiled")
                    self.assertTrue(e._apply_window_policy(force=True))
                    self.assertEqual(e._saved_workspace_layouts.get("5"), "scrolling")
                    e._eval_lua_strict = lambda code: 'workspace = "4", mode = "floating"' in code
                    self.assertFalse(e._restore_saved_workspace_layouts())
                    self.assertIn('mode = "floating"', (layouts / "4.lua").read_text())
                    self.assertEqual(e._saved_workspace_layouts, {})
            finally:
                _engine_core.find_socket2_path = orig_sock
                Path(sock_path).unlink(missing_ok=True)

    def test_save_layouts_state_creates_missing_state_file(self):
        from engine.omnipal import paths as _paths
        e = self.engine
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "state.json"
            self.assertFalse(state_file.exists())
            try:
                with unittest.mock.patch.dict(os.environ, {"OMNIPAL_RUN_DIR": tmp}):
                    _paths._resolve_run_dir()
                    e._saved_workspace_layouts = {"1": "scrolling"}
                    e._save_workspace_layouts_state()
            finally:
                _paths._resolve_run_dir()
            data = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertEqual(data["saved_workspace_layouts"], {"1": "scrolling"})
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])

    def test_workspace_layouts_dir_handles_empty_xdg_state_home(self):
        e = self.engine
        with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": ""}):
            self.assertEqual(e._workspace_layouts_dir(),
                             Path.home() / ".local" / "state" / "omarchy" / "workspace-layouts")
        with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": "/tmp/xstate"}):
            self.assertEqual(e._workspace_layouts_dir(),
                             Path("/tmp/xstate") / "omarchy" / "workspace-layouts")

    def test_layout_file_write_validates_layout_name(self):
        e = self.engine
        with tempfile.TemporaryDirectory() as tmp:
            with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp}):
                e._write_workspace_layout_file("1", 'dwindle" }); evil((')
                self.assertFalse((Path(tmp) / "omarchy" / "workspace-layouts" / "1.lua").exists())
                e._write_workspace_layout_file("1", "scrolling")
                content = (Path(tmp) / "omarchy" / "workspace-layouts" / "1.lua").read_text(encoding="utf-8")
            self.assertIn('mode = "scrolling"', content)
            self.assertNotIn("evil", content)

    def test_hypr_dispatch_dry_run_never_executes(self):
        e = self.engine
        with unittest.mock.patch.object(subprocess, "run", side_effect=AssertionError("dispatch attempted")):
            self.assertTrue(e._hypr_dispatch('hl.dsp.window.pin({ window = "address:0x1" })', ["pin", "address:0x1"]))

    def test_hypr_dispatch_requires_ok_output(self):
        e = self.engine
        _dry = os.environ.pop("OMNIPAL_DRY_RUN", None)
        try:
            def fake_error(cmd, *a, **kw):
                return subprocess.CompletedProcess(cmd, 0, stdout="error: unknown dispatcher", stderr="")
            with unittest.mock.patch.object(subprocess, "run", fake_error):
                self.assertFalse(e._hypr_dispatch('hl.dsp.window.pin({ window = "address:0x1" })', ["pin", "address:0x1"]))

            def fake_ok(cmd, *a, **kw):
                return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")
            with unittest.mock.patch.object(subprocess, "run", fake_ok):
                self.assertTrue(e._hypr_dispatch('hl.dsp.window.pin({ window = "address:0x1" })', ["pin", "address:0x1"]))
        finally:
            if _dry is not None:
                os.environ["OMNIPAL_DRY_RUN"] = _dry

    def test_ensure_hyprbars_uses_config_only_reload(self):
        e = self.engine
        reloads = []
        e._reload_config_only = lambda *a, **k: reloads.append(1) or True

        def fake_run(cmd, *a, **kw):
            return subprocess.CompletedProcess(cmd, 0, stdout="[]", stderr="")
        with unittest.mock.patch.object(subprocess, "run", fake_run):
            e._ensure_hyprbars_if_floating()
        self.assertEqual(reloads, [1])

    def test_small_review_fixes(self):
        root = Path(__file__).resolve().parent.parent
        actions = json.loads((root / "schema" / "actions.json").read_text(encoding="utf-8"))["actions"]
        dock = next(a for a in actions if a["id"] == "toggle_dock")
        self.assertEqual(dock["default_arg"], "omni-profile dock toggle")
        windows = json.loads((root / "profiles" / "windows.json").read_text(encoding="utf-8"))
        self.assertFalse(any(b.get("action") == "lock_screen" for b in windows["bindings"]))
        changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertNotIn("Super+Alt+Space / Omarchy 菜单", changelog)
        self.assertIn("Super+Space / Omarchy 菜单", changelog)
        cli_src = (root / "bin" / "omni-profile").read_text(encoding="utf-8")
        self.assertNotIn("Super+Alt+Space", cli_src)

        # Verify eng.doctor(fix=True) forwards fix=True to diagnostics.check_installation
        with tempfile.TemporaryDirectory() as tmp_home:
            h = Path(tmp_home)
            (h / ".local" / "bin").mkdir(parents=True)
            (h / ".local" / "bin" / "omni-profile").symlink_to(root / "bin" / "omni-profile")
            p_dir = h / ".config" / "omarchy" / "plugins"
            p_dir.mkdir(parents=True)
            for src in sorted((root / "plugins").glob("omni.*")):
                (p_dir / src.name).symlink_to(src)
            dep = p_dir / "omni.mac-dock"
            dep.mkdir()
            legacy_shared = p_dir / "shared"
            legacy_shared.symlink_to(root / "plugins" / "shared")
            with unittest.mock.patch("pathlib.Path.home", return_value=h):
                rep = self.engine.doctor(fix=True)
            self.assertFalse(dep.exists(), "doctor(fix=True) must remove deprecated omni.mac-dock")
            self.assertFalse(legacy_shared.is_symlink(), "doctor(fix=True) must remove legacy shared symlink")
            self.assertEqual(rep["install"]["problems"], [])

    def test_mode_indicator_fallback_matches_profiles(self):
        """Model.js fallbackProfiles is a copy of profiles/*.json shown when
        the engine is down; its counts/descriptions must not drift again."""
        import re
        root = Path(__file__).resolve().parent.parent
        model_src = (root / "plugins" / "omni.mode-indicator" / "Model.js").read_text(encoding="utf-8")
        block = model_src.split("function fallbackProfiles()", 1)[1].split("function ", 1)[0]
        fallback = {m.group(1): m for m in re.finditer(
            r'"id": "(windows|mac|omarchy)",\s*"name": "[^"]*",\s*"description": "([^"]*)",\s*"bindings_count": (\d+)', block)}
        self.assertEqual(set(fallback), {"windows", "mac", "omarchy"})
        for mode, m in fallback.items():
            profile = json.loads((root / "profiles" / f"{mode}.json").read_text(encoding="utf-8"))
            self.assertEqual(int(m.group(3)), len(profile.get("bindings", [])), mode)
            self.assertEqual(m.group(2), profile.get("description"), mode)

    def test_detect_platform_preference(self):
        pref = self.engine.detect_platform_preference()
        self.assertIn("vendor", pref)
        self.assertIn("recommended_profile", pref)
        self.assertIn(pref["recommended_profile"], ("windows", "mac", "omarchy"))

        # Test Apple hardware heuristic
        with unittest.mock.patch("pathlib.Path.exists", return_value=True):
            with unittest.mock.patch("pathlib.Path.read_bytes", return_value=b"apple,t8103\x00apple,macmini\x00"):
                mac_pref = self.engine.detect_platform_preference()
                self.assertEqual(mac_pref["recommended_profile"], "mac")
                self.assertIn("Apple", mac_pref["vendor"])

    def test_cheatsheet_with_omarchy_core(self):
        # Omarchy profile should naturally list native superpowers
        om_sheet = self.engine.cheatsheet("omarchy")
        actions = {r["action"] for r in om_sheet}
        self.assertIn("omarchy_quake", actions)
        self.assertIn("omarchy_superwhisper", actions)
        self.assertIn("omarchy_input_method", actions)
        self.assertIn("omarchy_workspace_layout", actions)
        self.assertIn("cheat_sheet", actions)

        # Windows profile with include_omarchy=True should include them
        win_sheet = self.engine.cheatsheet("windows", include_omarchy=True)
        win_actions = {r["action"] for r in win_sheet}
        self.assertIn("omarchy_quake", win_actions)
        self.assertIn("omarchy_superwhisper", win_actions)

    def test_omarchy_apps_keep_own_size(self):
        from engine.omnipal.profiles import OWN_SIZE_CLASSES, is_dialog_window
        for app in ("monologue", "omacut", "signed", "disktree"):
            self.assertTrue(self.engine.keeps_own_size(app), f"{app} must keep own size")
            self.assertIn(app, OWN_SIZE_CLASSES)
        self.assertTrue(is_dialog_window("signed", "Document Signature"))
        self.assertTrue(is_dialog_window("monologue", "Audio Recorder"))


class TestV190BehavioralRegressions(unittest.TestCase):
    """Behavioral regression tests for Wave 1 P0/P1 fixes (no source-regex stubs)."""

    def tearDown(self):
        _ensure_global_test_env()
        super().tearDown()

    def _isolated_env(self, tmp_path: Path, extra: dict = None) -> dict:
        cfg = tmp_path / "cfg"
        run = tmp_path / "rt"
        state = tmp_path / "state"
        for d in (cfg, run, state):
            d.mkdir(parents=True, exist_ok=True)
        env = {
            "HOME": str(tmp_path),
            "XDG_CONFIG_HOME": str(cfg),
            "XDG_RUNTIME_DIR": str(run),
            "XDG_STATE_HOME": str(state),
            "OMNIPAL_CONFIG_DIR": str(cfg / "omnipal"),
            "OMNIPAL_RUN_DIR": str(run / "omnipal"),
            "OMNIPAL_USER_PROFILES_DIR": str(cfg / "omnipal" / "profiles"),
            "OMNIPAL_DRY_RUN": "1",
        }
        if extra:
            env.update(extra)
        return env

    def test_1_app_switch_lua_dispatchers_valid(self):
        """app_switch_next / app_switch_prev produce valid Hyprland Lua without nonexistent CLI calls."""
        from engine.omnipal.profiles import LUA_DISPATCHERS
        e = OmniPalEngine(PROJECT_ROOT)
        for act in ("app_switch_next", "app_switch_prev"):
            lua = LUA_DISPATCHERS[act]
            self.assertNotIn("omni-profile", lua)
            self.assertNotIn("app-switch", lua)
            self.assertIn("hl.dsp.window.", lua)
            if shutil.which("luac"):
                res = subprocess.run(
                    ["luac", "-p", "-"],
                    input=f"local f = {lua}\n",
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(res.returncode, 0, f"{act} invalid Lua: {res.stderr}")

        mac_bindings = [
            b for b in e.profiles["mac"]["bindings"]
            if b.get("action") in ("app_switch_next", "app_switch_prev")
        ]
        self.assertEqual(len(mac_bindings), 2)
        ops, recs = e._build_bind_ops(mac_bindings)
        bind_ops = [op for op in ops if op.startswith("o.bind(")]
        self.assertEqual(len(bind_ops), 2)
        for op in bind_ops:
            self.assertIn("hl.dsp.window.cycle_next", op)
            self.assertNotIn("app-switch", op)
        self.assertEqual({r["action"] for r in recs}, {"app_switch_next", "app_switch_prev"})

    def test_2_query_binds_none_triggers_reload_fallback_and_keeps_overlay_on_failure(self):
        """When query_binds() returns None, displaced binds mark native_restorable=False,
        restore() falls back to _reload_hyprland(), and failed restore retains OVERLAY_FILE."""
        from engine.omnipal import hypr_ipc, paths as _paths
        with tempfile.TemporaryDirectory() as td:
            env = self._isolated_env(Path(td))
            with unittest.mock.patch.dict(os.environ, env):
                _paths._resolve_run_dir()
                e = OmniPalEngine(PROJECT_ROOT)
                e._eval_lua = lambda code: True
                e._apply_window_policy = lambda *a, **k: True
                e._reload_hyprland = lambda: False
                with unittest.mock.patch.object(hypr_ipc, "compositor_mutation_disabled", return_value=False), \
                     unittest.mock.patch.object(hypr_ipc, "query_binds", return_value=None):
                    self.assertTrue(e.switch_mode("windows", sync_persistence=False))
                    self.assertTrue(_paths.OVERLAY_FILE.exists())
                    records = json.loads(_paths.OVERLAY_FILE.read_text(encoding="utf-8"))
                    self.assertTrue(records)
                    self.assertTrue(all(r.get("native_unbound") is True for r in records))
                    self.assertTrue(all(r.get("native_restorable") is False for r in records))

                    reload_calls = []
                    e._reload_hyprland = lambda: reload_calls.append(1) or False
                    self.assertFalse(e.restore(sync_persistence=False))
                    self.assertEqual(reload_calls, [1])
                    self.assertTrue(_paths.OVERLAY_FILE.exists(), "OVERLAY_FILE must stay intact on failed reload")

                    e._reload_hyprland = lambda: reload_calls.append(2) or True
                    self.assertTrue(e.restore(sync_persistence=False))
                    self.assertEqual(reload_calls, [1, 2])
                    self.assertFalse(_paths.OVERLAY_FILE.exists())

    def test_3_teardown_unbinds_fixed_force_restores_layouts_and_preserves_persistence(self):
        """teardown(), CLI `restore --teardown`, and daemon SIGTERM unbind fixed_bindings,
        force-restore floating/scrolling layouts, and never overwrite persistence.json."""
        from engine.omnipal import paths as _paths
        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            env = self._isolated_env(t)
            with unittest.mock.patch.dict(os.environ, env):
                _paths._resolve_run_dir()
                e = OmniPalEngine(PROJECT_ROOT)
                e._eval_lua = lambda code: True
                e._eval_lua_strict = lambda code: True
                e._apply_window_policy = lambda *a, **k: True
                e.set_persistence(True, profile="mac", window_policy="floating", titlebars=True)
                persist_before = _paths.persistence_file_path().read_bytes()

                layouts = t / "state" / "omarchy" / "workspace-layouts"
                layouts.mkdir(parents=True)
                (layouts / "1.lua").write_text('o.workspace_mode({ workspace = "1", mode = "floating" })\n', encoding="utf-8")
                (layouts / "3.lua").write_text('o.workspace_mode({ workspace = "3", mode = "scrolling" })\n', encoding="utf-8")
                e._saved_workspace_layouts = {"1": "dwindle", "3": "scrolling"}
                e._set_applied_window_mode("floating")
                e.window_policy = "floating"
                e._write_state("mac", 37, policy="floating")
                e._write_active_overlay([{"action": "close_window", "combo": "SUPER + Q", "name": "Close"}])
                e._default_workspace_layout = lambda: "dwindle"

                evals, stricts = [], []
                e._eval_lua = lambda code: evals.append(code) or True
                e._eval_lua_strict = lambda code: stricts.append(code) or True

                self.assertTrue(e.teardown())
                joined_eval = "\n".join(evals)
                for fixed_combo in e.fixed_combos():
                    self.assertIn(f'hl.unbind("{fixed_combo}")', joined_eval)
                    self.assertNotIn(f'o.bind("{fixed_combo}"', joined_eval)
                self.assertTrue(any('workspace = "1", mode = "dwindle"' in c and 'workspace = "3", mode = "scrolling"' in c for c in stricts))
                self.assertFalse((layouts / "1.lua").exists())
                self.assertIn('mode = "scrolling"', (layouts / "3.lua").read_text(encoding="utf-8"))
                self.assertEqual(e._get_applied_window_mode(), "tiled")
                self.assertFalse(_paths.OVERLAY_FILE.exists())
                self.assertEqual(_paths.persistence_file_path().read_bytes(), persist_before)

                # CLI `omni-profile restore --teardown`
                _paths.OVERLAY_FILE.write_text(json.dumps([{"combo": "ALT + F4", "name": "x"}]), encoding="utf-8")
                cli_env = dict(os.environ, **env, PATH=f"{PROJECT_ROOT / 'tests' / 'fakebin'}:{os.environ.get('PATH', '')}")
                res = subprocess.run(
                    [sys.executable, str(PROJECT_ROOT / "bin" / "omni-profile"), "restore", "--teardown"],
                    env=cli_env, capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertFalse(_paths.OVERLAY_FILE.exists())
                self.assertEqual(_paths.persistence_file_path().read_bytes(), persist_before)

                # Daemon SIGTERM runs teardown() and preserves persistence.json
                import signal as _sig, time as _time
                (t / "rt" / "hypr" / "sigtest").mkdir(parents=True)
                (t / "rt" / "hypr" / "sigtest" / ".socket.sock").touch()
                (t / "rt" / "hypr" / "sigtest" / ".socket2.sock").touch()
                d_env = dict(cli_env, HYPRLAND_INSTANCE_SIGNATURE="sigtest")
                proc = subprocess.Popen(
                    [sys.executable, str(PROJECT_ROOT / "bin" / "omni-profile"), "daemon"],
                    env=d_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                try:
                    deadline = _time.monotonic() + 10.0
                    while _time.monotonic() < deadline:
                        if _paths.PID_FILE.exists() and _paths.STATE_FILE.exists():
                            st = json.loads(_paths.STATE_FILE.read_text(encoding="utf-8"))
                            if st.get("mode") == "mac":
                                break
                        _time.sleep(0.05)
                    persist_before_sigterm = _paths.persistence_file_path().read_bytes()
                    proc.send_signal(_sig.SIGTERM)
                    out, err = proc.communicate(timeout=10)
                    self.assertEqual(proc.returncode, 0, f"daemon failed: {out}\n{err}")
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate()
                self.assertFalse(_paths.PID_FILE.exists())
                self.assertFalse(_paths.OVERLAY_FILE.exists())
                self.assertEqual(_paths.persistence_file_path().read_bytes(), persist_before_sigterm)
                p_after = json.loads(_paths.persistence_file_path().read_text(encoding="utf-8"))
                self.assertTrue(p_after["enabled"])
                self.assertEqual(p_after["profile"], "mac")
                self.assertEqual(p_after["window_policy"], "floating")
                self.assertTrue(p_after["titlebars"])

    def test_4_corrupt_persistence_warns_disabled_and_rules_benchmark_preserve_it(self):
        """Corrupted persistence.json warns and returns enabled=False; apply_app_rule and benchmark never mutate it."""
        from engine.omnipal import paths as _paths
        with tempfile.TemporaryDirectory() as td:
            env = self._isolated_env(Path(td))
            with unittest.mock.patch.dict(os.environ, env):
                _paths._resolve_run_dir()
                e = OmniPalEngine(PROJECT_ROOT)
                e._eval_lua = lambda code: True
                e._eval_lua_strict = lambda code: True
                e._apply_window_policy = lambda *a, **k: True
                ppath = _paths.persistence_file_path()
                ppath.parent.mkdir(parents=True, exist_ok=True)

                for bad_text in ("{not valid json", "[1, 2, 3]"):
                    ppath.write_text(bad_text, encoding="utf-8")
                    err = io.StringIO()
                    with contextlib.redirect_stderr(err):
                        st = e.get_persistence_status()
                    self.assertFalse(st["enabled"], bad_text)
                    self.assertIsNone(st["profile"])
                    self.assertIn("Warning:", err.getvalue())
                    self.assertEqual(ppath.read_text(encoding="utf-8"), bad_text)

                self.assertTrue(e.set_persistence(True, profile="windows", window_policy="follow-profile"))
                before_bytes = ppath.read_bytes()

                e.save_app_rules({"enabled": True, "rules": [{"class": "code", "match": "exact", "mode": "mac"}]})
                self.assertEqual(e.apply_app_rule("code"), "mac")
                self.assertEqual(e.get_state()["mode"], "mac")
                self.assertEqual(ppath.read_bytes(), before_bytes)

                e.benchmark()
                self.assertEqual(ppath.read_bytes(), before_bytes)

    def test_5_dynamic_run_dir_redirection_has_no_stale_paths(self):
        """Changing OMNIPAL_RUN_DIR updates paths.STATE_FILE and paths.OVERLAY_FILE dynamically."""
        from engine.omnipal import paths as _paths
        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            run_a, run_b = t / "run_a", t / "run_b"
            cfg = t / "cfg" / "omnipal"
            base = {"OMNIPAL_CONFIG_DIR": str(cfg), "OMNIPAL_DRY_RUN": "1"}
            with unittest.mock.patch.dict(os.environ, {**base, "OMNIPAL_RUN_DIR": str(run_a)}):
                ea = OmniPalEngine(PROJECT_ROOT)
                ea._eval_lua = lambda code: True
                ea._apply_window_policy = lambda *a, **k: True
                self.assertTrue(ea.switch_mode("windows", sync_persistence=False))
                self.assertEqual(_paths.STATE_FILE, run_a / "state.json")
                self.assertEqual(_paths.OVERLAY_FILE, run_a / "active_overlay.json")
                self.assertTrue((run_a / "state.json").exists())
                self.assertTrue((run_a / "active_overlay.json").exists())

            snap_a_state = (run_a / "state.json").read_bytes()
            snap_a_overlay = (run_a / "active_overlay.json").read_bytes()

            with unittest.mock.patch.dict(os.environ, {**base, "OMNIPAL_RUN_DIR": str(run_b)}):
                eb = OmniPalEngine(PROJECT_ROOT)
                eb._eval_lua = lambda code: True
                eb._apply_window_policy = lambda *a, **k: True
                self.assertTrue(eb.switch_mode("mac", sync_persistence=False))
                self.assertEqual(_paths.STATE_FILE, run_b / "state.json")
                self.assertEqual(_paths.OVERLAY_FILE, run_b / "active_overlay.json")
                self.assertEqual(engine_module.STATE_FILE, run_b / "state.json")
                self.assertEqual(engine_module.OVERLAY_FILE, run_b / "active_overlay.json")
                self.assertTrue((run_b / "state.json").exists())
                self.assertTrue((run_b / "active_overlay.json").exists())

            self.assertEqual((run_a / "state.json").read_bytes(), snap_a_state)
            self.assertEqual((run_a / "active_overlay.json").read_bytes(), snap_a_overlay)

    def test_6_combo_key_aliases_block_bypass_and_cli_help_creates_zero_files(self):
        """Modifier aliases cannot bypass protected/fixed checks, and `--help` creates no files."""
        from engine.omnipal.profiles import (
            combo_key, filter_profile_bindings, find_protected_violations,
            validate_fixed_bindings, validate_protected_bindings,
        )
        self.assertEqual(combo_key("WIN", "space"), combo_key("SUPER", "space"))
        self.assertEqual(combo_key("LOGO", "space"), combo_key("SUPER", "space"))
        self.assertEqual(combo_key("MOD4", "space"), combo_key("SUPER", "space"))
        self.assertEqual(combo_key("MOD4 CONTROL", "/"), combo_key("SUPER CTRL", "slash"))

        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            evil_prot = {"id": "evilp", "bindings": [{"action": "lock_screen", "mod": "WIN", "key": "space"}]}
            evil_fixed = {"id": "evilf", "bindings": [
                {"action": "lock_screen", "mod": "LOGO ALT", "key": "I"},
                {"action": "lock_screen", "mod": "MOD4 CONTROL", "key": "slash"},
            ]}
            self.assertTrue(find_protected_violations(PROJECT_ROOT, {"evilp": evil_prot}))

            p_file = t / "evilp.json"
            p_file.write_text(json.dumps(evil_prot), encoding="utf-8")
            f_file = t / "evilf.json"
            f_file.write_text(json.dumps(evil_fixed), encoding="utf-8")
            actions = {a["id"]: a for a in json.loads((PROJECT_ROOT / "schema" / "actions.json").read_text(encoding="utf-8"))["actions"]}
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertFalse(validate_protected_bindings(PROJECT_ROOT, [p_file]))
                self.assertFalse(validate_fixed_bindings(PROJECT_ROOT, actions, [f_file]))

            fixed = json.loads((PROJECT_ROOT / "schema" / "fixed_bindings.json").read_text(encoding="utf-8"))["bindings"]
            with contextlib.redirect_stderr(io.StringIO()):
                kept = filter_profile_bindings(PROJECT_ROOT, "evil", evil_prot["bindings"] + evil_fixed["bindings"], fixed)
            self.assertEqual(kept, [])

            # CLI `--help`, `--version`, `status`, `list` create zero files in empty OMNIPAL_RUN_DIR/CONFIG_DIR
            empty_cfg = t / "empty_cfg" / "omnipal"
            empty_run = t / "empty_run" / "omnipal"
            cli_env = {
                "PATH": f"{PROJECT_ROOT / 'tests' / 'fakebin'}:{os.environ.get('PATH', '')}",
                "HOME": str(t),
                "XDG_CONFIG_HOME": str(t / "empty_cfg"),
                "XDG_RUNTIME_DIR": str(t / "empty_run"),
                "OMNIPAL_CONFIG_DIR": str(empty_cfg),
                "OMNIPAL_RUN_DIR": str(empty_run),
                "OMNIPAL_DRY_RUN": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            for argv in (["--help"], ["-V"]):
                r = subprocess.run(
                    [sys.executable, str(PROJECT_ROOT / "bin" / "omni-profile"), *argv],
                    env=cli_env, capture_output=True, text=True, timeout=15,
                )
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertFalse(empty_cfg.exists(), argv)
                self.assertFalse(empty_run.exists(), argv)

    def test_7_toggle_desktop_works_on_tiled_and_floating_workspaces(self):
        """toggle_desktop moves tiled workspace windows to special:omnipal_desktop_<ws> and back,
        and invokes omarchy-hyprland-window-minimize on floating workspaces."""
        from engine.omnipal import hypr_ipc, paths as _paths
        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            env = self._isolated_env(t)
            with unittest.mock.patch.dict(os.environ, env):
                _paths._resolve_run_dir()
                e = OmniPalEngine(PROJECT_ROOT)
                e.get_active_workspace_info = lambda: {"id": 1}

                # (a) Tiled workspace: moves normal mapped windows to special:omnipal_desktop_1 and back
                windows = [
                    {"address": "0x111", "mapped": True, "hidden": False, "pinned": False, "workspace": {"id": 1}},
                    {"address": "0x222", "mapped": True, "hidden": False, "pinned": False, "workspace": {"id": 1}},
                    {"address": "0x333", "mapped": True, "hidden": False, "pinned": True, "workspace": {"id": 1}},
                    {"address": "0x444", "mapped": True, "hidden": True, "pinned": False, "workspace": {"id": 1}},
                ]
                evals = []
                e.get_windows = lambda: list(windows)
                e.get_workspace_layout = lambda ws_id=None: "dwindle"
                e._eval_lua = lambda code: evals.append(code) or True

                self.assertTrue(e.toggle_desktop())
                state_f = _paths.RUN_DIR / "desktop_minimized_1.json"
                self.assertTrue(state_f.exists())
                self.assertEqual(json.loads(state_f.read_text(encoding="utf-8")), ["0x111", "0x222"])
                self.assertIn("special:omnipal_desktop_1", evals[-1])
                self.assertIn("address:0x111", evals[-1])
                self.assertIn("address:0x222", evals[-1])
                self.assertNotIn("0x333", evals[-1])
                self.assertNotIn("0x444", evals[-1])

                # Second toggle with no visible windows on workspace 1 restores them
                windows = []
                evals.clear()
                self.assertTrue(e.toggle_desktop())
                self.assertFalse(state_f.exists())
                self.assertIn('workspace = "1"', evals[-1])
                self.assertIn("address:0x111", evals[-1])
                self.assertIn("address:0x222", evals[-1])

                # (b) Floating workspace with omarchy-hyprland-window-minimize present
                fake_bin = t / "bin"
                fake_bin.mkdir()
                min_bin = fake_bin / "omarchy-hyprland-window-minimize"
                min_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                min_bin.chmod(0o755)
                windows = [{"address": "0xaaa", "mapped": True, "hidden": False, "pinned": False, "workspace": {"id": 1}}]
                e.get_windows = lambda: list(windows)
                e.get_workspace_layout = lambda ws_id=None: "floating"
                called = []
                with unittest.mock.patch.dict(os.environ, {"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}", "OMNIPAL_DRY_RUN": "0"}):
                    with unittest.mock.patch("engine.omnipal.window_ops.dock_visibility", return_value="first-app"), \
                         unittest.mock.patch("engine.omnipal.window_ops.subprocess.run", side_effect=lambda cmd, **kw: called.append(list(cmd)) or subprocess.CompletedProcess(cmd, 0)):
                        self.assertTrue(e.toggle_desktop())
                    with unittest.mock.patch("engine.omnipal.window_ops.dock_visibility", return_value="off"):
                        self.assertTrue(e.toggle_desktop())
                        self.assertIn("special:omnipal_desktop_1", evals[-1])
                        self.assertIn("address:0xaaa", evals[-1])
                self.assertEqual(called, [["omarchy-hyprland-window-minimize", "0xaaa"]])

    def test_8_omarchy_version_dev_and_padding(self):
        """omarchy_version.py handles 4.5 == (4,5,0), dev / omarchy-version / omarchy-dev, and ignores 4.0.0.alpha."""
        from engine import omarchy_version as ov
        self.assertEqual(ov._vpad(ov._vtuple("4.5"), ov._vtuple("4.5.0")), ((4, 5, 0), (4, 5, 0)))
        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            fake_bin = t / "bin"
            fake_bin.mkdir()
            clean_env = {"PATH": str(fake_bin), "OMARCHY_PATH": str(t / "omarchy")}

            # 1. 4.5 vs minOmarchy 4.5.0 -> ok
            with unittest.mock.patch.dict(os.environ, {**clean_env, "OMNIPAL_OMARCHY_VERSION": "4.5"}):
                r = ov.check_omarchy_version(PROJECT_ROOT)
                self.assertEqual(r["status"], "ok")
                self.assertEqual(r["detected"], "4.5")

            # 2. OMNIPAL_OMARCHY_VERSION=dev -> ok
            for dev_val in ("dev", "dev (abc123)"):
                with unittest.mock.patch.dict(os.environ, {**clean_env, "OMNIPAL_OMARCHY_VERSION": dev_val}):
                    r = ov.check_omarchy_version(PROJECT_ROOT)
                    self.assertEqual(r["status"], "ok")
                    self.assertEqual(r["detected"], "dev")

            # 3. `omarchy-version` CLI returning dev
            ov_cli = fake_bin / "omarchy-version"
            ov_cli.write_text("#!/bin/sh\necho 'dev (main)'\n", encoding="utf-8")
            ov_cli.chmod(0o755)
            with unittest.mock.patch.dict(os.environ, clean_env):
                os.environ.pop("OMNIPAL_OMARCHY_VERSION", None)
                r = ov.check_omarchy_version(PROJECT_ROOT)
                self.assertEqual(r["status"], "ok")
                self.assertEqual(r["detected"], "dev")
            ov_cli.unlink()

            # 4. `pacman -Q omarchy-dev`
            pac_cli = fake_bin / "pacman"
            pac_cli.write_text("#!/bin/sh\nif [ \"$2\" = \"omarchy-dev\" ]; then echo 'omarchy-dev 4.5.0.r7.gabc-1'; exit 0; fi\nexit 1\n", encoding="utf-8")
            pac_cli.chmod(0o755)
            with unittest.mock.patch.dict(os.environ, clean_env):
                os.environ.pop("OMNIPAL_OMARCHY_VERSION", None)
                r = ov.check_omarchy_version(PROJECT_ROOT)
                self.assertEqual(r["status"], "ok")
            pac_cli.unlink()

            # 5. $OMARCHY_PATH/version with 4.0.0.alpha placeholder is ignored -> unknown
            (t / "omarchy").mkdir()
            (t / "omarchy" / "version").write_text("4.0.0.alpha\n", encoding="utf-8")
            with unittest.mock.patch.dict(os.environ, clean_env):
                os.environ.pop("OMNIPAL_OMARCHY_VERSION", None)
                r = ov.check_omarchy_version(PROJECT_ROOT)
                self.assertEqual(r["status"], "unknown")


class TestFloatingSizePresets(BaseOmniTestCase):
    """Tests for floating window size presets (native, golden, silver, area-golden)."""

    def setUp(self):
        super().setUp()
        self.engine = OmniPalEngine(PROJECT_ROOT)

    def test_set_floating_size_persists_and_applies_lua(self):
        e = self.engine
        self.assertEqual(e.get_floating_size(), "native")
        self.assertFalse(e.set_floating_size("bogus"))

        fd, sock_path = tempfile.mkstemp(prefix="omnipal-fake-sock-")
        os.close(fd)
        orig_sock = _engine_core.find_socket2_path
        _engine_core.find_socket2_path = lambda: Path(sock_path)
        try:
            lua_calls = []
            e._eval_lua = lambda code: lua_calls.append(code) or True
            e.get_active_workspace_info = lambda: {"id": 2}
            e.get_effective_window_mode = lambda *a, **k: "floating"

            self.assertTrue(e.set_floating_size("golden", source="test"))
            self.assertEqual(e.get_floating_size(), "golden")
            self.assertEqual(e.get_state().get("floating_size"), "golden")
            self.assertEqual(e.get_persisted_floating_size(), "golden")
            self.assertTrue(any("w = 0.618, h = 0.7" in c for c in lua_calls))

            from engine.omnipal.window_ops import FLOATING_CASCADE_CYCLE, FLOATING_CASCADE_STEP_PX
            self.assertEqual(FLOATING_CASCADE_STEP_PX, 48)
            self.assertEqual(FLOATING_CASCADE_CYCLE, 5)
            cascade_lua = e._build_floating_size_lua("golden", ws_id="1", resize_existing=True)
            self.assertIn("(step % 5) * 48 - 96", cascade_lua)
            self.assertNotIn("* 24 - 48", cascade_lua)
            self.assertIn("max_x", cascade_lua)
            self.assertIn("max_y", cascade_lua)
            self.assertIn("R.omnipal_float_place = place_preset", cascade_lua)
            self.assertIn("local fn = R.omnipal_float_place;", cascade_lua)

            self.assertTrue(e.set_floating_size("silver", source="test"))
            self.assertEqual(e.get_floating_size(), "silver")
            self.assertTrue(any("w = 0.7, h = 0.78" in c for c in lua_calls))

            self.assertTrue(e.set_floating_size("area-golden", source="test"))
            self.assertEqual(e.get_floating_size(), "area-golden")
            self.assertTrue(any("w = 0.75, h = 0.82" in c for c in lua_calls))

            # Rollback if compositor rejects Lua update
            e._eval_lua = lambda code: False
            self.assertFalse(e.set_floating_size("native", source="test"))
            self.assertEqual(e.get_floating_size(), "area-golden")

            e._eval_lua = lambda code: lua_calls.append(code) or True
            self.assertTrue(e.set_floating_size("native", source="test"))
            self.assertIn("R.omnipal_float_size = nil", lua_calls[-1])
        finally:
            _engine_core.find_socket2_path = orig_sock
            Path(sock_path).unlink(missing_ok=True)

    def test_cli_floating_size_and_bar_widget_wiring(self):
        bin_path = str(PROJECT_ROOT / "bin" / "omni-profile")
        with tempfile.TemporaryDirectory() as td:
            env = dict(
                os.environ,
                PYTHONDONTWRITEBYTECODE="1",
                OMNIPAL_RUN_DIR=str(Path(td) / "rt"),
                OMNIPAL_CONFIG_DIR=str(Path(td) / "cfg"),
            )
            p_ro = subprocess.run([bin_path, "floating-size", "--json"], capture_output=True, text=True, env=env)
            self.assertEqual(p_ro.returncode, 0, p_ro.stderr)
            data_ro = json.loads(p_ro.stdout)
            self.assertEqual(data_ro["floating_size"], "native")
            self.assertEqual(data_ro["presets"], ["native", "golden", "silver", "area-golden"])

            p_set = subprocess.run([bin_path, "floating-size", "set", "silver", "--json"], capture_output=True, text=True, env=env)
            self.assertEqual(p_set.returncode, 0, p_set.stderr)
            self.assertEqual(json.loads(p_set.stdout)["floating_size"], "silver")

        bar = (PROJECT_ROOT / "plugins" / "omni.mode-indicator" / "BarWidget.qml").read_text(encoding="utf-8")
        model = (PROJECT_ROOT / "plugins" / "omni.mode-indicator" / "Model.js").read_text(encoding="utf-8")
        for token in ("floatingSizeOptions", "floatSizeBase", "setFloatingSize", '"floating-size", "set", norm'):
            self.assertIn(token, bar)
        for preset in ('"native"', '"golden"', '"silver"', '"area-golden"'):
            self.assertIn(preset, model)


class TestMigrationPolish(TestV190BehavioralRegressions):
    def test_conditional_forward_lua_and_validation(self):
        from engine.omnipal.profiles import forward_lua, load_terminal_patterns, validate_profile_file
        pats = load_terminal_patterns()
        lua = forward_lua(
            ["CTRL"],
            "L",
            pats,
            when_apps=["browser"],
            fallback_lua='hl.dispatch(hl.dsp.exec_cmd("omarchy-hyprland-workspace-layout-toggle"))',
        )
        self.assertIn("chromium-based-browser", lua)
        self.assertIn("firefox-based-browser", lua)
        self.assertIn("omarchy-hyprland-workspace-layout-toggle", lua)
        self.assertIn("if not matched then", lua)

        lua_ed = forward_lua(["CTRL"], "P", pats, when_apps=["editor"])
        self.assertIn("jetbrains-", lua_ed)
        self.assertIn("cursor", lua_ed)

        actions = {
            a["id"]: a
            for a in json.loads((PROJECT_ROOT / "schema" / "actions.json").read_text(encoding="utf-8"))["actions"]
        }
        with tempfile.TemporaryDirectory() as td:
            bad1 = Path(td) / "bad_when.json"
            bad1.write_text(json.dumps({
                "id": "badwhen",
                "bindings": [{"action": "forward_shortcut", "mod": "SUPER", "key": "L", "forward": "CTRL L", "when_apps": []}],
            }), encoding="utf-8")
            self.assertFalse(validate_profile_file(bad1, actions))

            bad2 = Path(td) / "bad_fb.json"
            bad2.write_text(json.dumps({
                "id": "badfb",
                "bindings": [{"action": "forward_shortcut", "mod": "SUPER", "key": "L", "forward": "CTRL L", "when_apps": ["browser"], "fallback_action": "omarchy_workspace_layout"}],
            }), encoding="utf-8")
            self.assertFalse(validate_profile_file(bad2, actions))

            good = Path(td) / "good_cond.json"
            good.write_text(json.dumps({
                "id": "goodcond",
                "bindings": [{"action": "forward_shortcut", "mod": "SUPER", "key": "L", "forward": "CTRL L", "when_apps": ["browser"], "fallback_action": "cycle_workspace_layout"}],
            }), encoding="utf-8")
            self.assertTrue(validate_profile_file(good, actions))

    def test_mac_conditional_forwarding_and_lua_dispatchers(self):
        from engine.omnipal.profiles import LUA_DISPATCHERS
        self.assertIn("o.workspaces.move_window_to_monitor", LUA_DISPATCHERS["move_window_monitor_left"])
        self.assertIn("o.workspaces.move_window_to_monitor", LUA_DISPATCHERS["move_window_monitor_right"])
        self.assertIn("bring_to_top", LUA_DISPATCHERS["app_switch_next"])
        self.assertIn("alter_zorder", LUA_DISPATCHERS["app_switch_prev"])

        with tempfile.TemporaryDirectory() as td:
            env = self._isolated_env(Path(td))
            with unittest.mock.patch.dict(os.environ, env):
                e = OmniPalEngine(PROJECT_ROOT)
                mac_bindings = e.profiles["mac"]["bindings"]
                ops, records = e._build_bind_ops(mac_bindings)
                lua = "\n".join(ops)
                self.assertIn("omarchy-hyprland-workspace-layout-toggle", lua)
                self.assertIn("chromium-based-browser", lua)
                self.assertIn('local k = "Left"', lua)
                self.assertIn('local k = "Right"', lua)
                self.assertEqual(len(records), len(mac_bindings))

    def test_toggle_desktop_respects_minimized_dock_and_moved_windows(self):
        from engine.omnipal import paths as _paths
        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            env = self._isolated_env(t)
            with unittest.mock.patch.dict(os.environ, env):
                _paths._resolve_run_dir()
                e = OmniPalEngine(PROJECT_ROOT)
                e.get_active_workspace_info = lambda: {"id": 1}

                # Dock-minimized window on special:minimized is ignored during minimize on ws 1
                windows_initial = [
                    {"address": "0x111", "mapped": True, "hidden": False, "pinned": False, "workspace": {"id": 1, "name": "1"}},
                    {"address": "0x999", "mapped": True, "hidden": False, "pinned": False, "workspace": {"id": -98, "name": "special:minimized"}, "tags": ["omarchy-minimized-from-1"]},
                ]
                evals = []
                e.get_windows = lambda: list(windows_initial)
                e.get_workspace_layout = lambda ws_id=None: "dwindle"
                e._eval_lua = lambda code: evals.append(code) or True

                self.assertTrue(e.toggle_desktop())
                self.assertIn("0x111", evals[-1])
                self.assertNotIn("0x999", evals[-1])

                # Simulate 0x222 in state file moved to ws 2 by user, and 0x333 minimized to Dock
                state_f = _paths.RUN_DIR / "desktop_minimized_1.json"
                state_f.write_text(json.dumps(["0x111", "0x222", "0x333"]), encoding="utf-8")
                windows_after = [
                    {"address": "0x111", "mapped": True, "hidden": False, "pinned": False, "workspace": {"id": -99, "name": "special:omnipal_desktop_1"}},
                    {"address": "0x222", "mapped": True, "hidden": False, "pinned": False, "workspace": {"id": 2, "name": "2"}},
                    {"address": "0x333", "mapped": True, "hidden": False, "pinned": False, "workspace": {"id": -98, "name": "special:minimized"}, "tags": ["omarchy-minimized-from-1*"]},
                ]
                e.get_windows = lambda: list(windows_after)
                evals.clear()
                self.assertTrue(e.toggle_desktop())
                self.assertIn("address:0x111", evals[-1])
                self.assertIn("address:0x333", evals[-1])
                self.assertIn("-omarchy-minimized-from-1", evals[-1])
                self.assertNotIn("address:0x222", evals[-1])

    def test_doctor_verifies_overlay_by_combo_and_description(self):
        from engine.omnipal import hypr_ipc, paths as _paths
        with tempfile.TemporaryDirectory() as td:
            env = self._isolated_env(Path(td))
            with unittest.mock.patch.dict(os.environ, env):
                _paths._resolve_run_dir()
                e = OmniPalEngine(PROJECT_ROOT)
                e.check_installation = lambda fix=False: {"problems": []}
                e._write_active_overlay([
                    {"action": "minimize_window", "combo": "SUPER + M", "name": "最小化窗口到 Dock"},
                    {"action": "minimize_window", "combo": "SUPER + H", "name": "最小化窗口到 Dock"},
                ])
                live_binds = [
                    {
                        "modmask": 64,
                        "key": "M",
                        "keycode": 0,
                        "description": "最小化窗口到 Dock",
                        "dispatcher": "exec",
                        "arg": "omarchy-hyprland-window-minimize",
                    }
                ]
                with unittest.mock.patch.object(hypr_ipc, "query_binds", return_value=live_binds):
                    rep = e.doctor()
                self.assertEqual(rep["overlay"]["verified_in_hyprland"], 1)
                self.assertEqual(rep["overlay"]["missing"], ["SUPER + H"])
                self.assertFalse(rep["healthy"])

    def test_lock_screen_restore_window_and_print_alignment(self):
        from engine.omnipal.profiles import LUA_DISPATCHERS
        actions = {
            a["id"]: a
            for a in json.loads((PROJECT_ROOT / "schema" / "actions.json").read_text(encoding="utf-8"))["actions"]
        }
        self.assertEqual(actions["lock_screen"]["default_arg"], "omarchy-system-lock")

        rw_lua = LUA_DISPATCHERS["restore_window"]
        self.assertIn("omarchy-floating-workspace", rw_lua)
        self.assertIn("omni-profile snap restore", rw_lua)

        with tempfile.TemporaryDirectory() as td:
            env = self._isolated_env(Path(td))
            with unittest.mock.patch.dict(os.environ, env):
                e = OmniPalEngine(PROJECT_ROOT)
                core_by_key = {b["key"]: b["action"] for b in e.omarchy_core_bindings()}
        self.assertEqual(core_by_key.get("Print"), "screenshot_interactive")

    def test_daemon_coalesces_double_configreloaded_burst(self):
        import socket
        import threading
        import time
        from engine.omnipal import daemon

        with tempfile.TemporaryDirectory() as td:
            sock_path = Path(td) / ".socket2.sock"
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(str(sock_path))
            srv.listen(2)
            srv.settimeout(2.0)

            stop_event = threading.Event()
            reload_times = []
            first_done = threading.Event()
            second_done = threading.Event()

            def fake_reload(eng):
                reload_times.append(time.monotonic())
                if len(reload_times) == 1:
                    first_done.set()
                elif len(reload_times) == 2:
                    second_done.set()

            mock_engine = unittest.mock.MagicMock()
            conn = None
            worker = None
            try:
                with (
                    unittest.mock.patch.object(daemon, "find_socket2_path", return_value=sock_path),
                    unittest.mock.patch.object(daemon, "_settle_on_connect"),
                    unittest.mock.patch.object(daemon, "_handle_config_reload", side_effect=fake_reload),
                ):
                    worker = threading.Thread(
                        target=daemon._watch_hyprland_socket2,
                        args=(mock_engine, stop_event),
                        kwargs={"reload_settle_delay": 0.06},
                        daemon=True,
                    )
                    worker.start()

                    conn, _ = srv.accept()
                    conn.sendall(b"configreloaded>>\n")
                    time.sleep(0.025)
                    t_second = time.monotonic()
                    conn.sendall(b"configreloaded>>\n")

                    self.assertTrue(first_done.wait(1.5), "First coalesced reload did not fire")
                    time.sleep(0.03)
                    self.assertEqual(len(reload_times), 1)
                    self.assertGreaterEqual(reload_times[0], t_second)

                    conn.sendall(b"configreloaded>>\n")
                    self.assertTrue(second_done.wait(1.5), "Subsequent reload was suppressed")
                    self.assertEqual(len(reload_times), 2)
            finally:
                stop_event.set()
                if conn is not None:
                    try:
                        conn.close()
                    except OSError:
                        pass
                try:
                    srv.close()
                except OSError:
                    pass
                if worker is not None:
                    worker.join(timeout=2.0)
                    self.assertFalse(worker.is_alive())

    def test_write_workspace_layout_file_is_idempotent(self):
        from engine.omnipal import paths as _paths

        with tempfile.TemporaryDirectory() as td:
            env = self._isolated_env(Path(td))
            with unittest.mock.patch.dict(os.environ, env):
                _paths._resolve_run_dir()
                e = OmniPalEngine(PROJECT_ROOT)
                e._write_workspace_layout_file("1", "floating")
                mode_file = e._workspace_layouts_dir() / "1.lua"
                self.assertTrue(mode_file.exists())
                st1 = mode_file.stat()

                e._write_workspace_layout_file("1", "floating")
                st2 = mode_file.stat()
                self.assertEqual(st2.st_ino, st1.st_ino)
                self.assertEqual(st2.st_mtime_ns, st1.st_mtime_ns)

                e._write_workspace_layout_file("1", "scrolling")
                self.assertIn('mode = "scrolling"', mode_file.read_text(encoding="utf-8"))


class TestV2EngineHardening(unittest.TestCase):
    """v2.0.0 backend hardening: durable layout ledger, reinject identity, workspace events, locks."""

    def tearDown(self):
        _ensure_global_test_env()
        super().tearDown()

    def _isolated_env(self, tmp_path: Path) -> dict:
        cfg = tmp_path / "cfg"
        run = tmp_path / "rt"
        state = tmp_path / "state"
        for d in (cfg, run, state):
            d.mkdir(parents=True, exist_ok=True)
        return {
            "HOME": str(tmp_path),
            "XDG_CONFIG_HOME": str(cfg),
            "XDG_RUNTIME_DIR": str(run),
            "XDG_STATE_HOME": str(state),
            "OMNIPAL_CONFIG_DIR": str(cfg / "omnipal"),
            "OMNIPAL_RUN_DIR": str(run / "omnipal"),
            "OMNIPAL_USER_PROFILES_DIR": str(cfg / "omnipal" / "profiles"),
            "OMNIPAL_DRY_RUN": "1",
        }

    def test_workspace_layout_ledger_survives_tmpfs_wipe(self):
        """A reboot (tmpfs wiped) must not record OmniPal's own floating template as the original layout."""
        from engine.omnipal import paths as _paths

        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            env = self._isolated_env(t)
            with unittest.mock.patch.dict(os.environ, env):
                _paths._resolve_run_dir()
                sock_path = t / "sock"
                sock_path.touch()
                e = OmniPalEngine(PROJECT_ROOT)
                e._find_socket2_path = lambda: Path(sock_path)
                e._eval_lua = lambda code: True
                e._eval_lua_strict = lambda code: True
                e._ensure_hyprbars_if_floating = lambda: None
                e._default_workspace_layout = lambda: "dwindle"
                e.get_active_workspace_info = lambda: {"id": 1}
                e._current_workspace_layout = lambda ws_id: "dwindle"
                e._write_state("mac", 0, policy="floating")
                self.assertTrue(e._apply_window_policy(force=True))
                self.assertEqual(e._saved_workspace_layouts, {"1": "dwindle"})
                lua_file = Path(env["XDG_STATE_HOME"]) / "omarchy" / "workspace-layouts" / "1.lua"
                self.assertTrue(lua_file.exists())
                ledger = _paths.workspace_layouts_ledger_file_path()
                self.assertTrue(ledger.exists())
                self.assertEqual(
                    json.loads(ledger.read_text(encoding="utf-8"))["workspaces"]["1"]["layout"],
                    "dwindle",
                )

                # Simulate reboot: the tmpfs run dir (state + applied mode) is gone.
                shutil.rmtree(_paths.RUN_DIR, ignore_errors=True)
                _paths._resolve_run_dir()
                e2 = OmniPalEngine(PROJECT_ROOT)
                e2._find_socket2_path = lambda: Path(sock_path)
                e2._eval_lua = lambda code: True
                e2._eval_lua_strict = lambda code: True
                e2._ensure_hyprbars_if_floating = lambda: None
                e2._default_workspace_layout = lambda: "dwindle"
                e2.get_active_workspace_info = lambda: {"id": 1}
                e2._write_state("mac", 0, policy="floating")
                self.assertTrue(e2._apply_window_policy(force=True))
                # The stale `mode = "floating"` file must not become the "original".
                self.assertEqual(e2._saved_workspace_layouts.get("1"), "dwindle")

                self.assertTrue(e2.teardown())
                self.assertFalse(lua_file.exists())
                self.assertEqual(e2._saved_workspace_layouts, {})
                self.assertFalse(ledger.exists(), "ledger must be removed once layouts are restored")

    def test_template_file_is_not_treated_as_original(self):
        """Without a ledger, a marked OmniPal template returns the default layout without
        falling through to `omarchy-hyprland-workspace-layout-current` (which would echo it back)."""
        from engine.omnipal import paths as _paths

        with tempfile.TemporaryDirectory() as td:
            env = self._isolated_env(Path(td))
            with unittest.mock.patch.dict(os.environ, env):
                _paths._resolve_run_dir()
                layouts = Path(env["XDG_STATE_HOME"]) / "omarchy" / "workspace-layouts"
                layouts.mkdir(parents=True)
                (layouts / "1.lua").write_text(
                    '-- omnipal-managed\no.workspace_mode({ workspace = "1", mode = "floating" })\n',
                    encoding="utf-8",
                )
                e = OmniPalEngine(PROJECT_ROOT)
                e._default_workspace_layout = lambda: "dwindle"
                # Even if omarchy-hyprland-workspace-layout-current is present and would
                # echo "floating", a marked template must short-circuit to default layout.
                def fake_cli(cmd, *a, **kw):
                    return subprocess.CompletedProcess(cmd, 0, stdout="floating\n", stderr="")
                with unittest.mock.patch("engine.omnipal.window_ops.shutil.which", return_value="/usr/bin/omarchy-hyprland-workspace-layout-current"), \
                     unittest.mock.patch("engine.omnipal.window_ops.subprocess.run", side_effect=fake_cli):
                    self.assertEqual(e._current_workspace_layout("1"), "dwindle")

    def test_native_omarchy_format_file_without_marker_survives_teardown(self):
        """Native Omarchy layout files (no -- omnipal-managed marker) must never be deleted
        by teardown, and must be recognized and backed up if OmniPal later overrides that ws."""
        from engine.omnipal import paths as _paths

        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            env = self._isolated_env(t)
            with unittest.mock.patch.dict(os.environ, env):
                _paths._resolve_run_dir()
                layouts = Path(env["XDG_STATE_HOME"]) / "omarchy" / "workspace-layouts"
                layouts.mkdir(parents=True)
                native_scroll = layouts / "5.lua"
                native_float = layouts / "6.lua"
                scroll_content = 'o.workspace_mode({ workspace = "5", mode = "scrolling" })\n'
                float_content = 'o.workspace_mode({ workspace = "6", mode = "floating" })\n'
                native_scroll.write_text(scroll_content, encoding="utf-8")
                native_float.write_text(float_content, encoding="utf-8")

                e = OmniPalEngine(PROJECT_ROOT)
                e._eval_lua = lambda code: True
                e._eval_lua_strict = lambda code: True
                self.assertEqual(e._current_workspace_layout("5"), "scrolling")
                self.assertEqual(e._current_workspace_layout("6"), "floating")

                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    self.assertTrue(e.teardown())
                self.assertTrue(native_scroll.exists(), "native scrolling layout must survive teardown")
                self.assertTrue(native_float.exists(), "native floating layout must survive teardown")
                self.assertEqual(native_scroll.read_text(encoding="utf-8"), scroll_content)
                self.assertEqual(native_float.read_text(encoding="utf-8"), float_content)
                self.assertNotIn("已清理", buf.getvalue())

    def test_user_custom_layout_file_is_backed_up_and_restored_verbatim(self):
        from engine.omnipal import paths as _paths

        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            env = self._isolated_env(t)
            with unittest.mock.patch.dict(os.environ, env):
                _paths._resolve_run_dir()
                sock_path = t / "sock"
                sock_path.touch()
                layouts = Path(env["XDG_STATE_HOME"]) / "omarchy" / "workspace-layouts"
                layouts.mkdir(parents=True)
                custom = (
                    '-- my custom layout note\n'
                    'o.workspace_mode({ workspace = "1", mode = "scrolling" })\n'
                )
                mode_file = layouts / "1.lua"
                mode_file.write_text(custom, encoding="utf-8")
                e = OmniPalEngine(PROJECT_ROOT)
                e._find_socket2_path = lambda: Path(sock_path)
                e._eval_lua = lambda code: True
                e._eval_lua_strict = lambda code: True
                e._ensure_hyprbars_if_floating = lambda: None
                e._default_workspace_layout = lambda: "dwindle"
                e.get_active_workspace_info = lambda: {"id": 1}
                e._write_state("mac", 0, policy="floating")
                self.assertTrue(e._apply_window_policy(force=True))
                self.assertEqual(e._saved_workspace_layouts.get("1"), "scrolling")
                self.assertEqual(e._layout_file_backups.get("1"), custom)
                self.assertTrue(e.teardown())
                self.assertEqual(mode_file.read_text(encoding="utf-8"), custom)
                self.assertEqual(e._saved_workspace_layouts, {})

    def test_teardown_cleans_orphan_template_without_ledger(self):
        """Post-reboot marked residue with no ledger record is deleted, while unmarked native files stay."""
        from engine.omnipal import paths as _paths

        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            env = self._isolated_env(t)
            with unittest.mock.patch.dict(os.environ, env):
                _paths._resolve_run_dir()
                layouts = Path(env["XDG_STATE_HOME"]) / "omarchy" / "workspace-layouts"
                layouts.mkdir(parents=True)
                orphan = layouts / "7.lua"
                orphan.write_text(
                    '-- omnipal-managed\no.workspace_mode({ workspace = "7", mode = "floating" })\n',
                    encoding="utf-8",
                )
                native = layouts / "8.lua"
                native.write_text(
                    'o.workspace_mode({ workspace = "8", mode = "floating" })\n',
                    encoding="utf-8",
                )
                e = OmniPalEngine(PROJECT_ROOT)
                e._eval_lua = lambda code: True
                e._eval_lua_strict = lambda code: True
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    self.assertTrue(e.teardown())
                self.assertFalse(orphan.exists())
                self.assertTrue(native.exists(), "unmarked native layout file must not be removed")
                self.assertIn("已清理", buf.getvalue())

    def test_reinject_excludes_own_overlay_from_native_ledger(self):
        """Same combo with own R[101] + native R[7]: reinject stashes only R[7], count == 1."""
        with tempfile.TemporaryDirectory() as td:
            env = self._isolated_env(Path(td))
            with unittest.mock.patch.dict(os.environ, env):
                from engine.omnipal import paths as _paths
                _paths._resolve_run_dir()
                e = OmniPalEngine(PROJECT_ROOT)
                sig = (64, "E")
                own = {"action": "file_manager", "combo": "SUPER + E", "name": "文件管理器"}
                native = {"modmask": 64, "key": "E", "dispatcher": "__lua", "arg": "7",
                          "description": "File manager"}
                own_bind = {"modmask": 64, "key": "E", "dispatcher": "__lua", "arg": "101",
                            "description": "文件管理器"}
                overlay = [own]
                evals = []
                e._eval_lua = lambda code: evals.append(code) or True
                e._live_bind_counts = lambda: {sig: 2}
                e._live_bind_details = lambda: {sig: [dict(own_bind), dict(native)]}
                e._get_active_overlay = lambda: overlay
                e._write_active_overlay = lambda recs: overlay.clear() or overlay.extend(recs) or True
                e._write_state = lambda *a, **k: None
                e._reload_hyprland = lambda: True
                e._apply_window_policy = lambda *a, **k: True
                self.assertTrue(e._reinject_active_bindings("windows"))
                code = "\n".join(evals)
                self.assertIn("R[7]", code)
                self.assertNotIn("R[101]", code)
                rec = {b["combo"]: b for b in overlay}
                self.assertTrue(rec["SUPER + E"].get("native_unbound"))
                self.assertEqual(rec["SUPER + E"].get("native_count"), 1)

    def test_strip_overlay_fails_safe_instead_of_guessing(self):
        from engine.omnipal.hypr_ipc import strip_overlay_from_details
        details = {(64, "E"): [{"description": "File manager", "dispatcher": "__lua", "arg": "7"}]}
        self.assertIsNone(
            strip_overlay_from_details(details, [{"combo": "SUPER + E", "name": "文件管理器"}])
        )

        with tempfile.TemporaryDirectory() as td:
            env = self._isolated_env(Path(td))
            with unittest.mock.patch.dict(os.environ, env):
                from engine.omnipal import paths as _paths
                _paths._resolve_run_dir()
                e = OmniPalEngine(PROJECT_ROOT)
                e._live_bind_counts = lambda: {(64, "E"): 1}
                e._live_bind_details = lambda: {
                    (64, "E"): [{"description": "File manager", "dispatcher": "__lua", "arg": "7"}]
                }
                counts, details, known = e._native_state([{"combo": "SUPER + E", "name": "文件管理器"}])
                self.assertFalse(known)
                self.assertEqual(counts, {})

    def test_native_stash_and_restore_from_live_snapshot(self):
        from engine.omnipal.hypr_ipc import _native_stash_lua, _native_unstash_lua
        fc = _FakeCompositor([("SUPER + E", "File manager")])
        native = fc.details()[(64, "E")][0]
        stash = _native_stash_lua("SUPER + E", [native], 1)
        self.assertIsNotNone(stash)
        self.assertTrue(fc.eval(stash))
        fc.unbind("SUPER + E")
        self.assertNotIn((64, "E"), fc.details())
        self.assertTrue(fc.eval(_native_unstash_lua("SUPER + E", 1)))
        self.assertEqual(fc.by_desc("File manager"), 1)

    def test_workspace_event_applies_policy_and_teardown_restores_all(self):
        from engine.omnipal import daemon, paths as _paths

        with tempfile.TemporaryDirectory() as td:
            env = self._isolated_env(Path(td))
            with unittest.mock.patch.dict(os.environ, env):
                _paths._resolve_run_dir()
                fd, sock_path = tempfile.mkstemp(prefix="omnipal-ws-sock-")
                os.close(fd)
                e = OmniPalEngine(PROJECT_ROOT)
                e._find_socket2_path = lambda: Path(sock_path)
                evals = []
                e._eval_lua = lambda code: evals.append(code) or True
                e._eval_lua_strict = lambda code: evals.append(code) or True
                e._ensure_hyprbars_if_floating = lambda: None
                e._default_workspace_layout = lambda: "dwindle"
                e._current_workspace_layout = lambda ws_id: "dwindle"
                e._get_applied_window_mode = lambda: "tiled"
                e._write_state("windows", 0, policy="floating")
                try:
                    self.assertTrue(e.apply_window_policy_to_workspace("2"))
                    self.assertEqual(e._saved_workspace_layouts.get("2"), "dwindle")
                    self.assertTrue(any('workspace = "2", mode = "floating"' in c for c in evals))
                    self.assertTrue(e.apply_window_policy_to_workspace("3"))
                    self.assertEqual(e._saved_workspace_layouts.get("3"), "dwindle")
                    evals.clear()
                    self.assertTrue(e.teardown())
                    strict = "\n".join(evals)
                    self.assertIn('workspace = "2", mode = "dwindle"', strict)
                    self.assertIn('workspace = "3", mode = "dwindle"', strict)
                    self.assertEqual(e._saved_workspace_layouts, {})
                finally:
                    Path(sock_path).unlink(missing_ok=True)

        self.assertEqual(daemon._workspace_id_from_event("workspace>>2"), "2")
        self.assertEqual(daemon._workspace_id_from_event("workspacev2>>4,4"), "4")
        self.assertIsNone(daemon._workspace_id_from_event("activewindow>>firefox,title"))

    def test_engine_lock_serializes_threads(self):
        import threading
        import time
        from engine.engine import engine_lock

        order = []
        first_inside = threading.Event()

        def worker(tag):
            with engine_lock(timeout=5.0):
                order.append(("enter", tag))
                first_inside.set()
                time.sleep(0.1)
                order.append(("exit", tag))

        a = threading.Thread(target=worker, args=("a",))
        b = threading.Thread(target=worker, args=("b",))
        a.start()
        self.assertTrue(first_inside.wait(2.0))
        b.start()
        a.join(timeout=5.0)
        b.join(timeout=5.0)
        self.assertEqual([o[0] for o in order], ["enter", "exit", "enter", "exit"])

    def test_constructor_is_read_only(self):
        from engine.omnipal import paths as _paths

        with tempfile.TemporaryDirectory() as td:
            env = self._isolated_env(Path(td))
            with unittest.mock.patch.dict(os.environ, env):
                _paths._resolve_run_dir()
                OmniPalEngine(PROJECT_ROOT)
                self.assertFalse(_paths.SNAP_LAYOUTS_FILE.exists())
                self.assertFalse(_paths.BASELINE_FILE.exists())
                self.assertFalse(_paths.STATE_FILE.exists())

    def test_switch_rolls_back_when_overlay_ledger_write_fails(self):
        with tempfile.TemporaryDirectory() as td:
            env = self._isolated_env(Path(td))
            with unittest.mock.patch.dict(os.environ, env):
                from engine.omnipal import paths as _paths
                _paths._resolve_run_dir()
                e = OmniPalEngine(PROJECT_ROOT)
                e._eval_lua = lambda code: True
                e._live_bind_counts = lambda: {}
                e._live_bind_details = lambda: {}
                e._write_active_overlay = lambda recs: False
                e._apply_window_policy = lambda *a, **k: True
                e.get_persistence_status = lambda: {"enabled": False}
                self.assertFalse(e.switch_mode("windows"))
                self.assertFalse(_paths.OVERLAY_FILE.exists())

    def test_toggle_titlebars_fails_when_hyprbars_unloaded(self):
        with tempfile.TemporaryDirectory() as td:
            env = self._isolated_env(Path(td))
            env["OMNIPAL_DRY_RUN"] = "0"
            with unittest.mock.patch.dict(os.environ, env):
                from engine.omnipal import paths as _paths, hypr_ipc
                _paths._resolve_run_dir()
                e = OmniPalEngine(PROJECT_ROOT)
                e.get_titlebars_status = lambda: False
                persisted = []
                e.set_persistence = lambda *a, **k: persisted.append(1) or True
                with unittest.mock.patch.object(hypr_ipc, "query_plugins", return_value=[]):
                    self.assertIsNone(e.toggle_titlebars())
                    self.assertFalse(e.set_titlebars(True))
                self.assertEqual(persisted, [], "failed toggle must not touch persistence")

    def test_version_is_2_0_0(self):
        from engine.omnipal.version import __version__
        self.assertEqual(__version__, "2.0.0")


if __name__ == "__main__":
    unittest.main()
