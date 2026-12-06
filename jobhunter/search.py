"""One full search: fetch listings, keep the ones that fit, draft cover letters for the best."""
import time

from . import config, sources, verify, week
from .letters import draft_letters
from .store import db, save_matches


def run_search(profile, log=print, letters=20, progress=None, clock=time.monotonic):
    """progress(dict), if given, is called as job boards answer with total, done, failed, skipped, listings,
    added and last (the board that just answered). Matches are saved as boards answer (a few seconds apart),
    so they show up in the app while the rest are still being searched."""
    s = profile["search"]
    kws = s.get("keywords") or profile.get("target_titles") or []
    where = ", ".join(w.title() if w != "onsite" else "On-site" for w in s.get("workplace") or [])
    log(f"Searching for: {', '.join(kws) or '(no keywords yet)'}")
    log(f"Workplace: {where}" + (f" · near {s['location']}" if s.get("location") else ""))
    state = {"total": 0, "done": 0, "failed": 0, "skipped": 0, "listings": 0, "added": 0, "last": ""}
    waiting, last_save = [], [clock()]

    def report():
        if progress:
            progress(dict(state))

    def flush():
        if waiting:
            state["added"] += save_matches(list(waiting), profile)
            waiting.clear()
        last_save[0] = clock()

    def started(total):
        state["total"] = total
        report()

    def answered(name, got, err):
        waiting.extend(got)
        state["done"] += 1
        state["listings"] += len(got)
        if err == "Skipped":
            state["skipped"] += 1
        elif err:
            state["failed"] += 1
        state["last"] = name.replace("/", ": ")
        if clock() - last_save[0] >= 3:
            flush()
        report()

    jobs = sources.fetch_all(profile, log=log, on_start=started, on_result=answered)
    flush()
    log(f"Fetched {len(jobs)} listings in total.")
    added = state["added"]
    log(f"{added} new matches saved.")
    state["last"] = "Drafting cover letters"
    report()
    n, by_claude = draft_letters(profile, limit=letters)
    if n:
        log(f"Drafted {n} cover letters" + (f" ({by_claude} by Claude)." if by_claude else "."))
    boards = verify.only_boards(profile)
    if boards:
        try:
            def step(i, n):
                state["last"] = f"Finding company links for {', '.join(verify.BOARD_NAMES[b] for b in sorted(boards))} jobs ({i} of {n})"
                report()
            found, checked = verify.check_company_only(db(), boards, progress=step)
            if checked:
                log(f"Found the company's own posting for {found} of {checked} jobs whose board links are turned off.")
        except Exception as e:
            log(f"Company-link check stopped: {e}")
    total = db().execute("SELECT COUNT(*) FROM jobs WHERE status='new'").fetchone()[0]
    log(f"{total} matches are waiting for your review.")
    week.save_run(config.path("last_search.json"), added=added, waiting=total)
    return added
