"""Offline tests for Pre-fill choosing your default browser and opening a resizable window."""
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobhunter import prefill  # noqa: E402


class FakeType:
    def __init__(self, fail):
        self.fail = fail

    def launch_persistent_context(self, profile, headless, no_viewport, **kw):
        assert no_viewport is True        # windows must resize like a normal browser
        name = kw.get("channel", "firefox" if "firefox" in profile else None)
        if name in self.fail:
            raise RuntimeError(f"{name} failed")
        return name


class DefaultBrowserTest(unittest.TestCase):
    def test_names(self):
        self.assertEqual(prefill._browser_name("FirefoxURL-308046B0AF4A39CB"), "firefox")
        self.assertEqual(prefill._browser_name("ChromeHTML"), "chrome")
        self.assertEqual(prefill._browser_name("MSEdgeHTM"), "msedge")
        self.assertEqual(prefill._browser_name("com.google.chrome"), "chrome")
        self.assertEqual(prefill._browser_name("firefox.desktop"), "firefox")
        self.assertEqual(prefill._browser_name("BraveHTML"), "")

    def run_with(self, pick, fail=()):
        old = prefill.default_browser
        prefill.default_browser = lambda: pick
        try:
            pw = types.SimpleNamespace(firefox=FakeType(set(fail)), chromium=FakeType(set(fail)))
            return prefill.launch_browser(pw)
        finally:
            prefill.default_browser = old

    def test_follows_default(self):
        self.assertEqual(self.run_with("firefox"), "firefox")
        self.assertEqual(self.run_with("chrome"), "chrome")
        self.assertEqual(self.run_with("msedge"), "msedge")
        self.assertEqual(self.run_with(""), "firefox")

    def test_falls_back(self):
        self.assertEqual(self.run_with("firefox", {"firefox"}), "chrome")
        self.assertEqual(self.run_with("chrome", {"chrome", "msedge", None}), "firefox")


if __name__ == "__main__":
    unittest.main()
