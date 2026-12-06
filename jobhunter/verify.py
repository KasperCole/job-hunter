"""Confirm a job board listing on the hiring company's own site.

Jobs from remote-job boards (RemoteOK, Himalayas, Remotive, Jobicy) and job links you add from LinkedIn or Indeed
are copies of a company's posting. This looks for the same posting on the company's own job board (Greenhouse,
Lever, Ashby, Workday, SmartRecruiters, Workable, Recruitee, BambooHR, iCIMS or Jobvite). It finds the board from the
listing's own links, the boards in companies.json, the careers pages on the company's website, and finally board
names that match the company's name (including Workday sites, which most large companies use):

  - Found: the job is marked "Confirmed on company site", and Open listing and Pre-fill use the company's own link.
    The board's link is kept so you can still see where it was found.
  - The company's board was found but doesn't list the job: it's flagged "Not on company site", which adds to the
    ghost job risk. The posting may have closed, or it may never have been real.
  - No company board could be found: nothing changes, and the job page says so.

It runs when you open a job (or press Check), and after each search for jobs from boards you've set to use only
the company's link (My profile > "Use only the company's link for jobs from"). It only reads public job listings;
it never applies, signs in or contacts anyone.
"""
import concurrent.futures as cf
import datetime as dt
import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from .config import UA
TIMEOUT = 12
RECHECK_DAYS = 7          # an old result is checked again when you open the job

# Where a job came from a copy rather than the company itself.
BOARD_SOURCES = {"remoteok", "himalayas", "remotive", "jobicy", "linkedin", "indeed"}
BOARD_HOSTS = re.compile(r"(?i)(linkedin\.com|indeed\.com|ziprecruiter\.com|glassdoor\.com|monster\.com|"
                         r"simplyhired\.com|talent\.com|jooble\.org|remoteok\.(?:com|io)|himalayas\.app|"
                         r"remotive\.com|jobicy\.com|weworkremotely\.com|builtin\.com|wellfound\.com)")

ATS_NAMES = {"greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby", "workday": "Workday",
             "smartrecruiters": "SmartRecruiters", "workable": "Workable", "recruitee": "Recruitee",
             "bamboohr": "BambooHR", "icims": "iCIMS", "jobvite": "Jobvite"}
# Career sites Job Hunter can recognize but not search. A link to one still tells you where to look.
OTHER_SITES = [("Oracle", re.compile(r"(?i)https?://[\w.-]+\.oraclecloud\.com/hcmUI/CandidateExperience/[^\s\"'<>]*")),
               ("Taleo", re.compile(r"(?i)https?://[\w.-]+\.taleo\.net/careersection/[^\s\"'<>]*")),
               ("SuccessFactors", re.compile(r"(?i)https?://(?:career\d*\.successfactors\.(?:com|eu)|jobs\.sap\.com)/[^\s\"'<>]*")),
               ("UKG", re.compile(r"(?i)https?://recruiting2?\.ultipro\.com/[^\s\"'<>]*")),
               ("ADP", re.compile(r"(?i)https?://workforcenow\.adp\.com/[^\s\"'<>]*")),
               ("Paylocity", re.compile(r"(?i)https?://recruiting\.paylocity\.com/[^\s\"'<>]*"))]

# Links to a company's job board, found in a page or a job's own link. Group 1 is the board name.
_ATS_LINKS = [
    ("greenhouse", re.compile(r"(?i)(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_(?:board|app)(?:/js)?\?for=)?([a-z0-9][\w-]*)")),
    ("greenhouse", re.compile(r"(?i)boards-api\.greenhouse\.io/v1/boards/([a-z0-9][\w-]*)")),
    ("lever", re.compile(r"(?i)jobs\.(?:eu\.)?lever\.co/([a-z0-9][\w.-]*)")),
    ("ashby", re.compile(r"(?i)jobs\.ashbyhq\.com/([a-z0-9][\w.%-]*)")),
    ("smartrecruiters", re.compile(r"(?i)(?:jobs|careers)\.smartrecruiters\.com/([a-z0-9][\w-]*)")),
    ("workable", re.compile(r"(?i)apply\.workable\.com/([a-z0-9][\w-]*)")),
    ("recruitee", re.compile(r"(?i)\b([a-z0-9][\w-]*)\.recruitee\.com")),
    ("bamboohr", re.compile(r"(?i)\b([a-z0-9][\w-]*)\.bamboohr\.com")),
    ("icims", re.compile(r"(?i)\b((?:careers-|jobs-|external-)?[a-z0-9][\w-]*\.icims\.com)")),
    ("jobvite", re.compile(r"(?i)jobs\.jobvite\.com/([a-z0-9][\w-]*)")),
]
_WORKDAY = re.compile(r"(?i)https?://([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)")
_NOT_BOARDS = {"embed", "api", "v1", "j", "jobs", "job", "www", "careers", "static", "assets", "js", "css", "app", "apply",
               "www.icims.com", "static.icims.com", "careers-api", "cdn"}
