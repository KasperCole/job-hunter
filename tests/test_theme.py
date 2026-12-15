"""Dark mode: colours follow the computer by default, and a remembered Light/Dark choice overrides them."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobhunter import web  # noqa: E402


class ThemeTests(unittest.TestCase):
    def test_both_ways_of_turning_dark_on(self):
        css = web.CSS
        self.assertIn("@media (prefers-color-scheme:dark){:root:not([data-theme=light]){", css)
        self.assertIn(":root[data-theme=dark]{", css)
        self.assertIn("color-scheme:dark", css)
        self.assertIn(":root[data-theme=dark] #tourhole{", css)

    def test_every_colour_name_has_a_dark_value(self):
        names = lambda s: {kv.split(":")[0] for kv in s.split(";") if kv.startswith("--")}
        self.assertEqual(names(web.LIGHT), names(web.DARK))

    def test_menu_and_saved_choice_on_every_page(self):
        page = web.shell("Job Hunter", "<p>hi</p>", search=False)
        head = page.split("</head>")[0]
        self.assertIn("localStorage.getItem(K)", head)  # applied before the page is drawn
        self.assertIn("jh-thememenu", page)
        for name in ("Dark", "Light", "Auto"):
            self.assertIn(f"<b>{name}</b>", page)
        self.assertNotIn('id="jh-theme"', page)  # the old label + separate select is gone

    def test_help_and_tips_at_right_end_of_top_menu(self):
        page = web.shell("Job Hunter", "<p>hi</p>")
        nav = page.split("<nav", 1)[1].split("</nav>", 1)[0]
        self.assertIn('class="tipsbar"', nav)
        self.assertLess(nav.index("My profile"), nav.index('class="tipsbar"'))
        bar = nav.split('class="tipsbar"', 1)[1]
        self.assertLess(bar.index("<summary>Help</summary>"), bar.index("Show tips"))


if __name__ == "__main__":
    unittest.main()
