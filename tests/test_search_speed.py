"""Offline tests for the faster search: progress callbacks, the time budget, Workday caps and saving as boards answer."""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from jobhunter import config, locations, search, sources  # noqa: E402


def profile():
    p = copy.deepcopy(config.DEFAULT_PROFILE)
    p["target_titles"] = ["Help Desk Technician"]
    p["search"]["workplace"] = ["remote"]
    p["search"]["gov_state"] = ""
    return p


class Patch:
    """Swap module attributes for the length of a test."""
    def __init__(self, mod, **new):
        self.mod, self.new, self.old = mod, new, {}

    def __enter__(self):
        for k, v in self.new.items():
            self.old[k] = getattr(self.mod, k)
            setattr(self.mod, k, v)

    def __exit__(self, *a):
        for k, v in self.old.items():
            setattr(self.mod, k, v)


def listing(n):
    return sources.job("lever", n, "Help Desk Technician", f"Co {n}", "Remote", "u", "u", "", None, (None, None), "remote")


def boom(q):
    raise TimeoutError()


class FetchAllTests(unittest.TestCase):
    def setUp(self):
        self.comps = {"greenhouse": ["a", "b"], "lever": [], "ashby": [],
                      "workday": [{"name": "Bank", "url": "https://bank.wd5.myworkdayjobs.com/External"}]}

    def fakes(self, **extra):
        base = dict(load_companies=lambda: self.comps, src_remotive=lambda q: [listing("r1")], src_remoteok=boom,
                    src_himalayas=lambda q: [], src_jobicy=lambda q: [], src_themuse=lambda q: [],
                    src_greenhouse=lambda b: [listing(b)],
                    src_workday=lambda w, terms, targets, **kw: [listing("wd")])
        base.update(extra)
        return Patch(sources, **base)

    def test_reports_each_board_as_it_answers(self):
        starts, answers, log = [], [], []
        with self.fakes():
            got = sources.fetch_all(profile(), log=log.append, on_start=starts.append,
                                    on_result=lambda name, jobs, err: answers.append((name, len(jobs), err)))
        self.assertEqual(starts, [8])
        self.assertEqual(len(answers), 8)
        self.assertIn(("RemoteOK", 0, "TimeoutError"), answers)
        self.assertIn(("Greenhouse/a", 1, None), answers)
        self.assertIn(("Workday/Bank", 1, None), answers)
        self.assertEqual(len(got), 4)
        self.assertTrue(any("didn't answer" in line for line in log))

    def test_workday_sites_are_skipped_once_time_is_up(self):
        answers, log = [], []
        with self.fakes():
            got = sources.fetch_all(profile(), log=log.append, budget=-1,
                                    on_result=lambda name, jobs, err: answers.append((name, err)))
        self.assertIn(("Workday/Bank", "Skipped"), answers)
        self.assertEqual(len(got), 3)
        self.assertTrue(any("skipped to keep the search quick" in line for line in log))

    def test_a_failing_save_does_not_stop_the_search(self):
        log = []

        def bad(name, jobs, err):
            raise ValueError("disk full")
        with self.fakes():
            got = sources.fetch_all(profile(), log=log.append, on_result=bad)
        self.assertEqual(len(got), 4)
        self.assertTrue(any("Couldn't save" in line for line in log))