# Workday data centres, most common first. A company's site is <tenant>.<one of these>.myworkdayjobs.com.
WORKDAY_HOSTS = ("wd1", "wd5", "wd3", "wd12", "wd10", "wd2", "wd501", "wd503", "wd103", "wd108")
WORKDAY_SITES = ("External", "Careers", "{T}_Careers", "{T}", "{T}Careers", "External_Careers", "Search", "jobs")


def setup(con):
    have = {r[1] for r in con.execute("PRAGMA table_info(jobs)")}
    for col in ("verify_status", "verify_board", "verify_checked", "orig_url", "orig_apply_url"):
        if col not in have:
            con.execute(f"ALTER TABLE jobs ADD COLUMN {col} TEXT")


def _get(r, k):
    try:
        return r[k]
    except (KeyError, IndexError):
        return None


def needs_check(r):
    """Is this a copy of a posting from a job board, so it's worth finding on the company's site?"""
    src = (_get(r, "source") or "").lower()
    url = " ".join(x for x in (_get(r, "orig_url"), _get(r, "url"), _get(r, "apply_url")) if x)
    return src in BOARD_SOURCES or (src == "manual" and bool(BOARD_HOSTS.search(url)))


# Boards whose own links can be turned off in My profile, so their jobs only ever open on the company's own site.
BOARD_NAMES = {"himalayas": "Himalayas", "remoteok": "RemoteOK", "remotive": "Remotive", "jobicy": "Jobicy"}
BOARD_LINK_HOSTS = {"himalayas": "himalayas.app", "remoteok": "remoteok.", "remotive": "remotive.com", "jobicy": "jobicy.com"}


def only_boards(profile):
    """The boards whose own links you turned off (profile "company_link_only", e.g. ["himalayas"])."""
    return {b for b in (profile or {}).get("company_link_only") or [] if b in BOARD_NAMES}


def held_board(r, boards):
    """The company-link-only board this job came from, or ''."""
    src = (_get(r, "source") or "").lower()
    if src in boards:
        return src
    url = " ".join(x for x in (_get(r, "orig_url"), _get(r, "url"), _get(r, "apply_url")) if x)
    return next((b for b in boards if BOARD_LINK_HOSTS[b] in url), "")


def company_only(r, boards):
    """A job from a company-link-only board that hasn't been found on the company's site yet.
    These never open or pre-fill the board's link."""
    return bool(boards) and bool(held_board(r, boards)) and _get(r, "verify_status") != "confirmed"


def search_link(r):
    """A web search for the company's own posting, for when the check can't find it."""
    q = f'{_get(r, "company") or ""} careers "{_get(r, "title") or ""}"'
    return "https://www.google.com/search?q=" + urllib.parse.quote_plus(q)


def due(r, now=None):
    """Check it now? Yes when never checked, or when the last answer wasn't 'confirmed' and is a week old."""
    if not needs_check(r):
        return False
    st, when = _get(r, "verify_status"), _get(r, "verify_checked")
    if not st or st == "error":
        return True
    if st == "confirmed":
        return False
    try:
        age = (now or dt.datetime.now(dt.timezone.utc)) - dt.datetime.fromisoformat(when)
        return age.days >= RECHECK_DAYS
    except (TypeError, ValueError):
        return True


# --------------------------------------------------------------------------- matching

_NOISE = re.compile(r"(?i)\b(remote|hybrid|on-?site|in-?office|us|usa|u\.s\.|united states|north america|americas|"
                    r"emea|full[- ]time|part[- ]time|contract|temporary|anywhere|work from home|wfh|"
                    r"new york|nyc|ny|est|pst|cst|eastern|pacific|central|time ?zone)\b")
