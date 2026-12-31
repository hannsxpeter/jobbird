"""Offline annual base pay estimates for local display only."""

from functools import lru_cache
from hashlib import sha256
from importlib import resources
import json
import re
import unicodedata


# Full titles, never a substring or a search synonym that changes occupation.
# Each entry gives the Canadian NOC and US SOC where a benchmark is available.
_ROLES = (
    ("10010", "11-3031", "finance manager|financial manager|financial controller|director of finance"),
    ("10011", "11-3121", "hr manager|human resources manager"),
    ("10022", "11-2021", "marketing manager|digital marketing manager|product marketing manager|marketing director"),
    ("11100", "13-2011", "accountant|staff accountant|public accountant|financial auditor"),
    ("11101", "13-2051", "financial analyst|investment analyst|finance analyst|fp&a analyst"),
    ("11201", "13-1111", "management consultant|business management consultant|management analyst"),
    ("12101", "13-1071", "recruiter|hr officer|recruitment officer|talent acquisition specialist"),
    ("12200", "43-3031", "bookkeeper|accounting technician"),
    ("13110", "43-6014", "administrative assistant|admin assistant"),
    ("20012", "11-3021", "it manager|information systems manager|software engineering manager|software development manager"),
    ("21211", "15-2051", "data scientist"),
    ("21220", "15-1212", "cybersecurity specialist|cybersecurity analyst|information security analyst|soc analyst"),
    ("21221", "15-1211", "business systems analyst|business analyst|it business analyst|servicenow business analyst|"
                         "servicenow business systems analyst|business analyst servicenow|business analyst (servicenow)"),
    ("21222", "15-1211", "systems analyst|system analyst|computer systems analyst|information systems analyst"),
    ("21222", "13-1082", "it project manager|information technology project manager"),
    ("21223", None, "database analyst|database administrator|data analyst|data administrator"),
    ("21231", "15-1252", "software engineer|software engineering lead|software development engineer|"
                         "software architect|backend engineer|"
                         "frontend engineer|full stack engineer|fullstack engineer|python engineer|java engineer"),
    ("21232", "15-1252", "software developer|software programmer|application developer|backend developer|"
                         "frontend developer|full stack developer|fullstack developer|python developer|java developer|"
                         "mobile developer|ios developer|android developer|servicenow developer"),
    ("21233", "15-1255", "web designer|digital interface designer"),
    ("21234", "15-1254", "web developer|web programmer"),
    ("22220", "15-1244", "network administrator|systems administrator|system administrator"),
    ("22221", "15-1232", "it support specialist|it support analyst|desktop support analyst|help desk technician|"
                         "desktop support technician|user support technician"),
    ("22222", "15-1253", "qa analyst|qa engineer|quality assurance engineer|software tester|software test engineer"),
    ("31301", "29-1141", "registered nurse|rn|staff nurse|icu nurse"),
    ("31302", "29-1171", "nurse practitioner"),
    ("32101", "29-2061", "licensed practical nurse|licensed vocational nurse|lpn|lvn"),
    ("52120", "27-1024", "graphic designer|brand designer|visual designer"),
    ("62200", "35-1011", "chef|sous chef|head chef|executive chef"),
    ("72106", "51-4121", "welder|welder fabricator|tig welder|mig welder"),
    ("72200", "47-2111", "electrician|construction electrician|residential electrician|commercial electrician"),
    ("72300", "47-2152", "plumber|plumbing technician"),
    ("72310", "47-2031", "carpenter|finish carpenter"),
    ("72402", "49-9021", "hvac technician|hvac mechanic|refrigeration mechanic"),
    ("73300", "53-3032", "transport truck driver|truck driver|long haul truck driver|tractor trailer driver"),
    (None, "11-2022", "sales manager|sales director|director of sales"),
    (None, "13-1082", "project manager|project management specialist"),
)
_CODES = {alias: (noc, soc) for noc, soc, names in _ROLES for alias in names.split("|")}
_CURRENCIES = "CAD USD EUR GBP AUD NZD CHF JPY INR CNY HKD SGD MXN BRL ZAR AED SEK NOK DKK PLN KRW".split()
_FIELDS = {"expected", "minimum", "currency", "years", "hours_per_week", "allow_below_minimum", "location", "market"}


def _label(value, limit=120):
    if type(value) is not str or not 1 <= len(value) <= limit or not value.isprintable() or value.strip() != value:
        raise ValueError
    return value


def _amount(value):
    if type(value) is not int or not 1 <= value <= 1_000_000_000:
        raise ValueError
    return value


