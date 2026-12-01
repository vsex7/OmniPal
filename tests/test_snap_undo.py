import json
import os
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


if __name__ == "__main__":
    unittest.main()
