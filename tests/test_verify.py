"""Offline tests for the company-site check and the company-link-only setting. Nothing here goes online."""
import copy
import os
import sqlite3
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from jobhunter import config, ghost, verify  # noqa: E402


def row(**kw):
    r = {"id": "himalayas:1", "source": "himalayas", "title": "IT Support Specialist", "company": "Acme",
         "url": "https://himalayas.app/companies/acme/jobs/it-support", "apply_url": "https://himalayas.app/x",
         "description": "", "verify_status": None, "verify_checked": None, "verify_board": None,
         "orig_url": None, "orig_apply_url": None, "status": "new", "first_seen": "2026-12-05"}
    r.update(kw)
    return r


def db_with(r):
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    cols = list(r)
    con.execute(f"CREATE TABLE jobs ({', '.join(cols)})")
    con.execute(f"INSERT INTO jobs VALUES ({','.join('?' * len(cols))})", [r[c] for c in cols])
    return con


class CheckTests(unittest.TestCase):
    def test_board_jobs_need_a_check(self):
        self.assertTrue(verify.needs_check(row()))
        self.assertFalse(verify.needs_check(row(source="greenhouse", url="https://boards.greenhouse.io/acme/jobs/1")))
        self.assertTrue(verify.due(row()))

    def test_finds_board_names_in_links(self):
        found = verify.boards_in("Apply at https://boards.greenhouse.io/acme/jobs/123 or https://jobs.lever.co/acme/x")
        self.assertIn(("greenhouse", "acme"), found)
        self.assertIn(("lever", "acme"), found)

    def test_confirmed_switches_links_and_board_link_undoes_it(self):
        con = db_with(row(source="remoteok", url="https://remoteok.com/x", apply_url="https://remoteok.com/x"))
        verify.save(con, "himalayas:1", {"status": "confirmed", "url": "https://jobs.lever.co/acme/1",
                                         "apply_url": "https://jobs.lever.co/acme/1/apply", "board": "Lever"})
        r = con.execute("SELECT * FROM jobs").fetchone()
        self.assertEqual((r["url"], r["orig_url"]), ("https://jobs.lever.co/acme/1", "https://remoteok.com/x"))
        self.assertIn("✓ Company site", verify.pill(r))
        verify.use_board_link(con, "himalayas:1")
        r = con.execute("SELECT * FROM jobs").fetchone()
        self.assertEqual((r["url"], r["verify_status"]), ("https://remoteok.com/x", "kept_board"))

    def test_not_listed_adds_ghost_risk(self):
        base = ghost.rate(row(verify_status=None))["score"]
        self.assertEqual(ghost.rate(row(verify_status="not_listed"))["score"] - base, 20)  # +25 replaces the board's +5


class CompanyOnlyTests(unittest.TestCase):
    def test_off_by_default(self):
        p = copy.deepcopy(config.DEFAULT_PROFILE)
        self.assertEqual(verify.only_boards(p), set())
        self.assertFalse(verify.company_only(row(), verify.only_boards(p)))

    def test_held_until_confirmed(self):
        boards = verify.only_boards({"company_link_only": ["himalayas", "nonsense"]})
        self.assertEqual(boards, {"himalayas"})
        self.assertTrue(verify.company_only(row(), boards))
        self.assertTrue(verify.company_only(row(source="manual"), boards))         # a himalayas.app link you added
        self.assertFalse(verify.company_only(row(verify_status="confirmed"), boards))
        self.assertFalse(verify.company_only(row(source="remotive", url="https://remotive.com/x", apply_url=""), boards))
        self.assertIn("Himalayas links are turned off", verify.company_only_note(row(verify_status="unknown"), boards))

    def test_board_link_stays_off(self):
        con = db_with(row(verify_status="confirmed", url="https://jobs.lever.co/acme/1",
                          orig_url="https://himalayas.app/x"))
        verify.use_board_link(con, "himalayas:1", {"himalayas"})
        self.assertEqual(con.execute("SELECT url FROM jobs").fetchone()[0], "https://jobs.lever.co/acme/1")
        self.assertNotIn("Use the job board", verify.card(con.execute("SELECT * FROM jobs").fetchone(), {"himalayas"}))

    def test_checks_after_a_search(self):
        con = db_with(row())
        seen = []
        orig = verify.check_and_save
        verify.check_and_save = lambda c, r: seen.append(r["id"]) or {"status": "confirmed"}
        try:
            self.assertEqual(verify.check_company_only(con, {"himalayas"}), (1, 1))
            self.assertEqual(verify.check_company_only(con, set()), (0, 0))
        finally:
            verify.check_and_save = orig
        self.assertEqual(seen, ["himalayas:1"])


if __name__ == "__main__":
    unittest.main()
