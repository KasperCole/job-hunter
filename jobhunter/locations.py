"""Remote / hybrid / on-site detection and "is this job near me?" matching.

No geocoding service is used. A job counts as local when its location names your city, a city
in your metro area (table below), or, for small towns, your state. Add your metro to METROS
if it's missing and send a pull request.
"""
import re

from .resume import US_STATES

METROS = {
    "new york": ["new york", "nyc", "manhattan", "brooklyn", "queens", "bronx", "staten island",
                 "long island city", "jersey city", "hoboken", "newark", "white plains", "yonkers",
                 "stamford", "long island", "westchester", "secaucus", "edison", "princeton", "garden city",
                 "melville", "harrison", "rye brook", "fort lee", "paramus", "morristown"],
    "los angeles": ["los angeles", "santa monica", "culver city", "pasadena", "burbank", "glendale",
                    "long beach", "irvine", "torrance", "el segundo", "playa vista", "west hollywood",
                    "beverly hills", "santa ana", "costa mesa", "anaheim"],
    "san francisco": ["san francisco", "oakland", "berkeley", "san jose", "palo alto", "mountain view",
                      "sunnyvale", "menlo park", "redwood city", "san mateo", "santa clara", "cupertino",
                      "fremont", "emeryville", "south san francisco", "bay area"],
    "chicago": ["chicago", "evanston", "oak brook", "schaumburg", "naperville", "deerfield", "northbrook"],
    "boston": ["boston", "cambridge", "somerville", "waltham", "burlington", "woburn", "quincy", "newton",
               "lexington", "needham"],
    "washington": ["washington", "washington dc", "d.c.", "arlington", "alexandria", "reston", "mclean",
                   "tysons", "herndon", "bethesda", "rockville", "silver spring", "fairfax", "chantilly"],
    "seattle": ["seattle", "bellevue", "redmond", "kirkland", "tacoma", "bothell", "everett"],
    "austin": ["austin", "round rock", "cedar park", "georgetown"],
    "dallas": ["dallas", "fort worth", "plano", "irving", "frisco", "arlington", "richardson", "addison"],
    "houston": ["houston", "the woodlands", "sugar land", "katy", "pasadena"],
    "atlanta": ["atlanta", "alpharetta", "marietta", "sandy springs", "duluth", "norcross"],
    "miami": ["miami", "fort lauderdale", "boca raton", "west palm beach", "coral gables", "doral"],
    "denver": ["denver", "boulder", "aurora", "englewood", "lakewood", "broomfield", "louisville"],
    "philadelphia": ["philadelphia", "king of prussia", "conshohocken", "wilmington", "camden",
                     "cherry hill", "malvern"],
    "phoenix": ["phoenix", "scottsdale", "tempe", "chandler", "mesa", "gilbert"],
    "minneapolis": ["minneapolis", "st. paul", "saint paul", "bloomington", "eden prairie"],
    "san diego": ["san diego", "carlsbad", "la jolla", "del mar"],
    "portland": ["portland", "beaverton", "hillsboro", "vancouver, wa"],
    "detroit": ["detroit", "ann arbor", "troy", "southfield", "dearborn"],
    "raleigh": ["raleigh", "durham", "chapel hill", "cary", "research triangle", "morrisville"],
    "charlotte": ["charlotte"], "nashville": ["nashville", "franklin", "brentwood"],
    "salt lake city": ["salt lake city", "lehi", "provo", "draper", "south jordan", "sandy"],
    "pittsburgh": ["pittsburgh"], "columbus": ["columbus"], "st. louis": ["st. louis", "saint louis", "clayton"],
    "baltimore": ["baltimore", "columbia, md", "towson"], "tampa": ["tampa", "st. petersburg", "clearwater"],
    "orlando": ["orlando", "lake mary"], "las vegas": ["las vegas", "henderson"],
    "kansas city": ["kansas city", "overland park"], "indianapolis": ["indianapolis", "carmel"],
    "cincinnati": ["cincinnati"], "cleveland": ["cleveland"], "sacramento": ["sacramento", "roseville"],
    # Canada
    "toronto": ["toronto", "gta", "greater toronto area", "mississauga", "brampton", "markham", "vaughan",
                "richmond hill", "oakville", "north york", "scarborough", "etobicoke", "pickering", "ajax"],
    "vancouver": ["vancouver", "burnaby", "surrey", "richmond", "coquitlam", "north vancouver", "new westminster"],
    "montreal": ["montreal", "montréal", "laval", "longueuil", "brossard"],
    "calgary": ["calgary", "airdrie"], "edmonton": ["edmonton", "st. albert", "sherwood park"],
    "ottawa": ["ottawa", "gatineau", "kanata", "nepean"], "winnipeg": ["winnipeg"],
    "waterloo region": ["waterloo", "kitchener", "cambridge"], "quebec city": ["quebec city", "québec", "lévis"],
    "halifax": ["halifax", "dartmouth"], "victoria": ["victoria", "saanich", "langford"],
    "hamilton": ["hamilton", "burlington"], "saskatoon": ["saskatoon"], "regina": ["regina"],
}

