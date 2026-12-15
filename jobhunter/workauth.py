"""Work authorization: for people who need an H-1B visa (US jobs) or an LMIA / Canadian work permit (Canadian jobs).

Both boxes in My profile are off by default. When one is on, jobs in that country that say they won't sponsor
(or that only citizens or permanent residents may apply) are hidden, or tagged if you'd rather still see them,
and jobs that say they do sponsor get a tag. Pre-fill answers "Yes" to "Will you need sponsorship?" on jobs in
a country whose box is on.

A separate "Show only jobs that say they sponsor" switch (sponsors_only, off by default) narrows the job list to
postings that say they sponsor; jobs that say nothing about it are left out too. It only filters what's shown, so
turning it off brings every job back.

Everything here reads the posting's own words, so a job that doesn't mention sponsorship isn't tagged either way.
"""
import re

from .locations import is_canadian

# A bare "visa" also means the card network (and jobs at Visa Inc.), so "visa" only counts next to words
# about work permission: sponsor, work, H-1B, permit, status, transfer, immigration.
_VISA = r"(?:(?:work|employment|h-?1b|immigration|sponsorship)\s+visa|visa\s+(?:sponsorship|status|transfer|support|requirements?)|visas?)"
_SPONSOR = r"(?:sponsor(?:ship|ing|ed|s)?|" + _VISA + r")"
_NEG = r"(?:not|no|unable to|cannot|can't|can not|won't|will not|do not|don't|does not|doesn't|are not|is not|isn't|aren't|without)"

NO_SPONSOR = re.compile(
    r"\b" + _NEG + r"\b[^.;\n]{0,60}?\b(?:offer|provide|support|consider|sponsor|accept)\w*\b[^.;\n]{0,40}?" + _SPONSOR
    + r"|\b(?:not|un)\s*(?:able|eligible)\s+(?:to|for)\s+(?:offer\s+|provide\s+)?" + _SPONSOR
    + r"|\bwithout\s+(?:the\s+)?(?:need\s+(?:for|of)\s+)?(?:current\s+or\s+future\s+|any\s+|employer\s+|company\s+)?"
      r"(?:visa\s+)?sponsorship"
    + r"|\bno\s+(?:visa\s+|h-?1b\s+|work\s+permit\s+|immigration\s+)?sponsorship"
    + r"|\bsponsorship\s+(?:is\s+|will\s+)?(?:not|un)\s*(?:be\s+)?(?:available|provided|offered|possible)"
    + r"|\b(?:visa|h-?1b|immigration)\s+sponsorship\s+(?:is\s+)?not\b"
    + r"|\bnot\s+(?:currently\s+)?sponsoring\b",
    re.I)
SPONSORS = re.compile(
    r"\b(?:will|can|able to|happy to|glad to|open to|do|does|we)\s+(?:consider\s+)?(?:provide\s+|offer\s+)?sponsor"
    r"(?:ship|ing)?\b(?=[^.;\n]{0,30}\b(?:visas?|h-?1b|work permits?|immigration|candidates?|applicants?|employees?"
    r"|qualified|the right|eligible)\b)"
    r"|\b(?:visa|h-?1b|immigration)\s+sponsorship\s+(?:is\s+)?(?:available|provided|offered|possible|considered)"
    r"|\bsponsorship\s+(?:is\s+)?(?:available|provided|offered|possible)"
    r"|\b(?:offers?|provides?)\s+(?:visa\s+|h-?1b\s+)?sponsorship"
    r"|\bh-?1b\s+(?:transfers?|candidates|holders)\s+(?:are\s+)?(?:welcome|considered|accepted|encouraged)"
    r"|\bsponsorship\s+visa\b(?!\s+(?:is\s+)?not)",
    re.I)
US_ONLY = re.compile(
    r"\b(?:must|need to|required to)\s+be\s+(?:a\s+)?(?:u\.?s\.?|united states)\s+citizens?"
    r"|\b(?:u\.?s\.?|united states)\s+citizenship\s+(?:is\s+)?required"
    r"|\b(?:u\.?s\.?\s+)?citizens?\s+(?:or\s+green\s+card\s+holders?|and\s+permanent\s+residents?)\s+only"
    r"|\bonly\s+(?:u\.?s\.?\s+)?citizens\b"
    r"|\b(?:active|current)\s+(?:security\s+)?clearance\s+(?:is\s+)?required|\brequires?\s+(?:an?\s+)?(?:active\s+)?"
    r"(?:secret|top secret|ts/sci|security)\s+clearance"
    r"|\bgreen\s+card\s+(?:holders?\s+)?(?:is\s+)?required",
    re.I)