def validate(profile):
    """Accept only explicit preferences and an optional role and location specific annual reference."""
    if type(profile) is not dict or not profile.keys() <= _FIELDS:
        raise ValueError
    result = profile.copy()
    if "location" in profile:
        _label(profile["location"], 240)
    if profile.keys() & {"currency", "expected", "minimum"} and profile.get("currency") not in _CURRENCIES:
        raise ValueError
    for key in ("expected", "minimum"):
        if key in profile:
            _amount(profile[key])
    if profile.get("expected", 10**9) < profile.get("minimum", 0):
        raise ValueError
    allow = profile.get("allow_below_minimum", False)
    if type(allow) is not bool or (allow and "minimum" not in profile):
        raise ValueError
    for key, low, high in (("years", 0, 80), ("hours_per_week", 1, 168)):
        value = profile.get(key, low)
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError
    if "market" in profile:
        m = profile["market"]
        if (type(m) is not dict or m.keys() != {"role", "location", "currency", "low", "median", "high", "source"}
                or m["currency"] not in _CURRENCIES
                or not _amount(m["low"]) <= _amount(m["median"]) <= _amount(m["high"])
                or not re.fullmatch(r"[\w .,'()/-]{1,80}", _label(m["source"]))
                or not re.search(r"\b(?:19|20)[0-9]{2}\b", m["source"])):
            raise ValueError
        _label(m["role"])
        _label(m["location"], 240)
        result["market"] = m.copy()
    return result


def load(path):
    if path is None:
        return {}
    from . import plans, receipts

    try:
        # Reuse the report reader's bounded regular-file and identity checks.
        data, _ = receipts._read(path, 128 * 1024)
        return validate(json.loads(data.decode("utf-8-sig"), object_pairs_hook=plans._unique))
    except (ValueError, OSError, RecursionError):
        raise ValueError("Check the local salary profile.") from None


@lru_cache(maxsize=1)
def _wages():
    # Pin the reviewed snapshot, including labels, geography and units. Only
    # public data is cached. A missing or edited file cannot supply a rate.
    with resources.files("jobhawk.examples").joinpath("wages.json").open("rb") as stream:
        raw = stream.read(65537).replace(b"\r\n", b"\n")
    if sha256(raw).hexdigest() != "8207a20105f6352f2935bb3f3415e43e24dfafd72b38240897086fe906f7aa69":
        raise ValueError
    return json.loads(raw)


_STATES = set(("alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|"
               "idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|"
               "minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|"
               "new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|"
               "south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|"
               "wisconsin|wyoming|district of columbia").split("|"))
_STATE_CODES = set(("al ak az ar ca co ct de fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm "
                    "ny nc nd oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy dc").split())
_US = {"us", "usa", "united states", "united states of america"}
# These Canadian abbreviations also identify countries or territories abroad.
_AMBIGUOUS_CA = {"ca", "nl", "nt", "nu", "pe", "sk", "yt"}
# A two-letter state alone can be a country or a foreign region. Recognize
# common city/state pairs instead of treating any trailing code as US.
_METRO_PAIRS = {
    (city, code) for code, cities in (
        ("ca", "san francisco|san jose|san diego|los angeles|oakland|irvine|palo alto|mountain view|"
               "sunnyvale|sacramento|san mateo|santa clara|san francisco bay area"),
        ("wa", "seattle|bellevue|tacoma|redmond|spokane|vancouver"), ("or", "portland"),
        ("ny", "new york|new york city|buffalo|brooklyn|albany"), ("nj", "newark|jersey city"),
        ("ma", "boston|cambridge"), ("il", "chicago"), ("pa", "philadelphia|pittsburgh"),
        ("tx", "austin|dallas|houston|san antonio|fort worth"), ("co", "denver|boulder"),
        ("fl", "miami|orlando|tampa|jacksonville"), ("ga", "atlanta|columbus|albany"), ("dc", "washington"),
        ("nc", "raleigh|durham|charlotte"), ("oh", "columbus|cleveland|cincinnati"), ("mi", "detroit"),
        ("in", "indianapolis"), ("mn", "minneapolis"), ("az", "phoenix"), ("nv", "las vegas"),
        ("tn", "nashville|memphis"), ("ut", "salt lake city"), ("wi", "madison|milwaukee"),
    ) for city in cities.split("|")
}
_METROS = {city for city, _ in _METRO_PAIRS}