_LEVELS = {"i", "ii", "iii", "iv", "v", "1", "2", "3", "4", "senior", "sr", "junior", "jr", "lead", "principal",
           "staff", "manager", "director", "head", "associate", "intern", "vp", "chief"}
_ABBR = {"sr": "senior", "jr": "junior", "mgr": "manager", "eng": "engineer", "engr": "engineer", "tech": "technical",
         "assoc": "associate", "spec": "specialist", "rep": "representative", "admin": "administrator"}


def words(title):
    t = re.sub(r"\([^)]*\)|\[[^]]*\]", lambda m: " " + m.group(0)[1:-1] + " ", (title or "").lower())
    t = _NOISE.sub(" ", t.replace("&", " and "))
    out = [_ABBR.get(w, w) for w in re.findall(r"[a-z0-9]+", t)]
    return [w for w in out if w not in ("and", "the", "a", "of", "for", "to", "in", "at", "with")]


def same_title(a, b):
    """The same job title, allowing for location tags, brackets and abbreviations, but not a different level."""
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return False
    if wa == wb:
        return True
    sa, sb = set(wa), set(wb)
    if (sa ^ sb) & _LEVELS:
        return False            # Support Engineer vs Senior Support Engineer, or II vs III
    small, big = (sa, sb) if len(sa) <= len(sb) else (sb, sa)
    if small <= big and len(big - small) <= 1 and len(small) >= 2:
        return True             # one extra word, e.g. a team or product name
    return len(sa & sb) / len(sa | sb) >= 0.8


def _key(name):
    k = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    return re.sub(r"(inc|llc|ltd|corp|corporation|co|technologies|technology|labs|hq|software)$", "", k) or k


def slug_guesses(company):
    base = re.sub(r",?\s+(inc\.?|llc|ltd\.?|corp\.?|corporation|co\.?|plc|gmbh)$", "", (company or "").strip(), flags=re.I)
    low = re.sub(r"[^a-z0-9 ]", "", base.lower().replace("&", "and").replace(".", " ")).split()
    if not low:
        return []
    out = ["".join(low), "-".join(low)]
    if len(low) > 1:
        out.append(low[0])
    out.append("".join(low) + "hq")
    seen = []
    for s in out:
        if s and s not in seen and len(s) >= 3:
            seen.append(s)
    return seen


# --------------------------------------------------------------------------- network

def _open(url, data=None, headers=None):
    h = {"User-Agent": UA, "Accept": "application/json, text/html;q=0.9, */*;q=0.5"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method="POST" if data is not None else "GET")
    return urllib.request.urlopen(req, timeout=TIMEOUT)


def fetch_text(url):
    """(final url after redirects, page text)."""
    with _open(url) as r:
        return r.geturl(), r.read(2_000_000).decode("utf-8", "replace")


