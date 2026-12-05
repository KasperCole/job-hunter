"""Offline tests for job types (full-time, part-time, contract) and the part-time hourly minimum."""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from jobhunter import config, jobtype, matching, sources  # noqa: E402


def job(title="IT Support Specialist", desc="", jt=None, salary=(None, None)):
    return sources.job("lever", title, title, "Acme", "Remote - US", "u", "u", desc, None, salary, "remote", jt)


class DetectTests(unittest.TestCase):
    def test_board_fields(self):
        for raw, want in (("Part Time", "part_time"), ("PartTime", "part_time"), ("P", "part_time"),
                          (["full-time"], "full_time"), ("Contractor", "contract"), ("Temporary", "contract"),
                          ("Regular", "full_time"), ("Internship", None), ("", None)):
            self.assertEqual(jobtype.normalize(raw), want, raw)
        self.assertEqual(jobtype.from_tags(["support", "part time"]), "part_time")

    def test_title_and_description(self):
        self.assertEqual(jobtype.detect(job("Help Desk Technician (Part-Time)")), "part_time")
        self.assertEqual(jobtype.detect(job("IT Support - Contract")), "contract")
        self.assertEqual(jobtype.detect(job(desc="This is a part-time role, 20 hours a week.")), "part_time")
        self.assertEqual(jobtype.detect(job()), "full_time")
        self.assertEqual(jobtype.detect(job("Tax Analyst, 1099 Reporting")), "full_time")
        self.assertEqual(jobtype.detect(job("IT Support (1099)")), "contract")
        self.assertEqual(jobtype.detect(job("IT Support (Part-Time)", jt="Full-time")), "full_time")   # board wins


class CurrencyTagTests(unittest.TestCase):
    def test_currency_in_title(self):
        from jobhunter import locations
        self.assertFalse(locations.remote_ok_for("Remote", "US", "Customer Success Manager - West (CAD)"))
        self.assertFalse(locations.remote_ok_for("Remote", "US", "Support Engineer [EUR]"))
        self.assertTrue(locations.remote_ok_for("Remote", "US", "Support Engineer (USD)"))
        self.assertTrue(locations.remote_ok_for("Remote", "CA", "Customer Success Manager - West (CAD)"))


class FilterTests(unittest.TestCase):
    def setUp(self):
        self.p = copy.deepcopy(config.DEFAULT_PROFILE)
        self.p["target_titles"] = ["IT Support Specialist"]
        self.p["search"]["workplace"] = ["remote"]
        self.p["search"]["min_salary"] = 62400            # $30 an hour full-time

    def score(self, j):
        return matching.score_job(j, self.p, "")

    def test_all_types_by_default(self):
        self.assertEqual(jobtype.chosen(self.p), {"full_time", "part_time", "contract"})
        self.assertEqual(jobtype.chosen({}), {"full_time", "part_time", "contract"})

    def test_unticked_types_are_hidden(self):
        self.p["job_types"] = ["full_time"]
        self.assertIsNone(self.score(job("IT Support Specialist", jt="Part-time")))
        self.assertIsNotNone(self.score(job("IT Support Specialist")))

    def test_part_time_uses_hourly_minimum(self):
        pt = lambda hourly: job("IT Support Specialist", jt="Part-time", salary=(hourly * 2080, hourly * 2080))
        self.assertEqual(jobtype.part_time_min_hourly(self.p, 62400), 30)
        self.assertIsNone(self.score(pt(20)))             # under $30/hr
        self.p["part_time_min_hourly"] = 18
        r = self.score(pt(20))
        self.assertIsNotNone(r)                            # would fail the $62,400 yearly floor as full-time
        self.assertIn("part-time", r[1])
        self.assertIn("pay $20.00+/hr", r[1])

    def test_read_hourly(self):
        self.assertEqual(jobtype.read_hourly("$18.50"), 18.5)
        self.assertIsNone(jobtype.read_hourly(" "))
        with self.assertRaises(ValueError):
            jobtype.read_hourly("lots")


class WeekBoxTests(unittest.TestCase):
    def test_folds_with_a_summary(self):
        from jobhunter import web
        out = web.week_box("2 of 10 applications · 5 new since yesterday", "<p>inner</p>")
        self.assertIn('<details id="week-box"', out)
        self.assertIn(" open>", out)
        self.assertIn("2 of 10 applications · 5 new since yesterday", out)
        self.assertIn("jh_week_open", out)


if __name__ == "__main__":
    unittest.main()