def _geo(location, regions):
    """Consume the complete location. An unrecognized qualifier can change the country."""
    place = "".join(c for c in unicodedata.normalize("NFD", location.casefold()) if not unicodedata.combining(c))
    place = re.sub(r"\b(?:remote|hybrid|on[- ]site)\b", " ", place.replace(".", ""))
    place = " ".join(re.sub(r"[(),]", " ", place).split()).strip(" -/")
    if not place or place in _AMBIGUOUS_CA or not re.fullmatch(r"[a-z '-]+", place):
        return ()
    provinces = {word: key for key, (label, _) in regions.items() if len(key) == 2
                 for word in (key.lower(), label.lower()) if word != "ca"}
    cities = {key.lower(): key for key in regions if len(key) > 2}
    if place in _US:
        return ("US",)
    country = next((name for name in (*_US, "canada") if place.endswith(" " + name)), "")
    if country:
        place = place[:-len(country)].strip()
    if place in provinces or place in cities:
        if country in _US or (place in {"london", "victoria", "windsor", "hamilton"} and not country):
            return ()
        key = provinces.get(place) or cities[place]
        return tuple(dict.fromkeys((key, regions[key][1], "CA")))
    if place in _STATES or (country in _US and place in _STATE_CODES):
        return () if country == "canada" or (place == "georgia" and not country) else ("US",)
    if country in _US and place in _METROS:
        return ("US",)
    for area in sorted(provinces.keys() | _STATES | _STATE_CODES, key=len, reverse=True):
        if not place.endswith(" " + area):
            continue
        city = place[:-len(area)].strip()
        if (city, area) in _METRO_PAIRS or place == "new york new york":
            return () if country == "canada" else ("US",)
        if area in provinces and city in cities:
            key, province = cities[city], provinces[area]
            return (key, province, "CA") if country not in _US and regions[key][1] == province else ()
        if (city in provinces or city in _US or city in _STATES or not re.fullmatch(r"[a-z'-]+(?: [a-z'-]+){0,2}", city)
                or any(w in provinces or w in _STATE_CODES or w in _US for w in city.split())):
            return ()
        if area in provinces:
            if country in _US:
                return ()
            province = provinces[area]
            if city in _METROS or (not country and area in _AMBIGUOUS_CA):
                return ()
            return (None, province, "CA")
        if country == "canada" or (city in cities and place != "vancouver washington"):
            return ()
        if area in {"georgia", "ga"}:
            if city in _METROS:
                return ("US",) if (city, "ga") in _METRO_PAIRS else ()
            return ("US",) if country in _US else ()
        return ("US",) if country in _US or area in _STATES else ()
    return ()


def _market(title, role, place, profile):
    m = profile.get("market")
    if m and m["role"].casefold() == title.casefold() and m["location"].casefold() == place.casefold():
        return dict(currency=m["currency"], low=m["low"], median=m["median"], high=m["high"],
                    region=place, source="Local reference " + m["source"], fallback=False)
    if role not in _CODES:
        return None
    try:
        data = _wages()
    except (OSError, ImportError, ValueError, RecursionError):
        return None
    keys = _geo(place, data["regions"])
    noc, soc = _CODES[role]
    if keys == ("US",) and soc:
        name, low, median, high = data["us"][soc]
        return dict(low=low, median=median, high=high, code=soc, occupation=name, currency="USD",
                    region="United States (national)", source=data["source_us"], fallback=False)
    if not noc:
        return None
    name, rates = data["ca"][noc]
    for key in keys:
        if key in rates:
            hours = profile.get("hours_per_week", 40)
            low, median, high = [round(rate * hours * 52) for rate in rates[key]]
            return dict(low=low, median=median, high=high, code=noc, occupation=name, currency="CAD",
                        region=data["regions"][key][0], source=data["source_ca"], hours_per_week=hours,
                        hourly=rates[key].copy(), fallback=key != keys[0])
    return None


_BASE = re.compile(r"\bbase (?:salary|pay)\b", re.I)
_OTHER_PAY = re.compile(r"[$£€¥]|\b(?:" + "|".join(_CURRENCIES) +
                        r"|hourly|per (?:hour|day|week|month|year)|annually|yearly|[0-9]+k)\b|/(?:hr|year|yr)\b", re.I)
_BAND = re.compile(
    r"(?:(annual|yearly) )?base (?:salary|pay)(?: range)?(?: is| of)?[ :]*"
    r"(.+?)(?: to | *[-\u2013\u2014] *)(.+?)( per year| annually| yearly|/year|/yr)?", re.I)
_MONEY = re.compile(r"(?:\(?([a-z]{3})\)?[ :]*|((?:ca?|us)\$) *)?\$? *"
                    r"([1-9][0-9]{0,2}(?:,[0-9]{3}){1,2}|[1-9][0-9]{0,8})(k)?(?: ([a-z]{3}))?", re.I)