# Canadian provinces and territories. Their two-letter codes don't clash with US state codes, except that
# "CA" can mean California or Canada: "Toronto, ON, CA" is Canada because it names a province first.
CA_PROVINCES = {
    "AB": "Alberta", "BC": "British Columbia", "MB": "Manitoba", "NB": "New Brunswick",
    "NL": "Newfoundland and Labrador", "NS": "Nova Scotia", "NT": "Northwest Territories", "NU": "Nunavut",
    "ON": "Ontario", "PE": "Prince Edward Island", "QC": "Quebec", "SK": "Saskatchewan", "YT": "Yukon",
}
CANADA_PLACE = re.compile(r"\b(canada|canadian|" + "|".join(n.lower() for n in CA_PROVINCES.values()) + r"|québec|"
                          r"newfoundland|toronto|mississauga|brampton|vancouver|burnaby|montreal|montréal|calgary|"
                          r"edmonton|ottawa|winnipeg|gatineau|kitchener|saskatoon|halifax)\b|"
                          r"(?:,|\b-)\s*(?:" + "|".join(CA_PROVINCES) + r")\b(?!-)", re.I)

REMOTE_WORDS = re.compile(r"\b(remote|work from home|wfh|anywhere|distributed|telecommute|virtual)\b", re.I)
HYBRID_WORDS = re.compile(r"\bhybrid\b|\b(\d|one|two|three|four)\s*(?:\(\d\)\s*)?days?\s*(?:a|per|each)\s*week\s*"
                          r"(?:in|at)\s*(?:the|our)?\s*(?:office|hq|headquarters)|in[- ]office\s+\d\s*days|"
                          r"\b(\d|two|three)\s*days\s*(?:in[- ]office|on[- ]?site)", re.I)
FULLY_REMOTE = re.compile(r"\b(fully|100%|completely|entirely)\s*remote\b|\bremote[- ]first\b|"
                          r"\bthis (is a|role is|position is)\s*(fully\s*)?remote\b|\bwork from anywhere\b", re.I)

COUNTRY_ALIASES = {
    "US": ["us", "usa", "u.s.", "u.s.a.", "united states", "america", "americas", "north america", "us-only",
           "us only"] + [s.lower() for s in US_STATES.values()],
    "CA": ["canada", "canadian", "north america", "americas"] + [n.lower() for n in CA_PROVINCES.values()],
    "GB": ["uk", "united kingdom", "england", "scotland", "wales", "britain", "emea", "europe"],
    "AU": ["australia", "apac"], "IN": ["india", "apac"], "DE": ["germany", "europe", "emea", "dach"],
}
WORLDWIDE = re.compile(r"\b(anywhere|worldwide|global|globally|international|any location)\b", re.I)
# Countries and regions outside the US, plus big non-US cities and their time zones. A job naming one of
# these (and not your own country) isn't open to you, even when it's labelled "Remote".
FOREIGN_COUNTRIES = (r"uk|united kingdom|england|scotland|wales|europe|eu|emea|apac|asia|india|germany|france|spain|"
                     r"poland|netherlands|ireland|portugal|brazil|mexico|latam|latin america|argentina|"
                     r"colombia|philippines|australia|new zealand|japan|singapore|south africa|nigeria|"
                     r"kenya|israel|romania|ukraine|turkey|italy|sweden|denmark|norway|finland|"
                     r"switzerland|austria|belgium|czech republic|czechia|czech|hungary|pakistan|vietnam|indonesia|"
                     r"malaysia|egypt|uae|united arab emirates|saudi arabia|saudi|china|hong kong|taiwan|south korea|"
                     r"korea|thailand|bangladesh|sri lanka|chile|peru|uruguay|costa rica|guatemala|greece|estonia|"
                     r"lithuania|latvia|serbia|croatia|bulgaria|slovakia|slovenia|morocco|ghana|canada")
