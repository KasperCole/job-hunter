"""Offline tests for Canada as a search country, CAD pay, and the H-1B / LMIA options."""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from jobhunter import config, locations, prefill, sources, workauth  # noqa: E402


def profile(**over):
    p = copy.deepcopy(config.DEFAULT_PROFILE)
    p.update(over)
    return p


class ReadPostingTests(unittest.TestCase):
    def test_no_sponsorship_wording(self):
        for t in ("We are unable to sponsor visas at this time.",
                  "Applicants must be authorized to work in the US without the need for current or future visa sponsorship.",
                  "No sponsorship available.", "We do not offer visa sponsorship.", "Sponsorship is not available.",
                  "Must be a U.S. citizen.", "Requires an active secret clearance."):
            self.assertEqual(workauth.read(t, "US"), "no", t)

    def test_sponsors_wording(self):
        for t in ("Visa sponsorship is available for this role.", "We will sponsor H-1B visas.", "H-1B transfers welcome.",
                  "Sponsorship visa offered for the right person."):
            self.assertEqual(workauth.read(t, "US"), "yes", t)

    def test_card_network_visa_is_not_sponsorship(self):
        for t in ("Help cardholders with Visa and Mastercard disputes.", "Join Visa Inc. as a support analyst.",
                  "We sponsor community events.", "Will you now or in the future require sponsorship?"):
            self.assertIsNone(workauth.read(t, "US"), t)

    def test_canada(self):
        self.assertEqual(workauth.read("Must be a Canadian citizen or permanent resident.", "CA"), "no")
        self.assertEqual(workauth.read("We are not able to support an LMIA.", "CA"), "no")
        self.assertEqual(workauth.read("We support LMIA applications for the right candidate.", "CA"), "yes")


class FilterTests(unittest.TestCase):
    NO = {"title": "IT Support", "location": "Remote - US", "description": "We cannot sponsor visas."}
    YES_CA = {"title": "IT Support", "location": "Toronto, ON", "description": "LMIA support available."}

    def test_off_by_default(self):
        p = profile()
        self.assertFalse(workauth.hide(self.NO, p))
        self.assertEqual(workauth.tag(self.NO, p), "")

    def test_hide_or_flag(self):
        self.assertTrue(workauth.hide(self.NO, profile(needs_h1b=True)))
        p = profile(needs_h1b=True, sponsor_filter="flag")
        self.assertFalse(workauth.hide(self.NO, p))
        self.assertIn("No sponsorship", workauth.tag(self.NO, p))

    def test_each_box_is_for_its_own_country(self):
        self.assertFalse(workauth.hide(self.NO, profile(needs_lmia=True)))      # US job, Canada box
        self.assertEqual(workauth.tag(self.YES_CA, profile(needs_h1b=True)), "")
        self.assertIn("LMIA", workauth.tag(self.YES_CA, profile(needs_lmia=True)))

    def test_prefill_answer(self):
        row = {"cover_letter": "", "location": "Remote - US"}
        self.assertEqual(prefill.field_value("sponsorship", row, profile(needs_h1b=True)), "Yes")
        self.assertEqual(prefill.field_value("sponsorship", row, profile(needs_lmia=True, needs_sponsorship="no")), "No")
        self.assertEqual(prefill.field_value("sponsorship", dict(row, location="Vancouver, BC"),
                                             profile(needs_lmia=True)), "Yes")


class CanadaTests(unittest.TestCase):
    def test_remote_country(self):
        ok = locations.remote_ok_for
        self.assertFalse(ok("Toronto, ON, CA", "US"))
        self.assertTrue(ok("Toronto, ON, CA", "CA"))
        self.assertTrue(ok("Ontario, CA", "US"))                # Ontario, California
        self.assertFalse(ok("Remote - USA", "CA"))
        self.assertTrue(ok("Remote - USA", "US,CA"))
        self.assertTrue(ok("Remote - Canada", "US,CA"))
        self.assertFalse(ok("Vancouver, WA", "CA"))
        self.assertFalse(ok("Remote", "CA", "Support Specialist - US only"))
        self.assertTrue(ok("Remote - North America", "CA"))

    def test_local_in_canada(self):
        self.assertTrue(locations.is_local("Mississauga, ON, CA", "Toronto", "ON"))
        self.assertTrue(locations.is_local("Toronto, Ontario, Canada", "Toronto", "ON"))
        self.assertFalse(locations.is_local("Austin, TX", "Toronto", "ON"))
        self.assertTrue(locations.is_local("Guelph, ON", "Guelph", "ON"))

    def test_pay_currency_and_conversion(self):
        j = sources.job("lever", "1", "IT Support", "Acme", "Toronto, ON", "u", "u", "Salary: $70,000 - $80,000")
        self.assertEqual((j["currency"], j["salary_min"]), ("CAD", None))
        self.assertEqual(sources.parse_salary("CA$70,000 - CA$80,000"), (70000, 80000))
        self.assertEqual(sources.pay_currency("Remote - US", "Pay: CAD $90,000"), "CAD")
        self.assertEqual(sources.pay_currency("Remote - US", "Pay: $90,000"), "USD")
        us, ca = profile(), profile(search=dict(config.DEFAULT_PROFILE["search"], remote_country="CA"))
        self.assertEqual(config.currency(ca), "CAD")
        self.assertEqual(config.convert_pay(100000, "USD", ca), 138000)
        self.assertEqual(config.convert_pay(138000, "CAD", us), 100000)
        self.assertEqual(config.convert_pay(50000, "USD", us), 50000)


class SponsorsOnlyTests(unittest.TestCase):
    JOBS = [{"title": "Support Engineer", "location": "Remote, US", "description": "We will sponsor H-1B visas."},
            {"title": "Support Engineer", "location": "Remote, US", "description": "We are unable to sponsor visas."},
            {"title": "Support Engineer", "location": "Remote, US", "description": "Great benefits."},
            {"title": "Support Analyst", "location": "Toronto, ON", "description": "We support LMIA applications."}]

    def test_off_by_default_keeps_everything(self):
        rows, hidden = workauth.keep_sponsoring(self.JOBS, profile())
        self.assertEqual((len(rows), hidden), (4, 0))
        self.assertFalse(config.DEFAULT_PROFILE["sponsors_only"])

    def test_on_keeps_only_sponsoring_jobs(self):
        rows, hidden = workauth.keep_sponsoring(self.JOBS, profile(sponsors_only=True))
        self.assertEqual([r["description"] for r in rows], ["We will sponsor H-1B visas.", "We support LMIA applications."])
        self.assertEqual(hidden, 2)

    def test_switch_tags_without_the_h1b_box_and_does_not_hide_at_search(self):
        p = profile(sponsors_only=True)
        self.assertIn("Sponsors visas", workauth.tag(self.JOBS[0], p))
        self.assertFalse(workauth.hide(self.JOBS[1], p))
        self.assertTrue(workauth.hide(self.JOBS[1], profile(needs_h1b=True)))


if __name__ == "__main__":
    unittest.main()