def _band(body):
    """One complete annual base statement, with an explicit, consistent currency."""
    if type(body) is not str or not 1 <= len(body) <= 100000:
        return None
    body = re.sub(r"[ \t]+", " ", body)
    candidate = None
    for sentence in re.split(r"[\r\n]+|(?<=[.!?])\s+", body):
        if _BASE.search(sentence):
            if candidate or len(sentence) > 200:
                return None
            candidate = sentence.strip().removesuffix(".")
        elif _OTHER_PAY.search(sentence):
            return None
    match = _BAND.fullmatch(candidate or "")
    if not match or not (match[1] or match[4]):
        return None
    first, second = (_MONEY.fullmatch(endpoint.upper()) for endpoint in (match[2], match[3]))
    if not first or not second or first[4] != second[4]:
        return None
    currencies, amounts = set(), []
    for value in (first, second):
        currencies.update(c for c in (value[1], value[5]) if c)
        if value[2]:
            currencies.add("USD" if value[2] == "US$" else "CAD")
        amounts.append(int(value[3].replace(",", "")) * (1000 if value[4] else 1))
    if len(currencies) != 1 or not 1000 <= amounts[0] < amounts[1] <= 10**9:
        return None
    currency, = currencies
    if currency not in _CURRENCIES or ("$" in candidate and currency not in {"CAD", "USD", "AUD", "NZD", "SGD", "HKD"}):
        return None
    return currency, amounts


_LEVEL = re.compile(r"^(senior|sr|principal|lead|staff|junior|jr|entry level)\.? ")
_YEARS = re.compile(r"(?:i have )?([0-9]{1,2})\+? years?(?: of)?(?: experience)? as (?:an? )?(.+?)\.?$")
_WITH_YEARS = re.compile(r"(.+) with ([0-9]{1,2})\+? years?(?: of)? experience\.?$")


def _role(title):
    label = " ".join(title.casefold().replace("-", " ").split())
    if label in _CODES:
        return label, ""
    match = _LEVEL.match(label)
    if match:
        label = label[match.end():]
    return re.sub(r" (?:i{1,3}|iv)$", "", label), match[1] if match else ""


def profile_title(text, profile):
    """Select one specific CV title before DNA groups aliases for discovery."""
    from . import dna

    targets, headings = set(), set()
    for index, line in enumerate(dna._lines(text)):
        if line.section not in ("", "summary", "work"):
            continue
        if match := dna._TARGET.fullmatch(line.body):
            targets.add(match[1].casefold())
        elif (index < 4 and line.section != "work" and not line.bullet
              and (_role(line.body)[0] in _CODES or dna._occupation(line.body))):
            headings.add(line.body.casefold())

    def complete_heading(job):
        # Require the whole field. DNA can otherwise interpret a qualifier
        # after a separator as an employer or ignore it as a third field.
        title, company = job["title"], job["company"]
        line = next((s for s in job["evidence"] if title in s), "")
        _, body = dna._date_parts(line)
        fields = [dna._LABEL.sub("", part) for part in dna._SEP.split(body) if part]
        if fields == [title]:
            return True
        return (company and fields in ([title, company], [company, title])
                and (" at " in body.casefold() or dna._COMPANY.search(company) or dna._LABEL.match(body)))

    titles = targets or headings
    if not titles:
        jobs = [job for job in profile["work"] if job["title"]]
        if not all(complete_heading(job) for job in jobs):
            return ""
        titles = {job["title"].casefold() for job in jobs}
    return next(iter(titles)) if len(titles) == 1 else ""


def _adjustment(role, level, text, years):
    origin = "profile"
    if years is None and role and len(text) <= 256 * 1024:
        found = set()
        for line in text.splitlines():
            if len(line) > 180:
                continue
            line = line.strip().casefold()
            if match := _YEARS.fullmatch(line):
                count, linked = match.groups()
            elif match := _WITH_YEARS.fullmatch(line):
                linked, count = match.groups()
            else:
                continue
            if _role(linked)[0] == role and int(count) <= 80:
                found.add(int(count))
        if len(found) == 1:
            years, = found
            origin = "CV"
    if years is not None:
        direction = -1 if years < 3 else 1 if years >= 7 else 0
        return direction, f"{years:g} relevant years ({origin})"
    if level:
        return (-1 if level in ("junior", "jr", "entry level") else 1), level + " job title"
    return 0, ""


