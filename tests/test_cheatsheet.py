#!/usr/bin/env python3
"""Isolated tests for OmniPal cheatsheet bundle, cross-mode alignment, status, and CJK table layout."""

import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CLI_PATH = PROJECT_ROOT / "bin" / "omni-profile"
FAKEBIN_DIR = PROJECT_ROOT / "tests" / "fakebin"


def _load_cli_module():
    """Loads bin/omni-profile as a Python module without side effects."""
    loader = importlib.machinery.SourceFileLoader("omni_profile_cli_test", str(CLI_PATH))
    spec = importlib.util.spec_from_loader("omni_profile_cli_test", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _isolated_env(tmp_dir: Path, extra: dict = None) -> dict:
    """Builds a completely host-isolated environment dictionary for subprocess / engine tests."""
    cfg = tmp_dir / "config"
    run = tmp_dir / "runtime"
    state = tmp_dir / "state"
    for d in (cfg, run, state):
        d.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update({
        "HOME": str(tmp_dir),
        "XDG_CONFIG_HOME": str(cfg),
        "XDG_RUNTIME_DIR": str(run),
        "XDG_STATE_HOME": str(state),
        "OMNIPAL_CONFIG_DIR": str(cfg / "omnipal"),
        "OMNIPAL_RUN_DIR": str(run / "omnipal"),
        "OMNIPAL_USER_PROFILES_DIR": str(cfg / "omnipal" / "profiles"),
        "OMNIPAL_DRY_RUN": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PATH": f"{FAKEBIN_DIR}:{os.environ.get('PATH', '')}",
    })
    env.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
    if extra:
        env.update(extra)
    return env


def _make_engine(tmp_dir: Path, extra_env: dict = None):
    """Creates an OmniPalEngine lazily inside an isolated temp directory."""
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    env = _isolated_env(tmp_dir, extra_env)
    with mock.patch.dict(os.environ, env, clear=True):
        from engine.omnipal import paths as _paths
        from engine.omnipal.core import OmniPalEngine
        _paths._resolve_run_dir()
        return OmniPalEngine(PROJECT_ROOT)


def _run_cli(args, tmp_dir: Path, extra_env: dict = None):
    """Executes bin/omni-profile in an isolated subprocess."""
    env = _isolated_env(tmp_dir, extra_env)
    return subprocess.run(
        [sys.executable, str(CLI_PATH)] + list(args),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


class TestCheatsheetBundle(unittest.TestCase):
    """Single-invocation HUD JSON bundle contract and performance invariants."""

    def test_bundle_cli_json_schema_and_values(self):
        with tempfile.TemporaryDirectory(prefix="omnipal-cs-bundle-") as td:
            res = _run_cli(["cheatsheet", "--bundle", "--json"], Path(td))
            self.assertEqual(res.returncode, 0, res.stderr)
            bundle = json.loads(res.stdout)

            self.assertIsInstance(bundle, dict)
            for key in ("version", "status", "profiles", "modes", "platform", "doctor"):
                self.assertIn(key, bundle, f"missing top-level bundle key: {key}")
            self.assertIn(bundle["platform"].get("recommended_profile"), ("windows", "mac", "omarchy"))

            self.assertIsInstance(bundle["status"], dict)
            self.assertIn("mode", bundle["status"])
            self.assertIn("window_policy", bundle["status"])
            self.assertIn("effective_window_mode", bundle["status"])

            self.assertIsInstance(bundle["profiles"], list)
            profile_ids = {p["id"] for p in bundle["profiles"]}
            self.assertTrue({"windows", "mac", "omarchy"}.issubset(profile_ids))

            modes = bundle["modes"]
            self.assertEqual(list(modes.keys())[:3], ["windows", "mac", "omarchy"])
            for m in ("windows", "mac", "omarchy"):
                self.assertIsInstance(modes[m], list)
                self.assertGreater(len(modes[m]), 0, f"mode {m} rows must not be empty")
            mac_by_key = {row["key"]: row for row in modes["mac"]}
            self.assertIn("SUPER + L", mac_by_key)
            self.assertIn("浏览器", mac_by_key["SUPER + L"]["description"])
            self.assertIn("SUPER + bracketleft", mac_by_key)
            self.assertIn("SUPER + bracketright", mac_by_key)

            doctor = bundle["doctor"]
            self.assertIn("takeovers", doctor)
            self.assertIn("windows", doctor["takeovers"])
            self.assertIn("mac", doctor["takeovers"])
            self.assertNotIn("omarchy", doctor["takeovers"])
            for m in ("windows", "mac"):
                entry = doctor["takeovers"][m]
                self.assertEqual(entry["mode"], m)
                self.assertIn(entry["source"], ("live", "baseline", "none"))
                self.assertIsInstance(entry["takeovers"], list)
                self.assertEqual(entry["count"], len(entry["takeovers"]))

    def test_bundle_matches_individual_endpoints_and_queries_compositor_once(self):
        with tempfile.TemporaryDirectory(prefix="omnipal-cs-once-") as td:
            env = _isolated_env(Path(td))
            with mock.patch.dict(os.environ, env, clear=True):
                if str(PROJECT_ROOT) not in sys.path:
                    sys.path.insert(0, str(PROJECT_ROOT))
                from engine.omnipal import paths as _paths
                from engine.omnipal.core import OmniPalEngine
                from engine.omnipal.util import combo_signature
                _paths._resolve_run_dir()
                e = OmniPalEngine(PROJECT_ROOT)

                sig = combo_signature("SUPER + TAB")
                calls = []

                def fake_natives():
                    calls.append(1)
                    return {sig: [{"description": "Next workspace", "dispatcher": "__lua", "arg": "7"}]}

                e._own_filtered_natives = fake_natives
                e.baseline_bindings = {}
                e._load_baseline_cache = lambda: {}

                bundle = e.cheatsheet_bundle()
                self.assertEqual(len(calls), 1, "cheatsheet_bundle must query native binds only once")
                for m in ("windows", "mac", "omarchy"):
                    self.assertEqual(bundle["modes"][m], e.cheatsheet(m))
                self.assertEqual(bundle["status"]["mode"], e.get_state()["mode"])
                self.assertEqual(bundle["doctor"]["takeovers"]["windows"]["source"], "live")
                self.assertTrue(
                    any(t["combo"] == "SUPER + TAB" for t in bundle["doctor"]["takeovers"]["windows"]["takeovers"])
                )

    def test_bundle_rejects_unknown_positional_mode(self):
        with tempfile.TemporaryDirectory(prefix="omnipal-cs-bad-") as td:
            res = _run_cli(["cheatsheet", "nonexistent_xyz", "--bundle", "--json"], Path(td))
            self.assertEqual(res.returncode, 2)
            self.assertIn("nonexistent_xyz", res.stderr)


class TestReadOnlyGuarantee(unittest.TestCase):
    """Read-only CLI queries must never touch config/state files or run migrations."""

    def test_is_readonly_command_classification(self):
        cli = _load_cli_module()
        for ns in (
            argparse.Namespace(command="cheatsheet", bundle=True, json=True),
            argparse.Namespace(command="cheatsheet", bundle=True, json=False),
            argparse.Namespace(command="cheatsheet", mode="windows", json=True),
            argparse.Namespace(command="status", json=False),
            argparse.Namespace(command="status", json=True),
        ):
            self.assertTrue(cli._is_readonly_command(ns), f"expected read-only: {ns}")

    def test_bundle_and_status_do_not_write_host_config_or_migrate(self):
        with tempfile.TemporaryDirectory(prefix="omnipal-cs-ro-") as td:
            root = Path(td)
            cfg_dir = root / "config" / "omnipal"
            cfg_dir.mkdir(parents=True, exist_ok=True)
            # Seed a retired-mode persistence file to prove read-only commands skip migration
            persist_file = cfg_dir / "persistence.json"
            original_payload = json.dumps({"enabled": True, "profile": "kde"})
            persist_file.write_text(original_payload, encoding="utf-8")

            for argv in (
                ["cheatsheet", "--bundle", "--json"],
                ["cheatsheet", "--bundle"],
                ["cheatsheet", "omarchy", "--json"],
                ["status"],
                ["status", "--json"],
            ):
                res = _run_cli(argv, root)
                self.assertEqual(res.returncode, 0, f"{argv} failed: {res.stderr}")

            self.assertEqual(persist_file.read_text(encoding="utf-8"), original_payload)
            self.assertFalse((root / ".config" / "hypr").exists())
            self.assertFalse((root / "config" / "hypr").exists())
            self.assertFalse((root / "config" / "omarchy").exists())
            self.assertEqual(list((root / "state").iterdir()), [])
            self.assertEqual(sorted(p.name for p in cfg_dir.iterdir()), ["persistence.json"])


class TestCrossModeAlignment(unittest.TestCase):
    """Cross-mode action alignment across windows, mac, and omarchy from SSOT."""

    def test_omarchy_core_bindings_match_ssot_and_have_no_duplicates_or_fixed_collisions(self):
        actions = {
            a["id"]: a
            for a in json.loads((PROJECT_ROOT / "schema" / "actions.json").read_text(encoding="utf-8"))["actions"]
        }
        fixed = json.loads((PROJECT_ROOT / "schema" / "fixed_bindings.json").read_text(encoding="utf-8"))["bindings"]

        with tempfile.TemporaryDirectory(prefix="omnipal-cs-ssot-") as td:
            env = _isolated_env(Path(td))
            with mock.patch.dict(os.environ, env, clear=True):
                if str(PROJECT_ROOT) not in sys.path:
                    sys.path.insert(0, str(PROJECT_ROOT))
                from engine.omnipal import paths as _paths
                from engine.omnipal.core import OmniPalEngine
                from engine.omnipal.profiles import combo_key
                _paths._resolve_run_dir()
                e = OmniPalEngine(PROJECT_ROOT)

                fixed_cks = {combo_key(b.get("mod", ""), b["key"]) for b in fixed}
                core = e.omarchy_core_bindings()
                seen_cks = set()
                for entry in core:
                    aid = entry["action"]
                    self.assertIn(aid, actions, f"omarchy_core_bindings action '{aid}' missing from schema/actions.json")
                    self.assertEqual(entry["name"], actions[aid]["name"])
                    ck = combo_key(entry.get("mod", ""), entry.get("key", ""))
                    self.assertNotIn(ck, seen_cks, f"duplicate combo in omarchy_core_bindings: {entry}")
                    self.assertNotIn(ck, fixed_cks, f"omarchy_core_bindings collides with fixed binding: {entry}")
                    seen_cks.add(ck)

    def test_shared_actions_align_across_windows_mac_and_omarchy(self):
        with tempfile.TemporaryDirectory(prefix="omnipal-cs-align-") as td:
            e = _make_engine(Path(td))
            win = {r["action"]: r for r in e.cheatsheet("windows") if r["action"] != "forward_shortcut"}
            mac = {r["action"]: r for r in e.cheatsheet("mac") if r["action"] != "forward_shortcut"}
            oma = {r["action"]: r for r in e.cheatsheet("omarchy") if r["action"] != "forward_shortcut"}

            # Expected Omarchy native bindings aligned to shared desktop actions
            self.assertEqual(oma["close_window"]["key"], "SUPER + W / SUPER + Q")
            self.assertEqual(oma["maximize_window"]["key"], "SUPER + F / SUPER + ALT + F")
            self.assertEqual(oma["file_manager"]["key"], "SUPER + SHIFT + F")
            self.assertEqual(oma["lock_screen"]["key"], "SUPER + CTRL + L")
            self.assertEqual(oma["clipboard_history"]["key"], "SUPER + CTRL + V")
            self.assertEqual(oma["emoji_picker"]["key"], "SUPER + CTRL + E")
            self.assertEqual(oma["workspace_next"]["key"], "SUPER + TAB")
            self.assertEqual(oma["workspace_prev"]["key"], "SUPER + SHIFT + TAB")
            self.assertEqual(oma["app_switch_next"]["key"], "ALT + TAB")
            self.assertEqual(oma["app_switch_prev"]["key"], "ALT + SHIFT + TAB")
            self.assertEqual(oma["screenshot_interactive"]["key"], "PRINT")
            self.assertEqual(oma["minimize_window"]["key"], "SUPER + M")
            self.assertEqual(oma["app_launcher"]["key"], "SUPER + SPACE")

            # Every overlapping action must carry identical name & category across modes
            shared_win_oma = set(win) & set(oma)
            self.assertGreaterEqual(len(shared_win_oma), 10)
            for aid in shared_win_oma:
                self.assertEqual(win[aid]["name"], oma[aid]["name"], f"name mismatch for {aid}")
                self.assertEqual(win[aid]["category"], oma[aid]["category"], f"category mismatch for {aid}")

            shared_mac_oma = set(mac) & set(oma)
            self.assertGreaterEqual(len(shared_mac_oma), 10)
            for aid in shared_mac_oma:
                self.assertEqual(mac[aid]["name"], oma[aid]["name"], f"name mismatch for {aid}")
                self.assertEqual(mac[aid]["category"], oma[aid]["category"], f"category mismatch for {aid}")

    def test_include_omarchy_appends_missing_natives_without_clobbering_profile_actions(self):
        with tempfile.TemporaryDirectory(prefix="omnipal-cs-with-") as td:
            e = _make_engine(Path(td))
            win_with = {r["action"]: r for r in e.cheatsheet("windows", include_omarchy=True)}
            # Windows-bound action keeps its own Windows shortcut rather than merging Omarchy native aliases
            self.assertEqual(win_with["close_window"]["key"], "ALT + F4")
            self.assertEqual(win_with["file_manager"]["key"], "SUPER + E")
            # Unbound Omarchy natives and superpowers are included
            self.assertIn("omarchy_quake", win_with)
            self.assertIn("omarchy_superwhisper", win_with)
            self.assertIn("lock_screen", win_with)
            self.assertIn("minimize_window", win_with)
            self.assertIn("app_switch_next", win_with)


class TestCjkTableAndStatusOutput(unittest.TestCase):
    """CJK East Asian width alignment in CLI cheatsheet and enriched status output."""

    def test_display_width_and_pad_display_helpers(self):
        cli = _load_cli_module()
        self.assertEqual(cli._display_width("ABC"), 3)
        self.assertEqual(cli._display_width("快捷键"), 6)
        self.assertEqual(cli._display_width("关闭标签页（发送 Ctrl+W）"), 25)
        # Combining acute accent has width 0
        self.assertEqual(cli._display_width("e\u0301"), 1)
        padded_cjk = cli._pad_display("快捷键", 12)
        padded_ascii = cli._pad_display("Keys", 12)
        self.assertEqual(cli._display_width(padded_cjk), 12)
        self.assertEqual(cli._display_width(padded_ascii), 12)

    def test_cmd_cheatsheet_cjk_columns_align_to_exact_display_column(self):
        cli = _load_cli_module()
        with tempfile.TemporaryDirectory(prefix="omnipal-cs-cjk-") as td:
            res = _run_cli(["cheatsheet", "mac"], Path(td))
            self.assertEqual(res.returncode, 0, res.stderr)
            lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
            # Line 0: title, Line 1: column header, Line 2: separator, Lines 3+: rows
            header = lines[1]
            self.assertIn("快捷键", header)
            self.assertIn("功能名称", header)
            self.assertIn("功能描述", header)

            col2_offset = cli._display_width(header[:header.index("功能名称")])
            col3_offset = cli._display_width(header[:header.index("功能描述")])

            # Verify every row with a known description starts its columns at exact visual offsets
            e = _make_engine(Path(td))
            mac_sheet = e.cheatsheet("mac")
            data_lines = lines[3:]
            self.assertEqual(len(data_lines), len(mac_sheet))
            for line, item in zip(data_lines, mac_sheet):
                name_pos = line.index(item["name"])
                self.assertEqual(
                    cli._display_width(line[:name_pos]),
                    col2_offset,
                    f"column 2 misaligned on row {item['name']!r}: {line!r}",
                )
                if item["description"]:
                    desc_pos = line.index(item["description"], name_pos + len(item["name"]))
                    self.assertEqual(
                        cli._display_width(line[:desc_pos]),
                        col3_offset,
                        f"column 3 misaligned on row {item['name']!r}: {line!r}",
                    )

    def test_cmd_cheatsheet_bundle_table_aligns_four_columns(self):
        cli = _load_cli_module()
        with tempfile.TemporaryDirectory(prefix="omnipal-cs-btbl-") as td:
            res = _run_cli(["cheatsheet", "--bundle"], Path(td))
            self.assertEqual(res.returncode, 0, res.stderr)
            lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
            header = lines[1]
            self.assertIn("功能名称", header)
            self.assertIn("Windows", header)
            self.assertIn("macOS", header)
            self.assertIn("Omarchy", header)
            win_col = cli._display_width(header[:header.index("Windows")])
            mac_col = cli._display_width(header[:header.index("macOS")])
            oma_col = cli._display_width(header[:header.index("Omarchy")])

            # Spot-check a row present in all three modes (e.g. task_view / maximize_window)
            max_line = next(ln for ln in lines[3:] if "最大化/全屏窗口" in ln)
            self.assertEqual(cli._display_width(max_line[:max_line.index("SUPER + UP")]), win_col)
            self.assertEqual(cli._display_width(max_line[:max_line.index("SUPER + CTRL + F")]), mac_col)
            self.assertEqual(cli._display_width(max_line[:max_line.index("SUPER + F / SUPER + ALT + F")]), oma_col)

    def test_cmd_status_enriched_and_skips_hyprctl_when_disconnected(self):
        cli = _load_cli_module()
        with tempfile.TemporaryDirectory(prefix="omnipal-cs-status-") as td:
            root = Path(td)
            e = _make_engine(root)
            # Configure floating mode + golden size + persisted titlebars without compositor
            e.window_policy = "floating"
            e.floating_size = "golden"
            e.get_state = lambda: {
                "version": "2.0.0",
                "mode": "mac",
                "name": "macOS",
                "active_bindings_count": 37,
                "status": "active",
                "window_policy": "floating",
                "floating_size": "golden",
                "effective_window_mode": "floating",
                "compositor_connected": False,
            }
            e.get_persistence_status = lambda: {
                "enabled": True,
                "profile": "mac",
                "window_policy": "floating",
                "titlebars": True,
                "path": str(root / "config" / "omnipal" / "persistence.json"),
            }
            tb_called = []
            e.get_titlebars_status = lambda: tb_called.append(1) or True

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cli.cmd_status(e, argparse.Namespace(json=False))
            out = buf.getvalue()

            self.assertEqual(tb_called, [], "must not call live get_titlebars_status when compositor disconnected")
            self.assertIn("浮动窗口比例: 边长黄金比", out)
            self.assertIn("窗口标题栏: 开启（持久化配置）", out)
            self.assertIn("配置持久化: 已启用（macOS）", out)

            # Verify --json output remains exact state dict without extra non-state keys
            jbuf = io.StringIO()
            with contextlib.redirect_stdout(jbuf):
                cli.cmd_status(e, argparse.Namespace(json=True))
            parsed = json.loads(jbuf.getvalue())
            self.assertEqual(parsed, e.get_state())


if __name__ == "__main__":
    unittest.main()