FOREIGN = re.compile(r"\b(" + FOREIGN_COUNTRIES + r"|canada only|cet|cest|gmt|bst|ist|aest|sgt|"
                     r"ontario|toronto|vancouver|british columbia|quebec|montreal|alberta|calgary|ottawa|edmonton|manitoba|"
                     r"saskatchewan|nova scotia|new brunswick|newfoundland|mississauga|brampton|gatineau|"
                     r"winnipeg|london|berlin|munich|hamburg|frankfurt|dublin|cork|amsterdam|paris|madrid|barcelona|"
                     r"lisbon|porto|warsaw|krakow|kraków|wroclaw|wrocław|bucharest|kyiv|kiev|prague|budapest|vienna|"
                     r"zurich|geneva|brussels|milan|rome|stockholm|copenhagen|oslo|helsinki|athens|tallinn|edinburgh|"
                     r"manchester|belfast|bangalore|bengaluru|hyderabad|mumbai|pune|chennai|delhi|new delhi|gurgaon|"
                     r"gurugram|noida|kolkata|ahmedabad|kochi|manila|cebu|sao paulo|são paulo|buenos aires|bogota|"
                     r"bogotá|medellin|medellín|mexico city|guadalajara|monterrey|santiago|tel aviv|cairo|lagos|"
                     r"nairobi|cape town|johannesburg|sydney|melbourne|tokyo|seoul|beijing|shanghai|shenzhen|taipei|"
                     r"bangkok|ho chi minh|hanoi|kuala lumpur|jakarta|karachi|lahore|islamabad|dhaka|colombo|dubai|"
                     r"abu dhabi|riyadh)\b", re.I)
# "Paris, TX": a US place even when the city shares a name with a foreign one.
US_PLACE = re.compile(r",\s*(?:" + "|".join(US_STATES) + r")\b")
# A posting that says you must live in a given country ("Candidates must be based in India").
MUST_LIVE = re.compile(r"(?i)\b(?:must|should|need to|needs to|required to|will need to)\s+(?:be\s+)?(?:based|located|"
                       r"reside|residing|live|living|be resident)\s+(?:in|within)\s+(?:the\s+)?(" + FOREIGN_COUNTRIES
                       + r"|united states|usa|us|u\.s\.)\b")


def workplace(location, description="", hint=None):
    """Return 'remote', 'hybrid' or 'onsite'. `hint` is a structured value from the job board if it
    has one (Lever/Ashby workplaceType, a remote-only board, etc.)."""
    h = (hint or "").lower().replace("-", "").replace("_", "").replace(" ", "")
    if h in ("remote", "hybrid", "onsite"):
        return h
    loc = location or ""
    desc = (description or "")[:6000]
    if re.search(r"\bhybrid\b", loc, re.I):
        return "hybrid"
    if REMOTE_WORDS.search(loc):
        return "hybrid" if HYBRID_WORDS.search(desc) and not FULLY_REMOTE.search(desc) else "remote"
    if HYBRID_WORDS.search(desc):
        return "hybrid"
    if FULLY_REMOTE.search(desc) or not loc.strip() and REMOTE_WORDS.search(desc[:400]):
        return "remote"
    return "onsite"


_US_NOT_CA = re.compile(r",\s*(?:" + "|".join(c for c in US_STATES if c != "CA") + r")\b")


def is_canadian(text):
    """Does a location name a place in Canada? ("Toronto, ON", "Remote - Canada", "Calgary, AB, CA")"""
    t = text or ""
    if re.search(r"(?i)\b(united states|usa|u\.s\.)\b", t) and not re.search(r"(?i)\bcanada\b", t):
        return False
    if _US_NOT_CA.search(t) and not re.search(r"(?i)\bcanada\b", t):
        return False        # "Vancouver, WA"
    if re.search(r"(?i)\bontario,\s*ca\b", t) and not re.search(r"(?i)\bcanada\b|,\s*on\b", t):
        return False        # Ontario, California
    return bool(CANADA_PLACE.search(t))


def region_of(text):
    """Province codes for a Canadian place, US state codes otherwise."""
    if is_canadian(text):
        return {code for code, name in CA_PROVINCES.items()
                if re.search(r"(?:,|\b-)\s*" + code + r"\b", text or "") or re.search(r"(?i)\b" + name + r"\b", text or "")}
    return _state_of(text)


def _state_of(text):
    """US state codes named in text ('Austin, TX' or 'Texas')."""
    found = set()
    for code, name in US_STATES.items():
        if re.search(r"(?:,\s*|\b)" + code + r"\b", text) or re.search(r"\b" + re.escape(name) + r"\b", text, re.I):
            found.add(code)
    return found


def metro_for(city):
    c = (city or "").lower().strip()
    for metro, cities in METROS.items():
        if c == metro or c in cities:
            return metro
    return None


# States each metro area reaches into. A place name only counts as local when the location doesn't name
# some other state: "Brooklyn, OH" isn't New York City and "Arlington, TX" isn't Washington.
METRO_STATES = {
    "new york": {"NY", "NJ", "CT"}, "washington": {"DC", "VA", "MD"}, "philadelphia": {"PA", "NJ", "DE"},
    "portland": {"OR", "WA"}, "kansas city": {"MO", "KS"}, "cincinnati": {"OH", "KY", "IN"},
    "st. louis": {"MO", "IL"}, "boston": {"MA", "NH"}, "chicago": {"IL", "IN"}, "charlotte": {"NC", "SC"},
    "toronto": {"ON"}, "vancouver": {"BC"}, "montreal": {"QC"}, "calgary": {"AB"}, "edmonton": {"AB"},
    "ottawa": {"ON", "QC"}, "winnipeg": {"MB"}, "waterloo region": {"ON"}, "quebec city": {"QC"},
    "halifax": {"NS"}, "victoria": {"BC"}, "hamilton": {"ON"}, "saskatoon": {"SK"}, "regina": {"SK"},
}


