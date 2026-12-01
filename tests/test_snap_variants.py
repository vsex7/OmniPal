import copy
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class TestSnapSpatialHitZones(unittest.TestCase):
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

    def tearDown(self):
        for k, prev in self._orig_env.items():
            if prev is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = prev
        self._tmp.cleanup()

    def test_schema_contains_five_sixths_zones_and_spatial_slots(self):
        schema_path = PROJECT_ROOT / "schema" / "snap_layouts.json"
        data = json.loads(schema_path.read_text(encoding="utf-8"))
        zones = data["zones"]
        for zid, expected in (
            ("five-sixths-left", (0.0, 0.833)),
            ("left-83", (0.0, 0.833)),
            ("one-sixth-right", (0.833, 0.167)),
            ("right-17", (0.833, 0.167)),
            ("five-sixths-right", (0.167, 0.833)),
            ("right-83", (0.167, 0.833)),
            ("one-sixth-left", (0.0, 0.167)),
            ("left-17", (0.0, 0.167)),
        ):
            self.assertIn(zid, zones)
            self.assertAlmostEqual(zones[zid]["xr"], expected[0], places=3)
            self.assertAlmostEqual(zones[zid]["wr"], expected[1], places=3)

        templates = data["templates"]
        self.assertEqual(len(templates), 6)

        tpl2 = next(t for t in templates if t["id"] == 2)
        self.assertEqual([s["id"] for s in tpl2["slots"]], ["two-thirds-left", "five-sixths-left", "one-sixth-right"])
        self.assertEqual(tpl2["slots"][1]["hit"], {"xr": 0.667, "yr": 0.0, "wr": 0.166, "hr": 1.0})
        self.assertEqual(tpl2["slots"][0]["companions"], ["one-third-right"])
        self.assertEqual(tpl2["slots"][1]["companions"], ["one-sixth-right"])
        self.assertEqual(tpl2["slots"][2]["companions"], ["five-sixths-left"])

        tpl3 = next(t for t in templates if t["id"] == 3)
        self.assertEqual([s["id"] for s in tpl3["slots"]], ["one-sixth-left", "five-sixths-right", "two-thirds-right"])
        self.assertEqual(tpl3["slots"][1]["hit"], {"xr": 0.167, "yr": 0.0, "wr": 0.166, "hr": 1.0})
        self.assertEqual(tpl3["slots"][0]["companions"], ["five-sixths-right"])
        self.assertEqual(tpl3["slots"][1]["companions"], ["one-sixth-left"])
        self.assertEqual(tpl3["slots"][2]["companions"], ["one-third-left"])

    def test_validate_snap_layouts_hit_and_companions(self):
        from engine.omnipal.profiles import validate_snap_layouts

        self.assertTrue(validate_snap_layouts(PROJECT_ROOT))

        base_schema = json.loads((PROJECT_ROOT / "schema" / "snap_layouts.json").read_text(encoding="utf-8"))

        # 1. Invalid hit rect must fail
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "schema").mkdir()
            bad = copy.deepcopy(base_schema)
            bad["templates"][1]["slots"][1]["hit"]["wr"] = 0.9
            (root / "schema" / "snap_layouts.json").write_text(json.dumps(bad), encoding="utf-8")
            self.assertFalse(validate_snap_layouts(root))

        # 2. Unknown companion zone id must fail
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "schema").mkdir()
            bad = copy.deepcopy(base_schema)
            bad["templates"][1]["slots"][1]["companions"] = ["missing-companion"]
            (root / "schema" / "snap_layouts.json").write_text(json.dumps(bad), encoding="utf-8")
            self.assertFalse(validate_snap_layouts(root))

    def test_engine_snap_five_sixths_and_one_sixth_lua(self):
        from engine.engine import OmniPalEngine

        eng = OmniPalEngine(PROJECT_ROOT)
        calls = []
        orig_eval = eng._eval_lua
        try:
            eng._eval_lua = lambda code: (calls.append(code) or True)
            self.assertTrue(eng.snap("five-sixths-left", no_hud=True))
            self.assertTrue(eng.snap("one-sixth-right", no_hud=True))
            self.assertTrue(eng.snap("five-sixths-right", no_hud=True))
            self.assertTrue(eng.snap("one-sixth-left", no_hud=True))
        finally:
            eng._eval_lua = orig_eval

        self.assertEqual(len(calls), 4)
        self.assertIn("rw * 0.833", calls[0])
        self.assertIn("rw * 0.0", calls[0])
        self.assertIn("rw * 0.167", calls[1])
        self.assertIn("rw * 0.833", calls[1])
        self.assertIn("rw * 0.833", calls[2])
        self.assertIn("rw * 0.167", calls[2])
        self.assertIn("rw * 0.167", calls[3])
        self.assertIn("rw * 0.0", calls[3])
        for lua in calls:
            self.assertIn("w.monitor and w.monitor.width", lua)
            self.assertIn("m.width / scale", lua)
            self.assertIn("(m.transform or 0) % 2", lua)
            self.assertIn("plugin.hyprbars.bar_height", lua)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_model_js_spatial_helpers_and_calculate_box(self):
        schema_json = (PROJECT_ROOT / "schema" / "snap_layouts.json").read_text(encoding="utf-8")
        model_js = (PROJECT_ROOT / "plugins" / "omni.snap-feedback" / "Model.js").read_text(encoding="utf-8")
        model_js = model_js.replace(".pragma library", "")
        script = model_js + f"""
loadSchemaJson({json.dumps(schema_json)});
var tpl2 = TEMPLATES[1];
var tpl3 = TEMPLATES[2];
var hit2 = hitRect(tpl2.slots[1]);
var hit3 = hitRect(tpl3.slots[1]);
var hit0 = hitRect(tpl2.slots[0]);
var comp23 = companionZones(TEMPLATES, "two-thirds-left", -1).map(function(c) {{ return c.id; }});
var comp25 = companionZones(TEMPLATES, "five-sixths-left", -1).map(function(c) {{ return c.id; }});
var comp05 = companionZones(TEMPLATES, "one-sixth-right", -1).map(function(c) {{ return c.id; }});
var compMir25 = companionZones(TEMPLATES, "five-sixths-right", 2).map(function(c) {{ return c.id; }});
var compGrid = companionZones(TEMPLATES, "third-left", -1).map(function(c) {{ return c.id; }});
var boxLeft = calculateBox("five-sixths-left", 1920, 1080, 10, {{ top: 34, bottom: 0, left: 0, right: 0 }}, "zh");
var boxRight = calculateBox("one-sixth-right", 1920, 1080, 10, {{ top: 34, bottom: 0, left: 0, right: 0 }}, "zh");
console.log(JSON.stringify({{
  hit2: hit2,
  hit3: hit3,
  hit0wr: hit0.wr,
  comp23: comp23,
  comp25: comp25,
  comp05: comp05,
  compMir25: compMir25,
  compGrid: compGrid,
  boxLeftUnknown: boxLeft.unknown,
  boxRightUnknown: boxRight.unknown,
  boxLeftW: boxLeft.width,
  boxRightW: boxRight.width
}}));
"""
        res = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        out = json.loads(res.stdout)
        self.assertEqual(out["hit2"], {"xr": 0.667, "yr": 0.0, "wr": 0.166, "hr": 1.0})
        self.assertEqual(out["hit3"], {"xr": 0.167, "yr": 0.0, "wr": 0.166, "hr": 1.0})
        self.assertAlmostEqual(out["hit0wr"], 0.667, places=3)
        self.assertEqual(out["comp23"], ["one-third-right"])
        self.assertEqual(out["comp25"], ["one-sixth-right"])
        self.assertEqual(out["comp05"], ["five-sixths-left"])
        self.assertEqual(out["compMir25"], ["one-sixth-left"])
        self.assertEqual(out["compGrid"], ["third-center", "third-right"])
        self.assertFalse(out["boxLeftUnknown"])
        self.assertFalse(out["boxRightUnknown"])
        self.assertGreater(out["boxLeftW"], out["boxRightW"] * 4)


if __name__ == "__main__":
    unittest.main()