CA_ONLY = re.compile(
    r"\b(?:must|need to|required to)\s+be\s+(?:a\s+)?canadian\s+citizens?(?:\s+or\s+(?:a\s+)?permanent\s+residents?)?"
    r"|\bcanadian\s+citizens?\s+(?:or|and)\s+permanent\s+residents?\s+only"
    r"|\bonly\s+(?:canadian\s+)?citizens\s+(?:or|and)\s+permanent\s+residents"
    r"|\bcanadian\s+citizenship\s+(?:or\s+permanent\s+residen\w+\s+)?(?:is\s+)?required"
    r"|\bpermanent\s+residen(?:t|cy)\s+(?:status\s+)?(?:is\s+)?required"
    r"|\b(?:no|not|unable to|cannot|will not|won't)\s+(?:\w+\s+){0,4}lmia",
    re.I)
LMIA = re.compile(r"\blmia\b|labour market impact assessment|\bwork permits?\s+(?:support|sponsorship|provided|available)",
                  re.I)
_NO_LMIA = re.compile(r"\b(?:no|not|unable to|cannot|will not|won't|without)\s+(?:\w+\s+){0,4}(?:lmia|labour market impact)",
                      re.I)

LABELS = {"US": "H-1B visa", "CA": "LMIA / Canadian work permit"}


def job_country(location):
    return "CA" if is_canadian(location) else "US"


def needs(profile, country):
    """Does the person need sponsorship for jobs in this country (their H-1B or LMIA box)?"""
    key = {"US": "needs_h1b", "CA": "needs_lmia"}.get(country)
    return bool(key and (profile or {}).get(key))


def read(text, country):
    """'no' (won't sponsor / citizens or residents only), 'yes' (sponsors) or None (doesn't say)."""
    t = re.sub(r"\s+", " ", text or "")
    only = CA_ONLY if country == "CA" else US_ONLY
    if NO_SPONSOR.search(t) or only.search(t):
        return "no"
    if country == "CA" and LMIA.search(t) and not _NO_LMIA.search(t):
        return "yes"
    if SPONSORS.search(t):
        return "yes"
    return None


def _read_job(job):
    country = job_country(job.get("location") or "")
    return country, read(f"{job.get('title') or ''}. {job.get('description') or ''}", country)


def sponsors_only(profile):
    """Is the "Show only jobs that say they sponsor" switch on?"""
    return bool((profile or {}).get("sponsors_only"))


def verdict(job, profile):
    """(country, 'no'/'yes'/None) for a job, or (country, None) when that country's box and the switch are off."""
    country = job_country(job.get("location") or "")
    if not needs(profile, country) and not sponsors_only(profile):
        return country, None
    return _read_job(job)


def says_sponsors(job):
    """True when the posting says it sponsors a work visa or permit (whatever the profile says)."""
    return _read_job(job)[1] == "yes"


def keep_sponsoring(rows, profile):
    """(rows to show, how many were left out): every row when the switch is off, else only jobs that say they sponsor."""
    if not sponsors_only(profile):
        return rows, 0
    kept = [r for r in rows if says_sponsors(dict(r))]
    return kept, len(rows) - len(kept)


def hide(job, profile):
    """True when a job should be left out: it says no sponsorship, and you chose to hide those."""
    country = job_country(job.get("location") or "")
    if not needs(profile, country):
        return False
    return _read_job(job)[1] == "no" and (profile or {}).get("sponsor_filter", "hide") != "flag"


def tag(job, profile):
    """HTML for a small tag on a job card, or ''."""
    country, v = verdict(job, profile)
    if v == "yes":
        word = "LMIA / work permit support" if country == "CA" else "Sponsors visas"
        return f'<span class="pill sponsor-yes" title="The posting says it sponsors work visas or permits.">{word}</span>'
    if v == "no":
        word = "Citizens / PR only or no sponsorship" if country == "CA" else "No sponsorship"
        return (f'<span class="pill sponsor-no" title="The posting says it won\'t sponsor a {LABELS[country]}, or that only '
                f'citizens or permanent residents can apply.">{word}</span>')
    return ""


def sponsorship_answer(profile, location):
    """What pre-fill answers to "Will you now or in the future require sponsorship?" for a job."""
    if needs(profile, job_country(location)):
        return "Yes"
    return {"yes": "Yes", "no": "No"}.get(((profile or {}).get("needs_sponsorship") or "").lower(), "")


CSS = """.pill.sponsor-yes{color:var(--acc);border-color:var(--acc)}.pill.sponsor-no{color:var(--warn);border-color:var(--warn)}"""
