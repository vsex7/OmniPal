import os
import subprocess
import unittest
from unittest.mock import call, patch

from engine.omnipal.dock import dock_visibility


class TestDockCompatibility(unittest.TestCase):
    @patch.dict(os.environ, {"OMNIPAL_DRY_RUN": "0"})
    @patch("engine.omnipal.dock.subprocess.run")
    def test_visibility_toggle_uses_native_46_states(self, run):
        for initial, target in (
            ("always", "hidden"), ("first-app", "hidden"), ("hidden", "first-app")
        ):
            with self.subTest(initial=initial):
                run.reset_mock()
                run.side_effect = [
                    subprocess.CompletedProcess([], 0, initial + "\n", ""),
                    subprocess.CompletedProcess([], 0, "", ""),
                ]
                self.assertEqual(dock_visibility(toggle=True), target)
                self.assertEqual(run.call_args_list, [
                    call(["omarchy-dock", "visibility"], capture_output=True, text=True, timeout=3),
                    call(["omarchy-dock", "visibility", target], capture_output=True, text=True, timeout=3),
                ])

    @patch.dict(os.environ, {"OMNIPAL_DRY_RUN": "0"})
    @patch("engine.omnipal.dock.subprocess.run")
    def test_legacy_toggle_falls_back_after_visibility_is_rejected(self, run):
        run.side_effect = [
            subprocess.CompletedProcess([], 1, "", "Unknown dock command"),
            subprocess.CompletedProcess([], 0, "on\n", ""),
            subprocess.CompletedProcess([], 0, "", ""),
        ]
        self.assertEqual(dock_visibility(toggle=True), "always")
        self.assertEqual([args.args[0][1:] for args in run.call_args_list], [
            ["visibility"], ["autohide"], ["autohide", "toggle"]
        ])

    @patch.dict(os.environ, {"OMNIPAL_DRY_RUN": "0"})
    @patch("engine.omnipal.dock.subprocess.run")
    def test_status_and_disabled_dock_do_not_write(self, run):
        for initial, toggle in (("always", False), ("off", True)):
            with self.subTest(initial=initial):
                run.reset_mock()
                run.return_value = subprocess.CompletedProcess([], 0, initial, "")
                self.assertEqual(dock_visibility(toggle=toggle), initial)
                run.assert_called_once_with(
                    ["omarchy-dock", "visibility"], capture_output=True, text=True, timeout=3
                )

    @patch.dict(os.environ, {"OMNIPAL_DRY_RUN": "1"})
    @patch("engine.omnipal.dock.subprocess.run")
    def test_dry_run_never_changes_dock(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "hidden", "")
        self.assertEqual(dock_visibility(toggle=True), "hidden")
        run.assert_called_once_with(
            ["omarchy-dock", "visibility"], capture_output=True, text=True, timeout=3
        )


if __name__ == "__main__":
    unittest.main()