class WorkdayCapTests(unittest.TestCase):
    ENTRY = {"name": "Example Bank", "url": "https://examplebank.wd5.myworkdayjobs.com/External"}

    def post(self, url, payload):
        self.posts.append(payload["searchText"])
        return {"jobPostings": [{"title": "Help Desk Technician", "externalPath": f"/job/Remote/HD_{payload['searchText']}{i}",
                                 "locationsText": "Remote - US"} for i in range(12)]}

    def fetch(self, url):
        self.opened.append(url)
        return {"jobPostingInfo": {"remoteType": "Fully Remote"}}

    def setUp(self):
        self.posts, self.opened = [], []

    def test_opens_only_a_few_job_pages_per_site(self):
        jobs = sources.src_workday(self.ENTRY, ["a", "b"], ["Help Desk Technician"], fetch=self.fetch, post=self.post,
                                   sleep=lambda s: None)
        self.assertEqual(len(jobs), 24)                      # every match is kept...
        self.assertEqual(len(self.opened), sources.WORKDAY_DETAILS)   # ...but only a few pages are opened

    def test_uses_a_limited_number_of_terms(self):
        terms = [str(i) for i in range(sources.WORKDAY_TERMS + 3)]
        sources.src_workday(self.ENTRY, terms, ["Help Desk Technician"], fetch=self.fetch, post=self.post,
                            sleep=lambda s: None)
        self.assertEqual(len(self.posts), sources.WORKDAY_TERMS)

    def test_stops_at_the_deadline_but_keeps_what_it_found(self):
        jobs = sources.src_workday(self.ENTRY, ["a", "b"], ["Help Desk Technician"], fetch=self.fetch, post=self.post,
                                   sleep=lambda s: None, deadline=0, clock=lambda: 1)
        self.assertEqual((self.posts, self.opened, len(jobs)), (["a"], [], 12))


class StreamingSaveTests(unittest.TestCase):
    def test_matches_are_saved_while_boards_answer(self):
        saved, progress, now = [], [], [0]

        def fake_fetch(profile, log=print, on_start=None, on_result=None):
            on_start(3)
            for i, name in enumerate(["Lever/a", "Lever/b", "Workday/c"]):
                now[0] += 5                  # each board answers 5 seconds after the last
                on_result(name, [listing(name)], "Skipped" if name.startswith("Workday") else None)
            return []

        def fake_save(jobs, p):
            saved.append(len(jobs))
            return len(jobs)

        class DB:
            def execute(self, sql):
                return self

            def fetchone(self):
                return [7]
        with Patch(sources, fetch_all=fake_fetch), \
                Patch(search, save_matches=fake_save, draft_letters=lambda p, limit: (0, 0), db=lambda: DB(),
                      week=type("W", (), {"save_run": staticmethod(lambda *a, **k: None)})()):
            added = search.run_search(profile(), log=lambda s: None, progress=progress.append, clock=lambda: now[0])
        self.assertEqual(saved, [1, 1, 1])
        self.assertEqual(added, 3)
        mid = progress[2]
        self.assertEqual((mid["total"], mid["done"], mid["added"], mid["last"]), (3, 2, 2, "Lever: b"))
        self.assertEqual(progress[-2]["skipped"], 1)
        self.assertEqual(progress[-1]["last"], "Drafting cover letters")


class OutsideTheCountryTests(unittest.TestCase):
    def test_title_naming_another_country(self):
        ok = locations.remote_ok_for
        self.assertFalse(ok("Remote", "US", "Support Engineer - India (IST hours)"))
        self.assertFalse(ok("Remote", "US", "Help Desk Analyst, Bengaluru"))
        self.assertTrue(ok("Remote", "US", "Help Desk Analyst (US or UK)"))
        self.assertTrue(ok("Remote", "US", "IT Support - Paris, TX"))
        self.assertTrue(ok("Remote", "IN", "Support Engineer - India (IST hours)"))

    def test_must_be_based_in_another_country(self):
        ok = locations.remote_ok_for
        self.assertFalse(ok("Remote", "US", "IT Support", "Candidates must be based in India and work IST hours."))
        self.assertFalse(ok("Remote", "US", "IT Support", "You will need to be located in the Philippines."))
        self.assertTrue(ok("Remote", "US", "IT Support", "You must be based in the United States."))
        self.assertTrue(ok("Remote - USA", "US", "IT Support", "Team members must reside in Canada or the USA."))

    def test_more_cities(self):
        ok = locations.remote_ok_for
        self.assertFalse(ok("Hyderabad"))
        self.assertFalse(ok("Remote - Manila"))
        self.assertTrue(ok("Ontario, CA"))          # California
        self.assertTrue(ok("Remote (Texas)"))


if __name__ == "__main__":
    unittest.main()