def _citation(market):
    if "code" not in market:
        return f"{market['source']}, {market['region']}"
    detail = (f"NOC {market['code']}, {market['hours_per_week']:g} h/week x 52"
              if "hours_per_week" in market else "SOC " + market["code"])
    return f"{market['source']}, {detail}, {market['region']}" + (" (fallback)" if market["fallback"] else "")


def estimate(title, location="", *, text="", profile=None, verified="", supplied=""):
    """Calculate independently of ranking. Only verified pairs or an explicit local job file supply a band."""
    prefs = {} if profile is None else validate(profile)
    role, level = _role(title)
    place = location.strip()
    if place.casefold() in ("", "remote", "unknown", "location not listed"):
        place = prefs.get("location", place)
    market = _market(title, role, place, prefs)
    band = _band(verified or supplied)
    warnings = []
    bounds = units = anchor = None
    basis, source, method = "none", "No matching annual reference", "No estimate"
    if band:
        units, bounds = band
        basis = "posted" if verified else "supplied"
        source = "Verified posting, annual base" if verified else "Supplied job, unverified annual base"
        anchor = sum(bounds) / 2
        method = "band midpoint"
    elif market:
        units, bounds = market["currency"], [market["low"], market["high"]]
        basis = "market"
    if market and market["currency"] == units:
        low, high = bounds
        anchor = min(high, max(low, market["median"]))
        method = "market median" + (" limited to band" if anchor != market["median"] else "")
        source = (source + " / " if band else "") + _citation(market)
    elif market and band:
        warnings.append("Different market currency. No conversion.")

    expected, minimum = prefs.get("expected"), prefs.get("minimum")
    currency = prefs.get("currency", units)
    comparable = bounds is not None and currency == units
    if bounds and not comparable:
        warnings.append("Different profile currency. No comparison.")
        method = "No estimate in profile currency"
    if expected is not None:
        method = "explicit expectation"
    elif comparable:
        direction, reason = _adjustment(role, level, text, prefs.get("years"))
        if direction:
            anchor = (anchor + (bounds[1] if direction > 0 else bounds[0])) / 2
            method += " halfway to " + ("high" if direction > 0 else "low")
        if reason:
            method += " (" + reason + ")"
        expected = round(anchor)
    if minimum is not None:
        if expected is None or expected < minimum:
            expected, method = minimum, "explicit minimum"
        if comparable and bounds[1] < minimum:
            warnings.append("Range below your minimum.")
            if band and "expected" not in prefs and prefs.get("allow_below_minimum"):
                expected, method = bounds[1], "band maximum by explicit permission"
    if comparable and not bounds[0] <= expected <= bounds[1]:
        warnings.append("Expectation outside range.")
    return dict(expected=expected, currency=currency, minimum=minimum, range=bounds, range_currency=units,
                basis=basis, market=market, source=source, method=method, warnings=warnings)


def without_salary(item):
    return {key: value for key, value in item.items() if key != "salary"}


def annotate(jobs, text, profile, evidence=()):
    """Enrich copies only. Never reuse ambiguous or unmatched posting text."""
    descriptions = {}
    for pair in evidence:
        if (type(pair) not in (tuple, list) or len(pair) != 2 or type(pair[1]) is not str
                or not pair[1] or len(pair[1]) > 2048):
            descriptions.clear()
            break
        body, url = pair
        descriptions[url] = body if type(body) is str and url not in descriptions else ""
    rows = []
    for job in jobs:
        try:
            verified = job.get("decision", {}).get("status", "open") == "open"
            salary = estimate(job["title"], job["location"], text=text, profile=profile,
                              verified=descriptions.get(job["url"], "") if verified else "")
        except Exception:
            # A display failure must never change discovery or the outcome of an action.
            salary = None
        rows.append(dict(job, salary=salary))
    return rows


def describe(salary):
    """Render bounded plain text, including when reopening a damaged local report."""
    try:
        parts = ["Annual salary estimate"]
        if salary["expected"] is not None:
            parts.append(f"{_label(salary['currency'], 3)} {_amount(salary['expected']):,}")
        if salary["range"]:
            low, high = salary["range"]
            parts.append(f"{_label(salary['basis'], 10)} {_label(salary['range_currency'], 3)} "
                         f"{_amount(low):,} to {_amount(high):,}")
        parts.extend((_label(salary["method"]), _label(salary["source"], 400)))
        parts.extend(_label(item) for item in salary["warnings"][:3])
        return " | ".join(parts)
    except (TypeError, ValueError, KeyError, IndexError):
        return "Annual salary estimate unavailable."