def is_local(job_location, user_city, user_state="", strict=False):
    """True when the job's location is in the user's city / metro area (or state for small towns)."""
    loc = (job_location or "").lower()
    city = (user_city or "").lower().split(",")[0].strip()
    if not loc or not city:
        return False
    metro = metro_for(city)
    names = METROS.get(metro, [city]) if metro else [city]
    allowed = set(METRO_STATES.get(metro, set())) | ({user_state.upper()} if user_state else set())
    for part in re.split(r"[;|/\n]|\s{2,}", job_location or ""):
        low = part.lower()
        named = region_of(part) if allowed else set()
        if named and not named & allowed:
            continue
        for n in names:
            for m in re.finditer(r"\b" + re.escape(n) + r"\b", low):
                # "Albany, New York" names the state, not the city: skip a match that follows a comma.
                if n in ("new york", "washington") and re.search(r",\s*$", low[:m.start()]):
                    continue
                return True
    if not strict and not metro and user_state and user_state.upper() in region_of(job_location or ""):
        return True
    return False


# A currency tag in the title, as in "Customer Success Manager - West (CAD)", marks a posting in that country.
FOREIGN_PAY = re.compile(r"(?i)[(\[](cad|ca\$|gbp|eur|aud|nzd|inr|mxn|brl|usd)[)\]]")
HOME_CURRENCY = {"US": "usd", "CA": "cad", "GB": "gbp", "AU": "aud", "IN": "inr", "DE": "eur"}


def _names_country(text, aliases):
    low = (text or "").lower()
    return any(re.search(r"(?<![a-z])" + re.escape(a) + r"(?![a-z])", low) for a in aliases)


def countries_of(country):
    """["US"], ["CA"] or ["US", "CA"] from the profile's remote_country ("US", "CA", "US,CA")."""
    if isinstance(country, (list, tuple)):
        parts = country
    else:
        parts = str(country or "US").split(",")
    return [c.strip().upper() for c in parts if c.strip()] or ["US"]


def remote_ok_for(location, country="US", title="", description=""):
    """Is a remote job open to someone living in `country` ("US", "CA", or "US,CA" for either)? Checks the
    location, a country or city named in the title ("Support Engineer - India (IST hours)"), and a "must be
    based in <country>" line in the description."""
    return any(_remote_ok_one(location, c, title, description) for c in countries_of(country))


def _home_place(text, country, aliases):
    text = text or ""
    if country == "US":
        if is_canadian(text):
            return _names_country(text, ["us", "usa", "u.s.", "united states"])
        return _names_country(text, aliases) or bool(US_PLACE.search(text))
    if country == "CA":
        return is_canadian(text) or _names_country(text, aliases)
    return _names_country(text, aliases)


def _remote_ok_one(location, country, title, description):
    aliases = COUNTRY_ALIASES.get(country, [country.lower()])
    home_place = lambda text: _home_place(text, country, aliases)
    t = title or ""
    if (FOREIGN.search(t) or (country != "US" and (US_PLACE.search(t) or _names_country(t, ["usa", "united states", "us only", "us-only", "u.s."]))
                              and not is_canadian(t))) and not (home_place(t) or WORLDWIDE.search(t)):
        return False
    pay = FOREIGN_PAY.search(t)
    if pay and HOME_CURRENCY.get(country) != pay.group(1).lower().replace("ca$", "cad"):
        return False        # "Customer Success Manager - West (CAD)": paid in another country's currency
    m = MUST_LIVE.search((description or "")[:6000])
    if m and not home_place(m.group(1)) and not home_place(f"{location or ''} {t}"):
        return False
    loc = (location or "").strip()
    if not loc or WORLDWIDE.search(loc):
        return True
    if home_place(loc):
        return True
    if country == "US" and _state_of(loc) and not is_canadian(loc):
        return True
    if FOREIGN.search(loc.lower()):
        return False
    if country != "US" and (_state_of(loc) or _names_country(loc, COUNTRY_ALIASES["US"][:6])):
        return False      # a US-only job, and you're looking in another country
    return True       # just "Remote" with no country: assume open


def user_location_label(profile):
    s = profile.get("search", {})
    if s.get("location"):
        return s["location"]
    parts = [profile.get("city"), profile.get("state")]
    return ", ".join(p for p in parts if p)
