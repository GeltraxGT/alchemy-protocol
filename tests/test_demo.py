import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
HTML = (WEB / "index.html").read_text(encoding="utf-8") if (WEB / "index.html").exists() else ""
JS = (WEB / "alchemy.js").read_text(encoding="utf-8") if (WEB / "alchemy.js").exists() else ""
ROOT_INDEX = (ROOT / "index.html").read_text(encoding="utf-8")


class DemoFilesTest(unittest.TestCase):
    def test_demo_files_exist(self):
        self.assertTrue((WEB / "index.html").exists())
        self.assertTrue((WEB / "alchemy.js").exists())

    def test_root_index_redirects_to_web(self):
        self.assertIn("web/", ROOT_INDEX)
        self.assertRegex(ROOT_INDEX, r'http-equiv="refresh"|location\.replace')


class DemoContentTest(unittest.TestCase):
    def test_all_five_stage_vessels_in_order(self):
        stages = ["calcination", "dissolution", "separation",
                  "distillation", "coagulation"]
        positions = [HTML.lower().index(s) for s in stages]
        self.assertEqual(positions, sorted(positions))
        for stage in stages:
            self.assertIn(stage, JS.lower())

    def test_controls_present(self):
        self.assertRegex(HTML, r'<input[^>]+type="range"[^>]+id="dirt"')
        self.assertRegex(HTML, r'<input[^>]+type="checkbox"[^>]+id="catalyst"')
        self.assertIn('id="run"', HTML)
        self.assertIn('id="reset"', HTML)

    def test_labelled_in_browser_simulation(self):
        self.assertIn("in-browser simulation", HTML.lower())

    def test_loading_state_present(self):
        self.assertIn('id="loading"', HTML)
        self.assertIn("aria-busy", HTML)

    def test_failed_transmutations_shown(self):
        self.assertIn("slag", HTML.lower())
        self.assertIn("failed transmutations", HTML.lower())
        self.assertIn("failedAt", JS)

    def test_counters_in_words(self):
        for element_id in ("purity-words", "cost-words"):
            self.assertIn(f'id="{element_id}"', HTML)
        self.assertIn("numberInWords", JS)
        self.assertIn("percentInWords", JS)

    def test_keyboard_and_reduced_motion(self):
        self.assertIn("prefers-reduced-motion", HTML)
        self.assertIn("prefers-reduced-motion", JS)
        self.assertIn("keydown", JS)
        self.assertIn(":focus-visible", HTML)

    def test_zero_external_resources(self):
        for source, name in ((HTML, "index.html"), (JS, "alchemy.js"),
                             (ROOT_INDEX, "root index.html")):
            self.assertNotRegex(source, r"https?://", name)
            self.assertNotRegex(source, r'(?:src|href)\s*=\s*["\']//', name)
        # The only script the demo loads is its own.
        self.assertEqual(re.findall(r'<script[^>]+src="([^"]+)"', HTML),
                         ["alchemy.js"])
        for href in re.findall(r'<link[^>]+href="([^"]+)"', HTML):
            self.assertTrue(href.startswith("data:"), href)
        self.assertNotIn("@import", HTML)

    def test_simulation_is_seeded_and_deterministic(self):
        self.assertIn("BASE_SEED", JS)
        self.assertNotIn("Math.random()", JS.replace(
            "Math.random().toString(36)", ""))  # clip ids only, never the sim


if __name__ == "__main__":
    unittest.main()