def fetch_json(url, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    with _open(url, data, {"Content-Type": "application/json"} if data else None) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


class NoBoard(Exception):
    """That board name doesn't exist (404)."""


def _json_or_noboard(url, payload=None):
    try:
        return fetch_json(url, payload)
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            raise NoBoard(url)
        raise



# --------------------------------------------------------------------------- each job board: [(title, url, apply_url)]

def list_greenhouse(slug, title):
    d = _json_or_noboard(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
    return [(j.get("title"), j.get("absolute_url"), j.get("absolute_url")) for j in d.get("jobs", [])]


def list_lever(slug, title):
    d = _json_or_noboard(f"https://api.lever.co/v0/postings/{slug}?mode=json")
    if not isinstance(d, list):
        raise NoBoard(slug)
    return [(j.get("text"), j.get("hostedUrl"), j.get("applyUrl") or j.get("hostedUrl")) for j in d]


def list_ashby(slug, title):
    d = _json_or_noboard(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
    return [(j.get("title"), j.get("jobUrl"), j.get("applyUrl") or j.get("jobUrl"))
            for j in d.get("jobs", []) if j.get("isListed") is not False]


def list_smartrecruiters(slug, title):
    q = urllib.parse.quote(title or "")
    d = _json_or_noboard(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100&q={q}")
    out = []
    for j in d.get("content", []):
        u = f"https://jobs.smartrecruiters.com/{slug}/{j.get('id')}"
        out.append((j.get("name"), u, u))
    if not out and not d.get("totalFound") and q:
        d = _json_or_noboard(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=1")
        if not d.get("totalFound"):
            raise NoBoard(slug)        # SmartRecruiters answers every name; an empty one isn't a real board
    return out


def list_workable(slug, title):
    d = _json_or_noboard(f"https://apply.workable.com/api/v1/widget/accounts/{slug}")
    return [(j.get("title"), j.get("url") or j.get("shortlink"), j.get("application_url") or j.get("url"))
            for j in d.get("jobs", [])]


def list_recruitee(slug, title):
    d = _json_or_noboard(f"https://{slug}.recruitee.com/api/offers/")
    return [(j.get("title"), j.get("careers_url"), j.get("careers_apply_url") or j.get("careers_url"))
            for j in d.get("offers", [])]


def list_bamboohr(slug, title):
    d = _json_or_noboard(f"https://{slug}.bamboohr.com/careers/list")
    out = []
    for j in d.get("result", []):
        u = f"https://{slug}.bamboohr.com/careers/{j.get('id')}"
        out.append((j.get("jobOpeningName"), u, u))
    return out


def list_workday(board, title):
    """board is 'tenant|wdN|site'. Workday has search, so ask for this title."""
    tenant, wd, site = board.split("|")
    host = f"https://{tenant}.{wd}.myworkdayjobs.com"
    d = _json_or_noboard(f"{host}/wday/cxs/{tenant}/{site}/jobs",
                         {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": title or ""})
    out = []
    for p in d.get("jobPostings") or []:
        if p.get("externalPath"):
            u = f"{host}/{site}{p['externalPath']}"
            out.append((p.get("title"), u, u.rstrip("/") + "/apply"))
    return out


_ANCHOR = re.compile(r"(?is)<a\b[^>]*href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>")


def _anchors(base, text, must=""):
    out = []
    for href, inner in _ANCHOR.findall(text or ""):
        label = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", inner))).strip()
        if label and (not must or re.search(must, href)):
            u = urllib.parse.urljoin(base, html.unescape(href))
            out.append((label, u, u))
    return out


def list_icims(host, title):
    q = urllib.parse.quote(title or "")
    url = f"https://{host}/jobs/search?ss=1&searchKeyword={q}&in_iframe=1"
    try:
        final, text = fetch_text(url)
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            raise NoBoard(host)
        raise
    out = []
    for label, u, _ in _anchors(final, text, r"/jobs/\d+/"):
        u = re.sub(r"[?&]in_iframe=1$", "", u.replace("?in_iframe=1&", "?").replace("&in_iframe=1", ""))
        out.append((label, u, u))
    return out


def list_jobvite(slug, title):
    q = urllib.parse.quote(title or "")
    try:
        final, text = fetch_text(f"https://jobs.jobvite.com/{slug}/search?q={q}")
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            raise NoBoard(slug)
        raise
    return _anchors(final, text, r"/job/")


LISTERS = {"greenhouse": list_greenhouse, "lever": list_lever, "ashby": list_ashby,
           "smartrecruiters": list_smartrecruiters, "workable": list_workable, "recruitee": list_recruitee,
           "bamboohr": list_bamboohr, "workday": list_workday, "icims": list_icims, "jobvite": list_jobvite}


def boards_in(text):
    """Every company job board linked from a page or a URL: [(ats, board)]."""
    out = []
    for ats, rx in _ATS_LINKS:
        for m in rx.finditer(text or ""):
            b = urllib.parse.unquote(m.group(1)).strip(".-").lower() if ats != "ashby" else urllib.parse.unquote(m.group(1)).strip(".-")
            if b.lower() not in _NOT_BOARDS and (ats, b) not in out:
                out.append((ats, b))
    for m in _WORKDAY.finditer(text or ""):
        b = f"{m.group(1).lower()}|{m.group(2).lower()}|{m.group(3)}"
        if m.group(3).lower() not in ("wday", "job") and ("workday", b) not in out:
            out.append(("workday", b))
    return out


def _board_url(ats, board):
    if ats == "workday":
        t, wd, site = board.split("|")
        return f"https://{t}.{wd}.myworkdayjobs.com/{site}"
    return {"greenhouse": f"https://job-boards.greenhouse.io/{board}", "lever": f"https://jobs.lever.co/{board}",
            "ashby": f"https://jobs.ashbyhq.com/{board}", "smartrecruiters": f"https://jobs.smartrecruiters.com/{board}",
            "workable": f"https://apply.workable.com/{board}", "recruitee": f"https://{board}.recruitee.com",
            "bamboohr": f"https://{board}.bamboohr.com/careers", "icims": f"https://{board}/jobs",
            "jobvite": f"https://jobs.jobvite.com/{board}"}[ats]


def other_sites(text):
    """[(name, url)] for career sites that can be recognized but not searched."""
    out = []
    for name, rx in OTHER_SITES:
        m = rx.search(text or "")
        if m:
            out.append((name, m.group(0)))
    return out


_CAREER_LINK = re.compile(r"(?i)career|jobs|join[-_ ]?us|work[-_ ](?:with|for)[-_ ]us|opportunit|openings|vacanc|hiring")


def careers_pages(website, say=lambda *a: None, limit=6):
    """Read the company's website and the careers pages it links to. Returns [(url, text)]."""
    site = website.rstrip("/")
    if not re.match(r"(?i)https?://", site):
        site = "https://" + site
    host = re.sub(r"^www\.", "", urllib.parse.urlparse(site).netloc.lower())
    queue, seen, pages = [site + "/careers", site + "/jobs", site], set(), []
    while queue and len(pages) < limit:
        u = queue.pop(0)
        if u in seen:
            continue
        seen.add(u)
        try:
            final, text = fetch_text(u)
        except Exception as e:
            say(f"{u}: {e}")
            continue
        pages.append((final, text))
        if boards_in(final + " " + text) or other_sites(final + " " + text):
            break                       # found where their jobs live
        for label, link, _ in _anchors(final, text):
            lh = re.sub(r"^www\.", "", urllib.parse.urlparse(link).netloc.lower())
            same = lh == host or lh.endswith("." + host) or lh.startswith(("careers.", "jobs."))
            if (_CAREER_LINK.search(label) or _CAREER_LINK.search(urllib.parse.urlparse(link).path)) and same \
                    and link not in seen and link not in queue and len(queue) < 12:
                queue.append(link)
    return pages


def guess_website(company):
    guesses = slug_guesses(company)
    return f"https://www.{guesses[0]}.com" if guesses else ""


def _workday_root(tenant, wd):
    """Does <tenant>.<wd>.myworkdayjobs.com exist? Its front page usually sends you on to the careers site.
    Returns 'tenant|wd|site', 'tenant|wd|' when it answers without naming the site, or None."""
    host = f"{tenant}.{wd}.myworkdayjobs.com"
    try:
        final, text = fetch_text(f"https://{host}/")
    except Exception:
        return None
    named = [b for a, b in boards_in(final + " " + text) if a == "workday" and b.startswith(f"{tenant}|{wd}|")]
    if named:
        return named[0]
    if urllib.parse.urlparse(final).netloc.lower() == host and not re.search(r"(?i)not found|invalid|doesn.t exist|error", text[:5000]):
        return f"{tenant}|{wd}|"
    return None


def find_workday(company, say=lambda *a: None):
    """Look for a Workday careers site named after the company. Returns ['tenant|wdN|site', ...]."""
    tenants = [t for t in slug_guesses(company) if "-" not in t and not t.endswith("hq")][:2]
    jobs = [(t, wd) for t in tenants for wd in WORKDAY_HOSTS]
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        roots = [b for b in ex.map(lambda tw: _workday_root(*tw), jobs) if b]
    out = [b for b in roots if not b.endswith("|")]
    for b in [b for b in roots if b.endswith("|")][:2] if not out else []:
        tenant, wd, _ = b.split("|")
        for name in WORKDAY_SITES:          # the front page didn't name the site; try the usual names
            name = name.replace("{T}", tenant.capitalize())
            try:
                list_workday(f"{tenant}|{wd}|{name}", "")
                out.append(f"{tenant}|{wd}|{name}")
                break
            except Exception:
                continue
    say(f"workday guesses: {out}")
    return out


# --------------------------------------------------------------------------- the check

def check(r, companies=None, website="", log=None):
    """Look for this job on the company's own board. Returns a dict:
       {"status": "confirmed"|"not_listed"|"unknown"|"error", "board": "Greenhouse", "board_url": ...,
        "url": ..., "apply_url": ..., "found_title": ..., "note": ...}"""
    say = log or (lambda *a: None)
    title, comp = _get(r, "title") or "", _get(r, "company") or ""
    links = [x for x in (_get(r, "orig_apply_url"), _get(r, "orig_url"), _get(r, "apply_url"), _get(r, "url")) if x]
    candidates, errors, tried = [], [], []

    def add(ats, board, why):
        if (ats, board) not in [(a, b) for a, b, _ in candidates]:
            candidates.append((ats, board, why))

    # 1. The listing's own links: often an apply link straight to the company's board, or a page that has one.
    for ats, b in boards_in(" ".join(links) + " " + (_get(r, "description") or "")):
        add(ats, b, "link")
    for u in links[:2]:
        if not BOARD_HOSTS.search(u) and boards_in(u):
            continue
        try:
            final, text = fetch_text(u)
            for ats, b in boards_in(final + " " + text):
                add(ats, b, "link")
        except Exception as e:
            say(f"listing page: {e}")
    # 2. Boards Job Hunter already searches (companies.json) under this company's name.
    ck = _key(comp)
    for ats in ("greenhouse", "lever", "ashby"):
        for b in (companies or {}).get(ats, []):
            if _key(b) == ck:
                add(ats, b, "known")
    for w in (companies or {}).get("workday", []):
        if _key(w.get("name")) == ck:
            for ats, b in boards_in(w.get("url", "")):
                add(ats, b, "known")
    seen_only = other_sites(" ".join(links) + " " + (_get(r, "description") or ""))

    def search(batch):
        """Search each board in this batch for the title. Returns a 'confirmed' answer or None."""
        for ats, board, why in batch:
            try:
                jobs = LISTERS[ats](board, title)
            except NoBoard:
                continue
            except Exception as e:
                errors.append(f"{ATS_NAMES[ats]}: {str(e)[:60]}")
                continue
            if why == "guess" and not jobs:
                continue                 # an empty board under a guessed name tells us nothing
            tried.append((ats, board, why, len(jobs)))
            hit = next((j for j in jobs if j[0] and same_title(title, j[0])), None)
            if hit:
                return {"status": "confirmed", "board": ATS_NAMES[ats], "board_url": _board_url(ats, board),
                        "url": hit[1], "apply_url": hit[2] or hit[1], "found_title": hit[0],
                        "note": f"Found as \"{hit[0]}\" on {comp}'s {ATS_NAMES[ats]} job board."}
        return None

    def real():
        return [t for t in tried if t[2] != "guess"]

    found = search(candidates)
    # 3. The careers pages on the company's website. `website` may be a function, so the site is only looked up
    #    when it's needed; without one, www.<company>.com is tried.
    if not found and not real():
        if callable(website):
            try:
                website = website() or ""
            except Exception as e:
                say(f"website lookup: {e}")
                website = ""
        site_boards = []
        for site in [w for w in (website, guess_website(comp)) if w][:2]:
            pages = careers_pages(site, say)
            text = " ".join(u + " " + t for u, t in pages)
            site_boards = [(a, b, "website") for a, b in boards_in(text)]
            seen_only += [x for x in other_sites(text) if x not in seen_only]
            if pages:
                break                   # the site answered; don't try a guessed domain too
        found = search(site_boards)
    # 4. Board names that are just the company name: Greenhouse, Lever and Ashby, then Workday sites, which most
    #    large companies use. Only used when nothing better was found, and a miss here never counts against the job.
    if not found and not real():
        found = search([(ats, s_, "guess") for s_ in slug_guesses(comp) for ats in ("greenhouse", "lever", "ashby")])
        if not found:
            found = search([("workday", b, "guess") for b in find_workday(comp, say)])
    if found:
        return found
    if real():
        ats, board, _, n = real()[0]
        return {"status": "not_listed", "board": ATS_NAMES[ats], "board_url": _board_url(ats, board),
                "note": f"{comp}'s {ATS_NAMES[ats]} job board lists {n} job{'s' if n != 1 else ''}, but not this one."
                if ats not in ("workday", "smartrecruiters", "icims", "jobvite") else
                f"Searched {comp}'s {ATS_NAMES[ats]} job board for this title and it isn't there."}
    if seen_only:
        name, url = seen_only[0]
        return {"status": "unknown", "board": name, "board_url": url,
                "note": f"{comp} lists its jobs on {name}, which Job Hunter can't search. Open their job board to look for it."}
    if tried:
        # Only a guessed board name answered. It may belong to another company with the same name, so it's
        # shown as a lead, not counted against the job.
        ats, board, _, n = tried[0]
        return {"status": "unknown", "board": ATS_NAMES[ats], "board_url": _board_url(ats, board),
                "note": f"A {ATS_NAMES[ats]} board named \"{board.split('|')[0]}\" doesn't list this job, but it may not be {comp}'s."}
    if errors:
        return {"status": "error", "note": "Couldn't reach the job boards right now (" + "; ".join(errors[:2]) + ")."}
    return {"status": "unknown", "note": f"Couldn't find {comp}'s own job board. Check their website's careers page."}


def save(con, job_id, res, now=None):
    """Store the answer. On 'confirmed' the job's links switch to the company's, keeping the board's links."""
    now = now or dt.datetime.now(dt.timezone.utc).isoformat()
    info = json.dumps({k: res.get(k) for k in ("board", "board_url", "found_title", "note")})
    if res["status"] == "confirmed":
        con.execute("UPDATE jobs SET orig_url=COALESCE(orig_url, url), orig_apply_url=COALESCE(orig_apply_url, apply_url) "
                    "WHERE id=?", (job_id,))
        con.execute("UPDATE jobs SET url=?, apply_url=? WHERE id=?", (res["url"], res["apply_url"], job_id))
    con.execute("UPDATE jobs SET verify_status=?, verify_board=?, verify_checked=? WHERE id=?",
                (res["status"], info, now, job_id))
    con.commit()


def use_board_link(con, job_id, boards=()):
    """Undo: go back to the link the job board gave (not for boards whose links you turned off)."""
    r = con.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if r and held_board(r, boards):
        return
    con.execute("UPDATE jobs SET url=COALESCE(orig_url, url), apply_url=COALESCE(orig_apply_url, apply_url), "
                "orig_url=NULL, orig_apply_url=NULL, verify_status='kept_board' WHERE id=?", (job_id,))
    con.commit()


def check_and_save(con, r):
    """Look for the job on the company's own board and save the answer. Uses companies.json and, for the
    company's website, the cached company info (or Wikidata)."""
    from . import company, config
    from .store import company_key

    def website():
        info = company.cached(con, company_key(r["company"])) or {}
        if "website" in info:
            return info.get("website") or ""
        return company.wikidata(r["company"]).get("website", "")
    try:
        comps = config.load_companies()
    except (OSError, ValueError):
        comps = {}
    try:
        res = check(r, comps, website)
    except Exception as e:
        res = {"status": "error", "note": f"The check stopped: {str(e)[:80]}"}
    save(con, r["id"], res)
    return res


def check_company_only(con, boards, limit=40, progress=None):
    """After a search: find the company's own posting for New and Saved jobs from boards whose links you turned
    off, so their Open listing and Pre-fill are ready. Returns (found, checked)."""
    if not boards:
        return 0, 0
    rows = [r for r in con.execute("SELECT * FROM jobs WHERE status IN ('new','saved') ORDER BY first_seen DESC")
            if company_only(r, boards) and due(r)][:limit]
    found = 0
    for i, r in enumerate(rows, 1):
        if progress:
            progress(i, len(rows))
        if check_and_save(con, r).get("status") == "confirmed":
            found += 1
    return found, len(rows)


def info_of(r):
    try:
        return json.loads(_get(r, "verify_board") or "{}")
    except ValueError:
        return {}


# --------------------------------------------------------------------------- display

def pill(r):
    st = _get(r, "verify_status")
    if st == "confirmed":
        return ('<span class="pill vok" title="The same job is on the company\'s own job board. Open listing and '
                'Pre-fill use the company\'s link.">✓ Company site</span>')
    if st == "not_listed":
        return ('<span class="pill vno" title="The company\'s own job board doesn\'t list this job. It may have closed, '
                'or never been real.">Not on company site</span>')
    return ""


def body(r):
    esc = html.escape
    st, info = _get(r, "verify_status"), info_of(r)
    when = (_get(r, "verify_checked") or "")[:10]
    board = (f" <a href='{esc(info['board_url'])}' target='_blank' rel='noopener'>Open their job board</a>"
             if info.get("board_url") else "")
    orig = _get(r, "orig_url")
    if st == "confirmed":
        return (f"<p style='margin:6px 0'><b class='vok'>✓ Confirmed on the company's site.</b> {esc(info.get('note') or '')} "
                f"<span class='mute'>Checked {esc(when)}.</span></p><p class='mute' style='margin:4px 0'>Open listing and "
                f"Pre-fill now use the company's own link."
                + (f" Originally found on <a href='{esc(orig)}' target='_blank' rel='noopener'>{esc(urllib.parse.urlparse(orig).netloc)}</a>." if orig else "")
                + board + "</p>")
    if st == "not_listed":
        return (f"<p style='margin:6px 0'><b class='vno'>Not on the company's site.</b> {esc(info.get('note') or '')} "
                f"<span class='mute'>Checked {esc(when)}.</span></p><p class='mute' style='margin:4px 0'>The posting may "
                f"have closed or been filled, or it may never have been a real opening. This adds to the ghost job risk."
                f"{board}</p>")
    if st == "unknown":
        return (f"<p style='margin:6px 0'>{esc(info.get('note') or '')} <span class='mute'>Checked {esc(when)}.</span></p>"
                f"<p class='mute' style='margin:4px 0'>Nothing was changed.{board}</p>")
    if st == "kept_board":
        return "<p class='mute' style='margin:6px 0'>Using the job board's link, as you chose.</p>"
    if st == "error":
        return f"<p class='mute' style='margin:6px 0'>{esc(info.get('note') or 'The check did not finish.')} Try again later.</p>"
    return "<p class='mute' style='margin:6px 0'>Not checked yet.</p>"


def company_only_note(r, boards):
    """What a job from a board whose links you turned off shows instead of Open listing and Pre-fill until the
    company's link is found."""
    esc = html.escape
    st = _get(r, "verify_status")
    name = BOARD_NAMES.get(held_board(r, boards), "This board's")
    if not st or st == "error":
        lead = "Looking for this job on the company's own site. Open listing and Pre-fill appear once it's found."
    else:
        lead = (f"This job wasn't found on the company's own site, so there's no link to open. {name} links are turned "
                f"off in My profile.")
    return (f"<p class='mute company-only' style='margin:6px 0'>{lead} "
            f"<a href='{esc(search_link(r))}' target='_blank' rel='noopener'>Search the web for the company's posting</a></p>")


def card(r, boards=()):
    """Job page box. Opening the page starts the check when one is due."""
    if not needs_check(r):
        return ""
    esc = html.escape
    jid = esc(_get(r, "id") or "")
    st = _get(r, "verify_status")
    hold = bool(held_board(r, boards))
    undo = (f"<form method='post' action='/verify/board' style='display:inline'><input type='hidden' name='id' value='{jid}'>"
            f"<button>Use the job board's link instead</button></form>") if st == "confirmed" and not hold else ""
    return (f"<div class='card' id='verify'><b>On the company's own site?</b><div id='vbox'>{body(r)}"
            f"{company_only_note(r, boards) if company_only(r, boards) else ''}</div>"
            f"<div class='btns'><button type='button' id='vbtn' data-id='{jid}' data-auto='{'1' if due(r) else ''}'>"
            f"{'Check again' if st else 'Check now'}</button>{undo}</div></div>" + JS)


JS = """<script>(function(){var b=document.getElementById('vbtn');if(!b)return;
function go(){var box=document.getElementById('vbox');b.disabled=true;var t=b.textContent;
b.textContent='Checking the company\\u2019s site...';fetch('/verify',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},
body:'id='+encodeURIComponent(b.dataset.id)}).then(function(r){if(!r.ok)throw new Error(r.status);return r.text();})
.then(function(h){box.innerHTML=h;b.textContent='Check again';if(/data-changed/.test(h))setTimeout(function(){location.reload();},1500);})
.catch(function(){b.textContent=t;box.insertAdjacentHTML('beforeend',"<p class='mute'>The check didn't work. Check your internet connection and try again.</p>");})
.finally(function(){b.disabled=false;});}
b.addEventListener('click',go);if(b.dataset.auto)go();})();</script>"""

CSS = """.pill.vok,b.vok{color:var(--acc);border-color:var(--acc)}.pill.vno,b.vno{color:var(--rej);border-color:var(--rej)}
.pill.vok,.pill.vno{font-weight:600}
"""
