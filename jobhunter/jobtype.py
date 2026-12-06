"""Job type: full-time, part-time or contract.

Each job's type comes from the job board's own field where it has one (Remotive job_type, RemoteOK tags,
Himalayas employmentType, Jobicy jobType, Lever commitment, Ashby employmentType, Workday timeType, USAJOBS work
schedule, NYC Jobs full/part-time indicator), otherwise from the title and the start of the description.
"Job types" in My profile picks which types you see.

Part-time jobs have their own pay minimum, per hour, because part-time pay is usually listed by the hour and a
part-time job will rarely meet a full-time yearly target.
"""
import re

TYPES = [("full_time", "Full-time"), ("part_time", "Part-time"), ("contract", "Contract")]
LABEL = dict(TYPES)
DEFAULT = [k for k, _ in TYPES]  # every type, as before this setting existed
HOURS_A_YEAR = 2080

_PART = re.compile(r"(?i)\bpart[- ]?time\b|\bparttime\b|\bpt\b(?=\s*[-–(/)]|\s*$)|"
                   r"\b\d{1,2}\s*(?:-|to)\s*\d{1,2}\s*(?:hours|hrs)\s*(?:a|per|/)\s*week\b")
_CONTRACT = re.compile(r"(?i)\b(?:contract(?:or)?|contract[- ]to[- ]hire|freelance|temporary|temp\b|1099(?![- ]?(?:tax|form|reporting|filing|compliance|product|misc|nec|int|div|k)\b)|"
                       r"fixed[- ]term|seasonal)\b")
_FULL = re.compile(r"(?i)\bfull[- ]?time\b")


def normalize(raw):
    """A board's own job-type text ("Part Time", "PartTime", ["full-time"], "P") as one of TYPES, or None."""
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)):
        found = [normalize(x) for x in raw]
        for k in ("full_time", "part_time", "contract"):
            if k in found:
                return k
        return None
    t = re.sub(r"[^a-z]", "", str(raw).lower())
    if not t:
        return None
    if t in ("p", "pt") or t.startswith("parttime"):
        return "part_time"
    if t in ("f", "ft") or t.startswith("fulltime") or t in ("permanent", "regular"):
        return "full_time"
    if t.startswith(("contract", "freelance", "temporary", "temp", "seasonal", "fixedterm")):
        return "contract"
    return None


def from_tags(tags):
    """RemoteOK-style tag lists: 'part time' or 'contract' among them."""
    low = " ".join(str(t).lower() for t in tags or [])
    if "part time" in low or "part-time" in low or "parttime" in low:
        return "part_time"
    if "contract" in low or "freelance" in low:
        return "contract"
    return None


def _get(j, key):
    try:
        return j[key]
    except (KeyError, IndexError):
        return None


def detect(j):
    """The job type for a job dict or database row: the board's own field, else the title and description."""
    found = normalize(_get(j, "job_type"))
    if found:
        return found
    title = _get(j, "title") or ""
    if _PART.search(title):
        return "part_time"
    if _CONTRACT.search(title):
        return "contract"
    head = (_get(j, "description") or "")[:1500]
    if re.search(r"(?i)\b(?:this is a|this|a|is a|position is|role is|job type:?|employment type:?|schedule:?)\s*"
                 r"(?:\w+\s){0,2}part[- ]?time\b", head) and not _FULL.search(head):
        return "part_time"
    if re.search(r"(?i)\b(?:job type|employment type)\s*:?\s*(?:contract|temporary|freelance)", head):
        return "contract"
    return "full_time"


def chosen(profile):
    """The job types to show (every type when none is saved)."""
    v = (profile or {}).get("job_types")
    if not isinstance(v, list):
        return set(DEFAULT)
    return {x for x in v if x in LABEL} or set(DEFAULT)


def part_time_min_hourly(profile, yearly_floor):
    """Lowest hourly pay for part-time jobs: the saved setting, or your yearly minimum divided by 2,080 hours."""
    v = (profile or {}).get("part_time_min_hourly")
    if v not in (None, ""):
        try:
            return max(0.0, float(v))
        except (TypeError, ValueError):
            pass
    return round(yearly_floor / HOURS_A_YEAR) if yearly_floor else 0


def read_hourly(text):
    """The part-time minimum typed in My profile ("18", "$18.50"). None for blank; ValueError if it isn't an amount."""
    s = re.sub(r"[$,\s]", "", str(text or "")).lower().removesuffix("/hr").removesuffix("/h")
    if not s:
        return None
    if not re.fullmatch(r"\d+(\.\d+)?", s) or float(s) > 500:
        raise ValueError(f"“{text}” isn't an hourly amount. Type a number like 18 or 18.50.")
    return round(float(s), 2)


def pill(jt):
    if jt == "part_time":
        return '<span class="pill jtype" title="Part-time job">Part-time</span>'
    if jt == "contract":
        return '<span class="pill jtype" title="Contract, temporary or freelance job">Contract</span>'
    return ""


CSS = """.pill.jtype{color:var(--warn);border-color:var(--warn);font-weight:600}"""
