"""Where Job Hunter keeps its files, and the default settings for a new profile.

Everything personal (your resume, profile, job database, cover letters) lives in one data
folder, `my-data/` next to the app by default. That folder is listed in .gitignore, so it is
never committed or shared. Set JOBHUNTER_HOME (or pass --home) to keep it somewhere else,
for example one folder per person when several people share a computer.
"""
import json
import os

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(APP_DIR, "data")          # shipped defaults (company boards, skills)
UA = "JobHunter/2.0 (open-source personal job search tool)"

_home = None


def home():
    """The personal data folder. Created on first use."""
    global _home
    if _home is None:
        set_home(os.environ.get("JOBHUNTER_HOME") or os.path.join(APP_DIR, "my-data"))
    return _home


def set_home(path):
    global _home
    _home = os.path.abspath(os.path.expanduser(path))
    os.makedirs(os.path.join(_home, "resumes"), exist_ok=True)
    os.makedirs(os.path.join(_home, "letters"), exist_ok=True)


def path(*parts):
    return os.path.join(home(), *parts)


DEFAULT_PROFILE = {
    "first_name": "", "last_name": "", "email": "", "phone": "",
    "city": "", "state": "", "country": "United States", "postal_code": "",
    "linkedin": "", "github": "", "website": "", "current_company": "", "current_title": "",
    "years_experience": 0,
    "work_authorized": "",        # "yes" / "no" / "" (leave the question for you to answer)
    "needs_sponsorship": "",      # "yes" / "no" / ""
    "needs_h1b": False,           # I need H-1B visa sponsorship for US jobs (see workauth.py)
    "needs_lmia": False,          # I need an LMIA / Canadian work permit for jobs in Canada
    "sponsor_filter": "hide",     # jobs that say they won't sponsor: "hide" them or "flag" them with a tag
    "sponsors_only": False,       # show only jobs whose posting says it sponsors a visa / work permit
    "notice_period": "",
    "timezone": "",
    "resumes": [],                # [{"label": "Nursing", "file": "resumes/x.docx", "titles": ["Registered Nurse"]}]
                                  # "titles": the job titles this resume is used for (optional)
    "target_titles": [],          # plain job titles, e.g. "IT Support Specialist"
    "skills": [],                 # skills found on (or added to) your resume
    "achievements": [],           # resume lines with numbers, used by template cover letters
    "show_tips": True,            # hover tips and page tours (the "Show tips" box at the top of the app)
    "tour_seen": [],              # pages whose tour you've finished or skipped
    "setup": "done",              # "started" while a new user is going through the setup walkthrough
    "setup_step": 1,              # the walkthrough step to come back to if you leave part way
    "company_link_only": [],      # job boards whose own links to skip, e.g. ["himalayas"] (see verify.py)
    "job_types": ["full_time", "part_time", "contract"],   # which to show; see jobtype.py
    "part_time_min_hourly": "",   # lowest hourly pay for part-time jobs ("" = your yearly minimum / 2,080)
    "search": {
        "keywords": [],           # what to search job boards for (built from your titles)
        "workplace": ["remote", "hybrid", "onsite"],
        "location": "",           # e.g. "New York, NY" (used for hybrid and on-site jobs)
        "radius_miles": 30,       # used by Adzuna; other sources match your metro area
        "remote_country": "US",   # where to look: "US", "CA" (Canada) or "US,CA" (both); remote jobs must be open there
        "min_salary": 0,          # pay range from the slider, $0 to $300,000 a year (0 = any pay)
        "max_salary": 0,          # top of the pay range (0 = no maximum)
        "exclude_words": ["intern", "internship"],
        "max_age_days": 30,
        "min_match": 40,
        "gov_state": "",          # state for government jobs (state/city boards + federal jobs there), e.g. "NY"
    },
    "api_keys": {                 # optional extra job sources (free keys)
        "adzuna_app_id": "", "adzuna_app_key": "",
        "usajobs_email": "", "usajobs_key": "",
        "usajobs_enabled": False,   # USAJOBS search is off until you set it up (My profile > Set up USAJOBS)
        "themuse_key": "",
    },
}


PAY_MAX = 300000      # top of the pay range slider (USD a year)
PAY_STEP = 5000


def pay_target(p):
    """Your yearly pay target in USD, as set with the slider in My profile (0 = any pay).

    This is the one place the app reads your pay from: the search filter, the Match score and the
    salary that pre-fill types into applications all use it."""
    try:
        v = int(float((p or {}).get("search", {}).get("min_salary") or 0))
    except (TypeError, ValueError):
        return 0
    return max(0, min(PAY_MAX, v))


def pay_cap(p):
    """The top of your pay range in USD (0 = no maximum). Jobs whose lowest listed pay is above it are hidden."""
    try:
        v = int(float((p or {}).get("search", {}).get("max_salary") or 0))
    except (TypeError, ValueError):
        return 0
    return 0 if v <= 0 or v >= PAY_MAX else v


def salary_answer(p):
    """What pre-fill types when an application asks for your desired salary."""
    lo, hi = pay_target(p), pay_cap(p)
    if lo and hi:
        return f"${lo:,} - ${hi:,} (flexible)"
    if lo:
        return f"${lo:,}+ (flexible)"
    return f"Up to ${hi:,} (flexible)" if hi else ""


def _merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            out[k] = _merge(base[k], v)
        else:
            out[k] = v
    return out


# Pay is shown and compared in one currency: Canadian dollars when you search only Canada, US dollars
# otherwise. Listings in the other currency are converted at this rough rate ("cad_per_usd" in profile.json
# changes it).
CAD_PER_USD = 1.38
MONEY = "$"         # "$" or "CA$": set from the profile each time it's loaded, used wherever pay is shown


def currency(p):
    """'CAD' when the profile searches only Canada, else 'USD'."""
    c = str(((p or {}).get("search") or {}).get("remote_country") or "US").replace(" ", "").upper()
    return "CAD" if c == "CA" else "USD"


def convert_pay(amount, from_cur, p):
    """A yearly amount in from_cur ('USD'/'CAD') in the profile's currency."""
    if not amount:
        return amount
    to = currency(p)
    if (from_cur or "USD") == to:
        return amount
    rate = float((p or {}).get("cad_per_usd") or CAD_PER_USD)
    return round(amount * rate) if to == "CAD" else round(amount / rate)


def load_profile():
    p = path("profile.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        stored = json.load(f)
    global MONEY
    MONEY = "CA$" if currency(stored) == "CAD" else "$"
    keys = stored.get("api_keys") or {}
    if keys.get("usajobs_key") and "usajobs_enabled" not in keys:
        keys["usajobs_enabled"] = True      # set up before the on/off switch existed: keep it on
    return _merge(DEFAULT_PROFILE, stored)


def save_profile(profile):
    with open(path("profile.json"), "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=2, ensure_ascii=False)


def load_companies():
    """Company job boards to check: the shipped list plus my-data/companies.json if present."""
    with open(os.path.join(DATA_DIR, "companies.json"), encoding="utf-8") as f:
        comps = json.load(f)
    extra = path("companies.json")
    if os.path.exists(extra):
        with open(extra, encoding="utf-8") as f:
            for k, v in json.load(f).items():
                if isinstance(v, list) and k == "workday":
                    known = {w.get("url") for w in comps.get(k, []) if isinstance(w, dict)}
                    comps[k] = comps.get(k, []) + [w for w in v if isinstance(w, dict) and w.get("url") not in known]
                elif isinstance(v, list):
                    comps[k] = sorted(set(comps.get(k, [])) | set(v))
    return comps
