#!/usr/bin/env python3
"""Regressions from the bug hunt: corrupt state files and CLI error paths must not traceback."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from engine import onboarding  # noqa: E402

CLI = PROJECT_ROOT / "bin" / "omni-profile"
PROFILES = [{"id": "windows", "name": "Windows", "description": ""}]


class CorruptStateTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.cfg = self.root / "omnipal"
        self.cfg.mkdir()
        self.menu = self.root / "omarchy-menu.jsonc"

    def tearDown(self):
        self.td.cleanup()

    def test_onboarding_status_ignores_non_object_flag(self):
        (self.cfg / onboarding.ONBOARDING_FILE).write_text("[1]\n")
        st = onboarding.onboarding_status(self.cfg)
        self.assertTrue(st["shown"])

    def test_onboarding_reset_missing_is_false(self):
        self.assertFalse(onboarding.onboarding_reset(self.cfg))
        onboarding.onboarding_claim(self.cfg)
        self.assertTrue(onboarding.onboarding_reset(self.cfg))

    def test_menu_install_uninstall_with_non_object_state(self):
        for bad in ("[1]", '"x"', "{bad"):
            self.menu.unlink(missing_ok=True)
            (self.cfg / onboarding.MENU_STATE_FILE).write_text(bad)
            r = onboarding.menu_install(PROFILES, "/x/omni-profile", path=self.menu, config_dir=self.cfg)
            self.assertTrue(r["created_file"])
            (self.cfg / onboarding.MENU_STATE_FILE).write_text(bad)
            r = onboarding.menu_uninstall(path=self.menu, config_dir=self.cfg)
            self.assertTrue(r["removed_block"])


class CliErrorPathTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        t = Path(self.td.name)
        (t / "run").mkdir()
        self.env = dict(os.environ, HOME=str(t), XDG_CONFIG_HOME=str(t / "cfg"), XDG_RUNTIME_DIR=str(t / "run"),
                        OMNIPAL_CONFIG_DIR=str(t / "cfg" / "omnipal"), OMNIPAL_RUN_DIR=str(t / "run" / "omnipal"),
                        OMNIPAL_USER_PROFILES_DIR=str(t / "up"), OMNIPAL_DRY_RUN="1",
                        PATH=f"{PROJECT_ROOT / 'tests' / 'fakebin'}:{os.environ.get('PATH', '')}")

    def tearDown(self):
        self.td.cleanup()

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(CLI), *args], env=self.env, capture_output=True,
                              text=True, timeout=30, stdin=subprocess.DEVNULL)

    def test_export_to_unwritable_path_is_clean_error(self):
        for args in (["export", "windows", "-o", "/nonexistent-dir/x.json"],
                     ["rules", "export", "-o", "/nonexistent-dir/x.json"]):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 1, args)
            self.assertNotIn("Traceback", r.stderr, args)

    def test_window_policy_parent_json_flag_survives_set(self):
        for args in (["window-policy", "--json", "set", "tiled"], ["window-policy", "set", "tiled", "--json"]):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)["window_policy"], "tiled", args)


class TestUnfloatKeepsOwnSizeApps(unittest.TestCase):
    """v1.9.0 delegates workspace floating/scrolling/tiled to Omarchy o.workspace_mode."""

    def test_own_size_apps_and_workspace_mode_delegation(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            (t / "run").mkdir()
            sock = t / "run" / "fake.sock2"
            sock.touch()
            env_patch = {
                "HOME": str(t),
                "XDG_CONFIG_HOME": str(t / "cfg"),
                "XDG_RUNTIME_DIR": str(t / "run"),
                "XDG_STATE_HOME": str(t / "state"),
                "OMNIPAL_CONFIG_DIR": str(t / "cfg" / "omnipal"),
                "OMNIPAL_RUN_DIR": str(t / "run" / "omnipal"),
                "OMNIPAL_DRY_RUN": "1",
            }
            with mock.patch.dict(os.environ, env_patch):
                from engine.omnipal import core as _core, paths as _paths
                from engine.engine import OmniPalEngine
                _paths._resolve_run_dir()
                for app in ("scrcpy", "monologue", "omacut", "signed", "disktree"):
                    self.assertTrue(OmniPalEngine.keeps_own_size(app), app)
                self.assertFalse(hasattr(OmniPalEngine, "_float_existing_windows"))
                self.assertFalse(hasattr(OmniPalEngine, "_unfloat_existing_windows"))
                self.assertFalse(hasattr(OmniPalEngine, "_apply_golden_cascade_geometry"))

                e = OmniPalEngine(PROJECT_ROOT, user_profiles_dir=t / "up")
                evals = []
                e._eval_lua = lambda code: evals.append(code) or True
                e._eval_lua_strict = lambda code: evals.append(code) or True
                e.get_active_workspace_info = lambda: {"id": 1}
                e._current_workspace_layout = lambda ws_id: "dwindle"
                e._default_workspace_layout = lambda: "dwindle"
                with mock.patch.object(_core, "find_socket2_path", return_value=sock):
                    self.assertTrue(e.set_window_policy("floating", sync_persistence=False))
                    self.assertTrue(any('o.workspace_mode({ workspace = "1", mode = "floating" })' in c for c in evals))
                    self.assertFalse((_paths.RUN_DIR / "floated_by_omnipal.json").exists())
                    self.assertEqual(e._saved_workspace_layouts, {"1": "dwindle"})
                    evals.clear()
                    self.assertTrue(e.set_window_policy("tiled", sync_persistence=False))
                    self.assertTrue(any('o.workspace_mode({ workspace = "1", mode = "dwindle" })' in c for c in evals))
                    self.assertEqual(e._saved_workspace_layouts, {})


if __name__ == "__main__":
    unittest.main()
