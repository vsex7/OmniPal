import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class TestSnapUndo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp_path = Path(self._tmp.name)
        self._orig_env = {}
        env_overrides = {
            "HOME": str(tmp_path / "home"),
            "XDG_CONFIG_HOME": str(tmp_path / "config"),
            "XDG_RUNTIME_DIR": str(tmp_path / "run"),
            "OMNIPAL_RUN_DIR": str(tmp_path / "run" / "omnipal"),
            "OMNIPAL_CONFIG_DIR": str(tmp_path / "config" / "omnipal"),
            "OMNIPAL_DRY_RUN": "1",
        }
        for k, v in env_overrides.items():
            self._orig_env[k] = os.environ.get(k)
            os.environ[k] = v
            if k != "OMNIPAL_DRY_RUN":
                Path(v).mkdir(parents=True, exist_ok=True)

        from engine.omnipal import paths
        paths._resolve_run_dir()

    def tearDown(self):
        for k, prev in self._orig_env.items():
            if prev is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = prev
        self._tmp.cleanup()

    def test_snap_records_pre_snap_geometry_and_deduplicates(self):
        from engine.engine import OmniPalEngine, SNAP_HISTORY_FILE

        eng = OmniPalEngine(PROJECT_ROOT)
        win_state = {
            "address": "0x55ad9177b8c0",
            "at": [400, 200],
            "size": [1100, 720],
            "floating": True,
            "fullscreen": 0,
        }

        with patch.object(eng, "get_active_window", return_value=win_state):
            # Failed eval must not push history
            with patch.object(eng, "_eval_lua", return_value=False):
                self.assertFalse(eng.snap("left", no_hud=True))
            self.assertFalse(SNAP_HISTORY_FILE.exists())

            # Successful snaps push distinct snapshots, deduplicate identical consecutive snapshots
            with patch.object(eng, "_eval_lua", return_value=True):
                self.assertTrue(eng.snap("left", no_hud=True))
                self.assertTrue(eng.snap("left", no_hud=True))
                hist = json.loads(SNAP_HISTORY_FILE.read_text(encoding="utf-8"))
                self.assertEqual(len(hist["0x55ad9177b8c0"]), 1)

                # Push 12 distinct sizes; stack caps at 10
                for i in range(12):
                    win_state = {
                        "address": "0x55ad9177b8c0",
                        "at": [100 + i * 10, 100],
                        "size": [900 + i * 10, 600],
                        "floating": True,
                        "fullscreen": 0,
                    }
                    with patch.object(eng, "get_active_window", return_value=win_state):
                        self.assertTrue(eng.snap("right", no_hud=True))

        hist = json.loads(SNAP_HISTORY_FILE.read_text(encoding="utf-8"))
        stack = hist["0x55ad9177b8c0"]
        self.assertEqual(len(stack), 10)
        self.assertEqual(stack[-1]["w"], 900 + 11 * 10)

    def test_undo_restores_floating_geometry_and_pops_atomically(self):
        from engine.engine import OmniPalEngine, SNAP_FILE, SNAP_HISTORY_FILE

        eng = OmniPalEngine(PROJECT_ROOT)
        win1 = {"address": "0xabc123", "at": [465, 215], "size": [1582, 989], "floating": True, "fullscreen": 0}
        win2 = {"address": "0xabc123", "at": [10, 44], "size": [945, 1026], "floating": True, "fullscreen": 0}

        with patch.object(eng, "_eval_lua", return_value=True):
            with patch.object(eng, "get_active_window", return_value=win1):
                self.assertTrue(eng.snap("left", no_hud=True))
            with patch.object(eng, "get_active_window", return_value=win2):
                self.assertTrue(eng.snap("five-sixths-left", no_hud=True))

        lua_calls = []
        with patch.object(eng, "get_active_window", return_value=win2):
            # Failed undo retains entry
            with patch.object(eng, "_eval_lua", return_value=False):
                self.assertFalse(eng.snap("undo", no_hud=True))
            self.assertEqual(len(json.loads(SNAP_HISTORY_FILE.read_text(encoding="utf-8"))["0xabc123"]), 2)

            # First undo restores win2 (945x1026 @ 10,44)
            with patch.object(eng, "_eval_lua", side_effect=lambda code: (lua_calls.append(code) or True)):
                self.assertTrue(eng.snap("undo", no_hud=True))
                snap_payload = json.loads(SNAP_FILE.read_text(encoding="utf-8"))
                self.assertEqual(snap_payload["zone"], "undo")
                self.assertEqual(snap_payload["restored"]["w"], 945)
                self.assertEqual(snap_payload["restored"]["h"], 1026)

                # Second undo restores win1 (1582x989 @ 465,215) and empties stack
                self.assertTrue(eng.snap("undo", no_hud=True))
                snap_payload2 = json.loads(SNAP_FILE.read_text(encoding="utf-8"))
                self.assertEqual(snap_payload2["restored"]["w"], 1582)
                self.assertEqual(snap_payload2["restored"]["h"], 989)

            # Third undo with empty stack returns False cleanly
            self.assertFalse(eng.snap("undo", no_hud=True))

        self.assertIn("x = 945, y = 1026", lua_calls[0])
        self.assertIn("x = 10, y = 44", lua_calls[0])
        self.assertIn("x = 1582, y = 989", lua_calls[1])
        self.assertIn("x = 465, y = 215", lua_calls[1])
        self.assertEqual(json.loads(SNAP_HISTORY_FILE.read_text(encoding="utf-8")), {})

    def test_undo_restores_tiled_window_state(self):
        from engine.engine import OmniPalEngine

        eng = OmniPalEngine(PROJECT_ROOT)
        tiled_win = {"address": "0xdeadbeef", "at": [20, 50], "size": [800, 900], "floating": False, "fullscreen": 0}

        with patch.object(eng, "_eval_lua", return_value=True):
            with patch.object(eng, "get_active_window", return_value=tiled_win):
                self.assertTrue(eng.snap("two-thirds-left", no_hud=True))

        calls = []
        with patch.object(eng, "get_active_window", return_value=tiled_win):
            with patch.object(eng, "_eval_lua", side_effect=lambda code: (calls.append(code) or True)):
                self.assertTrue(eng.snap("undo", no_hud=True))

        self.assertEqual(len(calls), 1)
        self.assertIn("if w.floating then hl.dispatch(hl.dsp.window.float({ action = 'toggle' })) end", calls[0])
        self.assertNotIn("hl.dsp.window.resize", calls[0])

    def test_layouts_payload_exposes_can_undo_and_depth(self):
        from engine.engine import OmniPalEngine, SNAP_FILE

        eng = OmniPalEngine(PROJECT_ROOT)
        win = {"address": "0x7777", "at": [100, 100], "size": [1000, 700], "floating": True, "fullscreen": 0}

        with patch.object(eng, "get_active_window", return_value=win):
            with patch.object(eng, "_eval_lua", return_value=True):
                self.assertTrue(eng.snap("layouts", no_hud=True))
                d0 = json.loads(SNAP_FILE.read_text(encoding="utf-8"))
                self.assertFalse(d0["can_undo"])
                self.assertEqual(d0["undo_depth"], 0)

                self.assertTrue(eng.snap("left", no_hud=True))
                self.assertTrue(eng.snap("layouts", no_hud=True))
                d1 = json.loads(SNAP_FILE.read_text(encoding="utf-8"))
                self.assertTrue(d1["can_undo"])
                self.assertEqual(d1["undo_depth"], 1)

                self.assertTrue(eng.snap("undo", no_hud=True))
                self.assertTrue(eng.snap("layouts", no_hud=True))
                d2 = json.loads(SNAP_FILE.read_text(encoding="utf-8"))
                self.assertFalse(d2["can_undo"])
                self.assertEqual(d2["undo_depth"], 0)

    def test_schema_and_profiles_register_snap_undo(self):
        actions = {
            a["id"]: a
            for a in json.loads((PROJECT_ROOT / "schema" / "actions.json").read_text(encoding="utf-8"))["actions"]
        }
        self.assertIn("snap_undo", actions)
        self.assertEqual(actions["snap_undo"]["default_arg"], "omni-profile snap undo")

        win_bindings = json.loads((PROJECT_ROOT / "profiles" / "windows.json").read_text(encoding="utf-8"))["bindings"]
        mac_bindings = json.loads((PROJECT_ROOT / "profiles" / "mac.json").read_text(encoding="utf-8"))["bindings"]
        self.assertIn({"action": "snap_undo", "mod": "SUPER SHIFT", "key": "Z"}, win_bindings)
        self.assertIn({"action": "snap_undo", "mod": "SUPER ALT SHIFT", "key": "Z"}, mac_bindings)

    def test_restore_on_floating_workspace_uses_undo_and_preserves_floating(self):
        from engine.engine import OmniPalEngine

        eng = OmniPalEngine(PROJECT_ROOT)
        float_ws_win = {
            "address": "0xface0001",
            "at": [200, 140],
            "size": [1000, 680],
            "floating": True,
            "fullscreen": 0,
            "tags": ["omarchy-floating-workspace", "omarchy-mode-floated*"],
        }

        with patch.object(eng, "get_active_window", return_value=float_ws_win):
            with patch.object(eng, "_eval_lua", return_value=True):
                self.assertTrue(eng.snap("left", no_hud=True))

            calls = []
            with patch.object(eng, "_eval_lua", side_effect=lambda code: (calls.append(code) or True)):
                self.assertTrue(eng.snap("restore", no_hud=True))

            self.assertEqual(len(calls), 1)
            self.assertIn("x = 1000, y = 680", calls[0])
            self.assertIn("x = 200, y = 140", calls[0])

            # Without snap history on a floating workspace, restore must not toggle off floating
            calls.clear()
            with patch.object(eng, "_eval_lua", side_effect=lambda code: (calls.append(code) or True)):
                self.assertTrue(eng.snap("restore", no_hud=True))
            self.assertEqual(len(calls), 1)
            self.assertIn("and not in_float_ws", calls[0])

    def test_snap_cascade_arranges_active_workspace_and_records_undo(self):
        from engine.engine import OmniPalEngine, SNAP_FILE, SNAP_HISTORY_FILE

        eng = OmniPalEngine(PROJECT_ROOT)
        eng.floating_size = "golden"
        windows = [
            {
                "address": "0x1111",
                "class": "google-chrome",
                "workspace": {"id": 1},
                "at": [10, 44],
                "size": [945, 1026],
                "floating": True,
                "fullscreen": 0,
                "pinned": False,
                "mapped": True,
                "hidden": False,
            },
            {
                "address": "0x2222",
                "class": "antigravity-app",
                "workspace": {"id": 1},
                "at": [0, 34],
                "size": [1920, 1046],
                "floating": False,
                "fullscreen": 1,
                "pinned": False,
                "mapped": True,
                "hidden": False,
            },
            {
                "address": "0x3333",
                "class": "kitty",
                "workspace": {"id": 1},
                "at": [960, 40],
                "size": [950, 1030],
                "floating": False,
                "fullscreen": 0,
                "pinned": False,
                "mapped": True,
                "hidden": False,
            },
            {
                "address": "0x4444",
                "class": "mpv",
                "workspace": {"id": 1},
                "at": [0, 0],
                "size": [1920, 1080],
                "floating": False,
                "fullscreen": 2,
                "pinned": False,
                "mapped": True,
                "hidden": False,
            },
            {
                "address": "0x5555",
                "class": "foot",
                "workspace": {"id": 1},
                "at": [100, 100],
                "size": [600, 400],
                "floating": True,
                "fullscreen": 0,
                "pinned": True,
                "mapped": True,
                "hidden": False,
            },
            {
                "address": "0x6666",
                "class": "polkit-gnome-authentication-agent-1",
                "workspace": {"id": 1},
                "at": [500, 400],
                "size": [400, 200],
                "floating": True,
                "fullscreen": 0,
                "pinned": False,
                "mapped": True,
                "hidden": False,
            },
            {
                "address": "0x7777",
                "class": "omacalc",
                "workspace": {"id": 1},
                "at": [200, 200],
                "size": [360, 500],
                "floating": True,
                "fullscreen": 0,
                "pinned": False,
                "mapped": True,
                "hidden": False,
            },
            {
                "address": "0x8888",
                "class": "firefox",
                "workspace": {"id": 2},
                "at": [0, 34],
                "size": [1920, 1046],
                "floating": False,
                "fullscreen": 0,
                "pinned": False,
                "mapped": True,
                "hidden": False,
            },
        ]

        lua_calls = []
        with patch.object(eng, "get_active_workspace_info", return_value={"id": 1}), \
             patch.object(eng, "get_windows", return_value=windows), \
             patch.object(eng, "get_effective_window_mode", return_value="floating"), \
             patch.object(eng, "set_window_policy") as mock_policy, \
             patch.object(eng, "_eval_lua", side_effect=lambda code: (lua_calls.append(code) or True)):
            self.assertTrue(eng.snap("cascade", no_hud=True))

        mock_policy.assert_not_called()
        self.assertEqual(len(lua_calls), 1)
        lua = lua_calls[0]
        self.assertIn('hl.get_workspace_windows("1")', lua)
        self.assertIn("(step % 5) * 48 - 96", lua)
        self.assertIn("action = 'unset'", lua)
        self.assertIn("action = 'on'", lua)
        self.assertIn("alter_zorder({ mode = 'top'", lua)
        self.assertIn("if active_win then table.insert(ordered, active_win) end", lua)
        self.assertIn("debug.getregistry().omnipal_float_cascade = step", lua)

        hist = json.loads(SNAP_HISTORY_FILE.read_text(encoding="utf-8"))
        self.assertEqual(set(hist.keys()), {"0x1111", "0x2222", "0x3333"})
        self.assertEqual(hist["0x2222"][-1]["fullscreen"], 1)
        self.assertFalse(hist["0x3333"][-1]["floating"])

        snap_payload = json.loads(SNAP_FILE.read_text(encoding="utf-8"))
        self.assertEqual(snap_payload["zone"], "cascade")
        self.assertEqual(snap_payload["workspace"], 1)
        self.assertEqual(snap_payload["count"], 3)

        # Undo must cleanly restore a cascaded window to its pre-cascade state
        undo_calls = []
        with patch.object(eng, "get_active_window", return_value=windows[2]), \
             patch.object(eng, "_eval_lua", side_effect=lambda code: (undo_calls.append(code) or True)):
            self.assertTrue(eng.snap("undo", target_address="0x3333", no_hud=True))
        self.assertEqual(len(undo_calls), 1)
        self.assertIn("if w.floating then hl.dispatch(hl.dsp.window.float({ action = 'toggle' })) end", undo_calls[0])

    def test_snap_cascade_switches_policy_to_floating_and_handles_failures(self):
        from engine.engine import OmniPalEngine, SNAP_HISTORY_FILE

        eng = OmniPalEngine(PROJECT_ROOT)
        win = {
            "address": "0x9999",
            "class": "kitty",
            "workspace": {"id": 1},
            "at": [0, 34],
            "size": [960, 1046],
            "floating": False,
            "fullscreen": 0,
            "pinned": False,
            "mapped": True,
            "hidden": False,
        }

        with patch.object(eng, "get_active_workspace_info", return_value={"id": 1}), \
             patch.object(eng, "get_windows", return_value=[win]), \
             patch.object(eng, "get_effective_window_mode", return_value="tiled"), \
             patch.object(eng, "set_window_policy", return_value=True) as mock_policy, \
             patch.object(eng, "_eval_lua", return_value=True):
            self.assertTrue(eng.snap("cascade", no_hud=True))
        mock_policy.assert_called_once_with("floating", source="snap:cascade")

        # Policy switch failure aborts without touching snap history
        SNAP_HISTORY_FILE.unlink(missing_ok=True)
        with patch.object(eng, "get_active_workspace_info", return_value={"id": 1}), \
             patch.object(eng, "get_windows", return_value=[win]), \
             patch.object(eng, "get_effective_window_mode", return_value="tiled"), \
             patch.object(eng, "set_window_policy", return_value=False), \
             patch.object(eng, "_eval_lua") as mock_eval:
            self.assertFalse(eng.snap("cascade", no_hud=True))
        mock_eval.assert_not_called()
        self.assertFalse(SNAP_HISTORY_FILE.exists())

        # Lua failure aborts without pushing snap history
        with patch.object(eng, "get_active_workspace_info", return_value={"id": 1}), \
             patch.object(eng, "get_windows", return_value=[win]), \
             patch.object(eng, "get_effective_window_mode", return_value="floating"), \
             patch.object(eng, "_eval_lua", return_value=False):
            self.assertFalse(eng.snap("cascade", no_hud=True))
        self.assertFalse(SNAP_HISTORY_FILE.exists())

        # Invalid or special workspace IDs fail cleanly
        with patch.object(eng, "get_active_workspace_info", return_value={}):
            self.assertFalse(eng.snap("cascade", no_hud=True))
        with patch.object(eng, "get_active_workspace_info", return_value={"id": -1}):
            self.assertFalse(eng.snap("cascade", no_hud=True))

    def test_snap_feedback_qml_wires_cascade_button_left_of_undo(self):
        qml = (PROJECT_ROOT / "plugins" / "omni.snap-feedback" / "SnapFeedback.qml").read_text(encoding="utf-8")
        self.assertLess(qml.index("id: cascadeBtn"), qml.index("id: undoBtn"))
        self.assertIn('"snap", "cascade", "--no-hud"', qml)
        self.assertIn("Qt.Key_C", qml)
        self.assertIn("textFormat: Text.PlainText", qml)
        i18n = (PROJECT_ROOT / "plugins" / "shared" / "I18n.js").read_text(encoding="utf-8")
        self.assertIn('"梯田": "Cascade"', i18n)

    def test_snap_zone_in_floating_mode_compacts_remaining_cascade(self):
        from engine.engine import OmniPalEngine

        eng = OmniPalEngine(PROJECT_ROOT)
        eng.floating_size = "golden"
        active_win = {
            "address": "0x55ca0209c330",
            "at": [489, 239],
            "size": [1582, 989],
            "floating": True,
            "fullscreen": 0,
        }

        lua_calls = []
        with patch.object(eng, "get_active_window", return_value=active_win), \
             patch.object(eng, "get_effective_window_mode", return_value="floating"), \
             patch.object(eng, "_eval_lua", side_effect=lambda code: (lua_calls.append(code) or True)):
            self.assertTrue(eng.snap("two-thirds-left", no_hud=True))

        self.assertEqual(len(lua_calls), 2)
        compact_lua = lua_calls[1]
        self.assertIn('"0x55ca0209c330"', compact_lua)
        self.assertIn("(k % 5) * 48 - 96", compact_lua)
        self.assertIn("w = 0.618, h = 0.7", compact_lua)
        self.assertIn("hl.dsp.window.move({ x = mx, y = my, relative = true", compact_lua)
        self.assertIn("debug.getregistry().omnipal_float_cascade", compact_lua)
        self.assertNotIn("hl.dsp.window.center", compact_lua)
        self.assertNotIn("hl.dsp.focus", compact_lua)

        # In tiled mode, snapping must not emit cascade compaction
        tiled_calls = []
        with patch.object(eng, "get_active_window", return_value=active_win), \
             patch.object(eng, "get_effective_window_mode", return_value="tiled"), \
             patch.object(eng, "_eval_lua", side_effect=lambda code: (tiled_calls.append(code) or True)):
            self.assertTrue(eng.snap("left", no_hud=True))
        self.assertEqual(len(tiled_calls), 1)

        # If snap itself fails, compaction must not run
        with patch.object(eng, "get_active_window", return_value=active_win), \
             patch.object(eng, "get_effective_window_mode", return_value="floating"), \
             patch.object(eng, "_compact_cascade_workspace") as mock_compact, \
             patch.object(eng, "_eval_lua", return_value=False):
            self.assertFalse(eng.snap("left", no_hud=True))
        mock_compact.assert_not_called()

        # If snap succeeds but compaction fails, snap still returns True
        with patch.object(eng, "get_active_window", return_value=active_win), \
             patch.object(eng, "get_effective_window_mode", return_value="floating"), \
             patch.object(eng, "_eval_lua", side_effect=[True, False]):
            self.assertTrue(eng.snap("left", no_hud=True))

    def test_compact_cascade_lua_closes_gap_in_runtime(self):
        lua_bin = shutil.which("luajit") or shutil.which("lua")
        if not lua_bin:
            self.skipTest("lua/luajit not installed")

        from engine.engine import OmniPalEngine

        eng = OmniPalEngine(PROJECT_ROOT)
        compact_lua = eng._build_compact_cascade_lua("golden", ws_id="1", exclude_addr="0x55ca0209c330")

        harness = (
            "local moves = {}\n"
            "local monitor = { id = 1, name = 'DP-1', x = 0, y = 0, width = 2560, height = 1440, scale = 1, transform = 0, reserved = { left = 0, top = 26, right = 0, bottom = 0 } }\n"
            "local windows = {\n"
            "  { address = '0x55ca0209c330', class = 'google-chrome', floating = true, fullscreen = 0, pinned = false, at = { x = 10, y = 36 }, size = { x = 1689, y = 1394 }, monitor = monitor },\n"
            "  { address = '0x55ca0213f4f0', class = 'command-code', floating = true, fullscreen = 0, pinned = false, at = { x = 393, y = 143 }, size = { x = 1582, y = 989 }, monitor = monitor },\n"
            "  { address = '0x55ca01e262a0', class = 'chatgpt', floating = true, fullscreen = 0, pinned = false, at = { x = 441, y = 191 }, size = { x = 1582, y = 989 }, monitor = monitor },\n"
            "  { address = '0x55ca020e4d00', class = 'antigravity-app', floating = true, fullscreen = 0, pinned = false, at = { x = 537, y = 287 }, size = { x = 1582, y = 989 }, monitor = monitor },\n"
            "  { address = '0x55ca027222a0', class = 'com.t3tools.T3Code', floating = true, fullscreen = 0, pinned = false, at = { x = 585, y = 335 }, size = { x = 1582, y = 989 }, monitor = monitor },\n"
            "  { address = '0x55ca99999999', class = 'foot', floating = true, fullscreen = 0, pinned = false, at = { x = 900, y = 600 }, size = { x = 1582, y = 989 }, monitor = monitor },\n"
            "}\n"
            "hl = {\n"
            "  get_workspace_windows = function(ws) return windows end,\n"
            "  get_active_monitor = function() return monitor end,\n"
            "  dsp = { window = { move = function(args) return { kind = 'move', args = args } end } },\n"
            "  dispatch = function(cmd) table.insert(moves, cmd) end,\n"
            "}\n"
            + compact_lua
            + "\n"
            "print('NEXT=' .. tostring(debug.getregistry().omnipal_float_cascade))\n"
            "for _, m in ipairs(moves) do\n"
            "  print(m.args.window .. ':' .. tostring(m.args.x) .. ',' .. tostring(m.args.y))\n"
            "end\n"
        )
        proc = subprocess.run([lua_bin, "-e", harness], capture_output=True, text=True, check=True)
        lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
        self.assertEqual(lines[0], "NEXT=4")
        self.assertEqual(
            lines[1:],
            [
                "address:0x55ca020e4d00:-48,-48",
                "address:0x55ca027222a0:-48,-48",
            ],
        )


if __name__ == "__main__":
    unittest.main()
