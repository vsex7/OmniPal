import pathlib, re, unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLUGINS = ROOT / "plugins"
HEX = re.compile(r"#[0-9a-fA-F]{3,8}\b")
RAW_RGBA = re.compile(r"Qt\.rgba\(\s*[\d.]")


class DesignTokenTests(unittest.TestCase):
    def qml_files(self):
        return sorted(PLUGINS.rglob("*.qml"))

    def test_no_hardcoded_hex_colors_in_qml(self):
        hits = []
        for f in self.qml_files():
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if HEX.search(line):
                    hits.append(f"{f.relative_to(ROOT)}:{n}: {line.strip()}")
        self.assertEqual(hits, [], "hardcoded hex colours in QML:\n" + "\n".join(hits))

    def test_no_literal_rgba_in_qml(self):
        hits = [f"{f.relative_to(ROOT)}:{n}" for f in self.qml_files()
                for n, l in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if RAW_RGBA.search(l)]
        self.assertEqual(hits, [])

    def test_no_qt_darker_or_lighter_in_qml(self):
        rx = re.compile(r"\bQt\.(darker|lighter)\(")
        hits = [f"{f.relative_to(ROOT)}:{n}: {l.strip()}" for f in self.qml_files()
                for n, l in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
                if not l.lstrip().startswith("//") and rx.search(l)]
        self.assertEqual(hits, [], "Qt.darker/Qt.lighter breaks light themes:\n" + "\n".join(hits))

    def test_cheatsheet_preserves_menu_background_alpha(self):
        src = (PLUGINS / "omni.cheat-sheet" / "CheatSheet.qml").read_text(encoding="utf-8")
        self.assertIn("property color background: Commons.Color.menu.background", src)
        self.assertNotIn("Qt.rgba(_menuBg", src)

    def test_no_literal_monospace_font(self):
        hits = [f"{f.relative_to(ROOT)}:{n}" for f in self.qml_files()
                for n, l in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if '"monospace"' in l]
        self.assertEqual(hits, [])

    def test_root_plugins_follow_omarchy_theme(self):
        for f in PLUGINS.glob("omni.*/*.qml"):
            s = f.read_text(encoding="utf-8")
            if "  id: root\n" in s:
                # Native Omarchy chrome: Commons singletons + qs.Ui kit; Tokens.js
                # is only the colors.toml palette fallback.
                self.assertIn("import qs.Commons", s, f.name)
                self.assertIn("import qs.Ui", s, f.name)
                self.assertNotIn('import "Tokens.js"', s, f.name)
                self.assertNotIn("Tokens.build(", s, f.name)
                self.assertRegex(s, r"\b(BorderSurface|Button|OverlayWindow|Panel)\s*\{", f.name)

    def test_shared_theme_is_native(self):
        for f in [PLUGINS / "shared" / "OmniTheme.qml", *PLUGINS.glob("omni.*/OmniTheme.qml")]:
            s = f.read_text(encoding="utf-8")
            self.assertIn("import qs.Commons", s, f.name)
            self.assertIn("Commons.Color.menu", s, f.name)
            self.assertIn("Style.", s, f.name)

    def test_plugins_use_native_corner_radius_and_no_tokens_copy(self):
        self.assertFalse((PLUGINS / "shared" / "Tokens.js").exists())
        for p_dir in sorted(PLUGINS.glob("omni.*/")):
            self.assertFalse((p_dir / "Tokens.js").exists(), f"stale Tokens.js copy in {p_dir.name}")
        literal_radius = re.compile(r"\bradius:\s*\d+\b")
        hits = [
            f"{f.relative_to(ROOT)}:{n}: {l.strip()}"
            for f in self.qml_files()
            for n, l in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
            if not l.lstrip().startswith("//") and literal_radius.search(l)
        ]
        self.assertEqual(hits, [], "hardcoded numeric radius in QML:\n" + "\n".join(hits))


    # ---- designer gap list (native Omarchy look) --------------------------
    def ui_files(self):
        return [f for f in PLUGINS.glob("omni.*/*.qml") if f.name != "OmniTheme.qml"]

    def _hits(self, pattern):
        rx = re.compile(pattern)
        out = []
        for f in self.ui_files():
            for n, l in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if l.strip().startswith("//"):
                    continue
                if rx.search(l):
                    out.append(f"{f.relative_to(ROOT)}:{n}: {l.strip()}")
        return out

    def test_no_emoji_in_ui(self):
        # Monochrome Nerd Font glyphs only (Icons.js); emoji/pictographs are banned.
        self.assertEqual(self._hits(r"[\U0001F000-\U0001FAFF\u2600-\u27BF]"), [])

    def test_no_bold_caps_or_tracking(self):
        self.assertEqual(self._hits(r"font\.bold|font\.letterSpacing|font\.capitalization|Font\.Bold|Font\.DemiBold"), [])

    def test_no_hover_lift_animation(self):
        self.assertEqual(self._hits(r"Behavior on (scale|y)\b"), [])

    def test_no_custom_status_or_mode_colours(self):
        self.assertEqual(self._hits(r"modeColors|modeColor\(|currentColor|display\.color|theme\.(ok|warn|info|special|highlight)\b"), [])

    def test_icons_are_shared_nerd_glyphs(self):
        src = (PLUGINS / "shared" / "Icons.js").read_text(encoding="utf-8")
        glyphs = re.findall(r'^  \w+: "(.)",$', src, re.M)
        self.assertTrue(glyphs)
        for g in glyphs:
            cp = ord(g)
            self.assertTrue(0xE000 <= cp <= 0xF8FF or 0xF0000 <= cp <= 0xFFFFD, hex(cp))
        for d in PLUGINS.glob("omni.*/"):
            if (d / "Icons.js").exists():
                self.assertEqual((d / "Icons.js").read_text(encoding="utf-8"), src, d.name)


if __name__ == "__main__":
    unittest.main()
