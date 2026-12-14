"""Pull a rider's race results from EQ Timing (live.eqtiming.com).

EQ Timing's live pages load JSON from /api/..., which we call directly:
  Participant/Results?id=N       every race a rider has a result in (one request)
  Result/Total/<event>/<stage>   the full result list of one race

Be gentle, as with Turritt: a published result list never changes, so each one is
fetched once and cached for good in cache/eqtiming.json (only the fields we use).
The rider's history is fetched live once per run so new races show up.

Placing rules match turritt.py: DNS is dropped, DNF stays in the count, and
rank = 1 + riders with a strictly faster time. "class" = the stage you rode
(e.g. "Atlantic Gravel 140km"), narrowed to your start group when that
group is its own race (10 km vs 5 km, Racer vs Tempo), not a seeded wave; the age class (M30-34 etc.) is kept separately.
"""
import os
import re
import time

import requests

import jsonio
from ageclass import decade

BASE = "https://live.eqtiming.com/api"
RIDER_ID = 6753412  # Peder Holterman Solland
PAUSE = 2
# Start groups that are separate competitions (distance or bike type), unlike
# seeded waves ("Pulje 2 - 3.00 til 3.20 timer") which are one race.
OWN_RACE_GROUP = re.compile(r"\d\s*km|racer|tempo|rekrutt", re.I)
# Classes in a list that ride their own distance (fewer laps, a shorter course): a rider in one is
# placed within that class, as on the race page and in rivals (rivals.courses()).
OWN_DISTANCE = re.compile(r"senior|junior|jr\b|^[mkgj]\s?-?(6-9|10|11-12|13-14|15-16)$", re.I)
# Youth classes (riders under 17): excluded before caching here and before storing in harvest.py.
# Organisers write classes freely ("M15/16", "Rekrutt 8-9", "Sykkelkross, M15-16", "M6-9 (2 km)"),
# so an age is looked for anywhere in the name, not only as the whole name. Tuned on the 3,892
# class and group names of the harvested EQ and raceresult lists (2008-2026); tests/test_core.py
# holds the cases, adult ones included. A class says nothing of age when it has no age in it (Trim,
# Turklasse, Aldersbestemt menn 40-44 is adult), so such rows stay, unless their stage is youth (is_youth_row).
_KID = r"(?:g|j|gutter|gutt|gutar|jenter?|boys|girls)"
_KIDS = re.compile(
    rf"^{_KID}(?:\s*(?:/|og|&)\s*{_KID})?$"                      # a boys' or girls' class with no age: G, G/J
    r"|(?:\b|små)barn(?:a|as|e(?!s\b)[a-zæøå]*)?(?![^\W_])"      # barn, barna, barneritt, småbarn (not Barnes)
    r"|\b(?:mini)?rekrutt?|\bknøtt|\bungdom|\brookie|\bmini(?:rekrutt|\b|\d)"
    r"|\b(?:10|[1-9])\.?\s*[-–]\s*(?:10|[1-9])\.?\s*(?:kl\b|klasse)",  # school years: "1-4 klasse", "4. - 6. kl"
    re.I)
# Not an age: a distance, a time, a lap count, a date, or an open class ("16 år og eldre").
_NOT_AGE = (r"(?!\d)(?![.,:]\d)(?!\s*(?:km|k\b|t\b|timer?\b|timar\b|mil\b|min|kl\b|h\b|runde|"
            r"\.?\s*(?:jan(?:uar)?|feb(?:ruar)?|mars?|apr(?:il)?|mai|juni?|juli?|aug(?:ust)?|"
            r"sep(?:t(?:ember)?)?|okt(?:ober)?|nov(?:ember)?|des(?:ember)?)\b|"
            r"år\s*\+|(?:år\s+)?(?:og|eller)\s+(?:eldre|over|oppover|opp\b)))")
_OPEN = r"(?!\s*\+)"  # "14+" is open upwards; only for one age: "M15-16 + Junior" is two classes
_UNDER = re.compile(r"(?:(?<!\w)u\s?[-/]?\s?|\bunder\s+|<\s*)(\d{1,2})" + _NOT_AGE, re.I)  # U16, U-15, under 13, <17
_SEP = r"\s*(?:[-–/´'’]|til)\s*"
_CLASS = (r"(?:(?<!\w)(?<!\bf\.o\.)(?:[mkgj]|mk|gj|jg|m/k|k/m|g/j|j/g)\s?-?\s?"  # "Kl.M10", not the m of "f.o.m"
          r"|\b(?:menn|mann|kvinner?|damer?|herrer?|gutter|gutt|gut|gutar|jenter?|boys|girls|åpen|aktiv)\s*)")
_RANGE = re.compile(r"(?<![\d.,:/])(?<!\d[-–])(\d{1,2})\s*(?:[-–]|til)\s*(\d{1,2})" + _NOT_AGE, re.I)  # "13-16"
_RANGE_NOT_AGE = re.compile(r"(?:pulje|startnr\.?|nr\.?|kl\.?|etappe|stage|heat|lag|seedet|gruppe|\bkat(?:egori)?\.?|"
                            r"\bcat\.?)(?:\s*[:\-–])?\s*$", re.I)  # what a bare range after these counts: "Pulje 1-4", "kl. 10-12"
_CLASS_RANGE = re.compile(_CLASS + r"(\d{1,2})" + _SEP + r"(\d{1,2})" + _NOT_AGE, re.I)  # "M15/16", "Menn 11-12"
_CLASS_AGE = re.compile(_CLASS + r"(\d{1,2})" + _NOT_AGE + _OPEN + r"(?!" + _SEP + r"\d)", re.I)  # "M10", "K 9"
_BORN = re.compile(_CLASS + r"((?:19|20)\d\d)(?:" + _SEP + r"((?:19|20)\d\d))?(?!\d)", re.I)  # "G2003", "G2003-2004"
_BORN_RANGE = re.compile(r"(?<![\d.,:/])((?:19|20)\d\d)" + _SEP + r"((?:19|20)\d\d)(?!\d)", re.I)  # "Rakettlaget 2013-2014"
# A class that names an age or an adult category; one that doesn't (Trim, Familie, none) takes its stage's.
# Only a number shaped like an age counts ("M17-29", "K 19+", "U21", "17 år"), not "Trim 27 km" or "Pulje 1".
_AGE_WORD = re.compile(_CLASS + r"\d{1,2}(?!\d)|(?<![\d.,:])\d{1,2}\s*(?:år|\+|[-–]\s*\d{1,2}" + _NOT_AGE + r")"
                       r"|(?<!\w)u\s?-?\d{2}(?!\d)|junior|jr\b|senior|elite|master|sport|para|mosjon|ekspress|herre|dame|menn|mann\b|kvinne", re.I)
_YEARS = re.compile(r"(?<![\d.,:])(\d{1,2})\s*år(?!s)(?!\s*\+)(?!\s*(?:og|eller)\s+(?:eldre|over|oppover|opp\b))",
                    re.I)  # "10 år", "15/16 år" (not "fra 16 år", "13 år +")
_FROM = re.compile(r"(?:\bfra(?:\s+og\s+med)?|\bf\.?\s?o\.?\s?m\.?|(?<!\d)(?<!\d\s)\bmin\.?|\bminimum|\baldersgrense)"
                   r"(?:\s*[:\-–])?\s*$", re.I)  # a lower limit before an age in years: "fra og med 16 år", "Min: 16 år"


def is_youth(age_class, year=None):
    """True for a class riders under 17 ride in: an age range starting under 17 (open ranges such as
    10-99 excepted, they mix every age like Trim), one age of 6 to 16 after a class letter or word
    (M1-M5 and K1-K4 are adult categories), an age in years under 17, U16 or "under 13", a school
    year, or a kids' word (barn, rekrutt, ungdom, mini, rookie). Juniors (17-18) are not youth.
    A class by year of birth ("G2003", "G2003-2004") counts by the age the youngest turns in the race
    year; without the year, any class with a birth year counts (none in the data is an adult class)."""
    s = (age_class or "").strip()
    if not s:
        return False
    if _named_youth(s) or _born_youth(s, year):
        return True
    ranges = [m.groups() for m in _RANGE.finditer(s) if not _RANGE_NOT_AGE.search(s[:m.start()])]
    if any(int(lo) < 17 and int(lo) <= int(hi) < 30 for lo, hi in ranges):
        return True
    return any(int(m.group(1)) < 17 and not _FROM.search(s[:m.start()]) for m in _YEARS.finditer(s))


def is_youth_row(cls, stage, year=None):
    """A row of a rider under 17: by its class, or by its stage ("Barneritt", "Mosjøen Sti 6-9år") when
    the class names neither an age nor an adult category (Trim, Familie, an empty class)."""
    return is_youth(cls, year) or (not _AGE_WORD.search(cls or "") and is_youth(stage, year))


def is_youth_name(name, year=None):
    """True when a raceresult list name says youth in one of its "|" parts: in words (Ungdom, barn,
    Gutter) or as a class (U16, M15-16, M10). Bare numbers in a list name are menu numbers, dates and
    rounds, not ages, so bare ranges and years don't count."""
    return any(_named_youth(p.strip()) or _born_youth(p, year, bare=False) for p in (name or "").split("|"))


def _born_youth(s, year, bare=True):
    """A birth year after a class letter or word, the youngest of a range; a bare range of years only
    with the race year and only when it looks like a class (a few years, the youngest 3 or older), since
    "2013-2014" could be a season and "Vintercup 2024-2025" or "1940-2010" are not birth years of kids."""
    if any(not year or 0 < year - max(int(lo), int(hi or lo)) < 17 for lo, hi in _BORN.findall(s)):
        return True
    return bare and bool(year) and any(abs(int(hi) - int(lo)) <= 5 and 3 <= year - max(int(lo), int(hi)) < 17
                                       for lo, hi in _BORN_RANGE.findall(s))


def _named_youth(s):
    """A kids' word, U16/under 13, or an age or range after a class letter or word ("M15-16", "M10")."""
    return bool(_KIDS.search(s)) or any(int(n) <= 18 for n in _UNDER.findall(s)) \
        or any(int(lo) < 17 and int(lo) <= int(hi) < 30 for lo, hi in _CLASS_RANGE.findall(s)) \
        or any(6 <= int(n) < 17 for n in _CLASS_AGE.findall(s))
# Points races: everyone who scores gets the race's time, so the time says nothing about the
# placing. They are read as points races (kermesse()), not as timed races (races()).
POINTS_RACE = re.compile(r"kermesse", re.I)
CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache", "eqtiming.json")

s = requests.Session()
s.headers["User-Agent"] = "rittresultater/0.1 (personal results sheet)"
_last = 0.0
_cache = jsonio.load(CACHE_FILE, {})


class BudgetSpent(Exception):
    """list_budget is used up: the list is left unread."""


# New result lists (Result/Total, Startlist) this run may still fetch; None = no limit.
# fetch_queue.py sets it per request, so one request never reads more than its share.
list_budget = None


def _get(path, **params):
    global _last, list_budget
    if list_budget is not None and path.startswith(("Result/Total/", "Startlist/")):
        if list_budget <= 0:
            raise BudgetSpent(path)
        list_budget -= 1
    time.sleep(max(0, _last + PAUSE - time.time()))
    r = s.get(f"{BASE}/{path}", params=params, timeout=60)
    _last = time.time()
    r.raise_for_status()
    return r.json()


def history(rider=RIDER_ID):
    return _get("Participant/Results", id=rider)


def _ms(i):
    """The official time in ms: EQ's smoothed time, where riders in one bunch share the time of
    the first of them (as on EQ's own result page), not each rider's own line crossing.
    (RangeringsTid is not a time in every event, e.g. 1.75e18 in untimed tour rides.)"""
    return i.get("AkkumulertTidGlattet") or i["AkkumulertTid"]


def _club(d):
    """The club (or team) as the list shows it. Newer lists have no "Klubbnavn", only these."""
    return (d.get("Klubbnavn") or d.get("KlubbTeamFormatert") or (d.get("Klubb") or {}).get("Navn")
            or (d["Utover"].get("Klubb") or {}).get("Navn") or "").strip()


def stage_laps(event_id):
    """{stage id: laps} as the timer set the stages up (0 or 1 = no laps). One Event request per
    event, cached forever."""
    def fetch():
        e = _get(f"Event/{event_id}")
        return {k: v.get("Runder") or 0 for k, v in (e.get("Etapper") or {}).items()}
    return _cached(f"laps:{event_id}", fetch)


def lap_times(items):
    """{row index: (ranking time in ms, laps down)} for the riders of a lap race who were lapped.

    In a lap race (terrengcup, cyclocross) EQ Timing ranks by laps, then time: a rider a lap down
    is behind everyone on the lead lap, whatever the clock says. Every class rides its own number of
    laps (the most any rider in it rode). The rest of this code ranks by time alone, so a lapped
    rider gets a ranking time: the time projected to the full number of laps, and at least a
    second behind the rider ahead (laps first, then time). The official time is kept beside it for display."""
    out, by_class = {}, {}
    for n, i in enumerate(items):
        if i["StatusTekst"] == "TIME" and _ms(i):
            by_class.setdefault(i["Deltaker"]["Klasse"]["Navn"], []).append(n)
    for rows in by_class.values():
        # The class's full distance: the laps at least two riders rode, so one rider with a stray
        # extra passage (as in the youth races of Rogaland tredagers 2012) doesn't set it.
        full = sorted((items[n].get("Rundenummer") or 1 for n in rows), reverse=True)[:2][-1]
        lap = lambda n: min(items[n].get("Rundenummer") or 1, full)
        prev = 0
        for n in sorted(rows, key=lambda n: (-lap(n), _ms(items[n]))):
            laps, t = lap(n), _ms(items[n])
            if laps < full:
                t = max(round(t * full / laps), prev + 1000)
                out[n] = (t, full - laps)
            prev = t
    return out


def _total(event, stage):
    """Fetch one race's full result list once and cache both shapes of it (results: for races(),
    named: for registry races), so a list read for one is never fetched again for the other.

    A lap race is asked for each rider's last lap (round=0). Without it EQ Timing answers with the
    first passage of the finish line, one lap's time, in lap order (Terrengcupen Rogaland #2 Sola
    CK 2019: 4:29 instead of 46:04). A race without laps has no round 0 (the list comes back empty),
    so it is asked as before. Lapped riders get their ranking time from lap_times(); each row ends
    with [laps down, official time in ms]."""
    laps = int(stage_laps(event).get(str(stage)) or 0)
    items = _get(f"Result/Total/{event}/{stage}", count=99999, **({"round": 0} if laps > 1 else {}))["Items"]
    # Drop DNS and youth (<17) entries before caching.
    items = [i for i in items if i.get("StatusTekst") != "DNS" and not is_youth(i["Deltaker"]["Klasse"]["Navn"])]
    lapped = lap_times(items) if laps > 1 else {}
    ms = lambda n, i: lapped[n][0] if n in lapped else _ms(i)
    tail = lambda n, i: [lapped[n][1] if n in lapped else 0, _ms(i)]
    _cache[f"results:{event}:{stage}"] = [[i["Deltaker"]["Utover"]["UID"], i["Deltaker"]["Klasse"]["Navn"],
                                           i["StatusTekst"], ms(n, i), i["Deltaker"]["Pulje"]["Navn"].strip()] + tail(n, i)
                                          for n, i in enumerate(items)]
    _cache[f"named:{event}:{stage}"] = [
        [i["Deltaker"]["Utover"]["UID"]] + ([None, None] if i["Deltaker"].get("Anonym") else
         [i["Deltaker"]["Utover"].get("NavnFormatert") or "", _club(i["Deltaker"])])
        + [i["Deltaker"]["Klasse"]["Navn"], i["StatusTekst"], ms(n, i), i["Deltaker"]["Pulje"]["Navn"].strip()] + tail(n, i)
        for n, i in enumerate(items)]
    _save()


def _save():
    jsonio.dump(CACHE_FILE, _cache, ensure_ascii=False)


def result_list(event, stage):
    """[(rider id, age class, status, time in ms, start group)] for one race, cached forever."""
    if f"results:{event}:{stage}" not in _cache:
        _total(event, stage)
    return _cache[f"results:{event}:{stage}"]


def _hms(ms):
    t = int(ms // 1000)  # EQ Timing shows times truncated to the second
    return f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}"


MAX_KMH = 45  # average speed no rider in these lists holds over a whole mass-start race
MAX_KMH_TT = 55  # the same for a time trial (Tempo Bue-Bryne, downhill, is won at 52.6)


def timing_errors(times, km, tt=False):
    """Times (ms) that can't be real: from the top of the list, each one faster than MAX_KMH on
    average and at least 5 % ahead of the next time. A rider timed from the wrong start wave (as
    in the unranked Enebakk Rundt 2025, where EQ Timing gives one rider 76 km/h) shows up like this.
    A fast winner well clear of the field but at a believable speed is kept."""
    t, bad = sorted(set(x for x in times if x)), set()
    for a, b in zip(t, t[1:]):
        if not (km and a < 0.95 * b and km / (a / 3_600_000) > (MAX_KMH_TT if tt else MAX_KMH)):
            break
        bad.add(a)
    return bad


def _course(rows, age_class, cls):
    """The rows on the same course as a rider in age_class: that class alone when it rides its
    own distance (OWN_DISTANCE), else every class that doesn't."""
    own = OWN_DISTANCE.search((age_class or "").strip())
    return [r for r in rows if (cls(r) or "").strip() == age_class.strip()] if own else \
        [r for r in rows if not OWN_DISTANCE.search((cls(r) or "").strip())]


def _time(status, ms, tail):
    """The time as the timer shows it: the official time, also for a lapped rider (whose ms is
    the ranking time from lap_times()). tail is the row's [laps down, official time], when there."""
    if status != "TIME":
        return status
    return _hms(tail[1] if len(tail) >= 2 else ms)


def _rank(rows, me):
    """(place, field) among rows: DNS dropped, DNF counted and placed behind finishers."""
    field = [r for r in rows if r[2] != "DNS"]
    mine = next(r for r in field if r[0] == me)
    if mine[2] != "TIME":
        return None, len(field)
    return 1 + sum(1 for r in field if r[2] == "TIME" and r[3] < mine[3]), len(field)


def profile_races(rider, since=0, max_lists=None):
    """The timed cycling races with results in a rider's EQ Timing history (one request), newest
    first, at most max_lists of them: [{"ArrangementUID", "EtappeUID", "ArrangementNavn", ...}]."""
    out = []
    for h in sorted(history(rider), key=lambda h: h["ArrangementDato"], reverse=True):
        if not h.get("HasResult") or int(h["ArrangementDato"][:4]) < since:
            continue
        # EQ Timing also times ski and running races; keep the cycling federation's events only.
        if (h.get("Forbund") or {}).get("Navn", "Norges Cykleforbund") != "Norges Cykleforbund":
            continue
        if POINTS_RACE.search(h["ArrangementNavn"]):
            continue
        out.append(h)
    return out[:max_lists] if max_lists else out


def races(rider=RIDER_ID, since=0, max_lists=None):
    """One dict per race in the rider's EQ Timing history from season `since`, newest first.
    max_lists caps how many result lists are read (riders added from the site's queue)."""
    out = []
    for h in profile_races(rider, since, max_lists):
        try:
            rows = result_list(h["ArrangementUID"], h["EtappeUID"])
        except BudgetSpent:
            continue
        me = next((r for r in rows if r[0] == rider), None)
        if not me or me[2] == "DNS":  # did not start: not a race for this rider
            continue
        if OWN_RACE_GROUP.search(me[4]):
            rows = [r for r in rows if r[4] == me[4]]
        rows = _course(rows, me[1], lambda r: r[1])
        try:
            km = stage_km(h["ArrangementUID"], h["EtappeUID"])
        except requests.RequestException:
            km = None
        tt = bool(re.search(r"tempo|\bmila\b|klostermil", f"{h['ArrangementNavn']} {h['EtappeNavn']}", re.I))
        # Under a second is not a time (EQ puts 0-8 ms in some rows), whatever the distance.
        bad = timing_errors([r[3] for r in rows if r[2] == "TIME"], km, tt) | {r[3] for r in rows if r[2] == "TIME" and (r[3] or 0) < 1000}
        if me[2] == "TIME" and me[3] in bad:
            continue  # the rider's own time is a timing error: no result to show
        rows = [r for r in rows if not (r[2] == "TIME" and r[3] in bad)]
        place, n = _rank(rows, rider)
        age_place, age_n = _rank([r for r in rows if decade(r[1]) == decade(me[1])], rider)
        finishers = [r[3] for r in rows if r[2] == "TIME"]
        out.append({
            "event_id": h["ArrangementUID"], "stage_id": h["EtappeUID"],
            "name": h["ArrangementNavn"], "stage": h["EtappeNavn"], "group": me[4], "date": h["ArrangementDato"][:10],
            "class_place": place, "class_n": n,
            "age_class": decade(me[1]), "age_place": age_place, "age_n": age_n,
            "time": _time(me[2], me[3], me[5:]),
            "class_winner": _hms(min(finishers)) if finishers else "",
            "url": f"https://live.eqtiming.com/{h['ArrangementUID']}#result",
        })
    return out



def named_list(event, stage):
    """[(rider id, name, club, age class, status, time in ms, start group)] for one race,
    cached forever. For registry races (registry.py), where riders are matched by name because
    EQ links only some results to a profile. Anonymised rows (the rider asked EQ) keep their
    place in the list but have no name or club (None), so they are never shown or matched."""
    if f"named:{event}:{stage}" not in _cache:
        _total(event, stage)
    return _cache[f"named:{event}:{stage}"]


def find_events(query, year):
    """EQ Timing's calendar searched by name (one request, not cached): [(event id, name, date)]
    of the cycling federation's events in that year. For «Fant du deg ikke?» requests naming a race."""
    hits = _get("Events", query=query)
    return [(e["Id"], (e.get("Name") or "").strip(), e["Starttime"][:10]) for e in hits
            if (e.get("Organization") or {}).get("Name") == "Norges Cykleforbund" and e["Starttime"][:4] == str(year)]


def event_stages(event_id):
    """[(stage id, stage name)] of an event that has results on EQ (Resultat), else []."""
    key = f"stages:{event_id}"
    if key not in _cache:  # an event without results yet is asked again next run
        e = _get(f"Event/{event_id}")
        if not e.get("Resultat"):
            return []
        _cached(key, lambda: [[int(k), v.get("Navn") or ""] for k, v in e["Etapper"].items()])
    return [tuple(x) for x in _cache[key]]


def stage_km(event_id, stage):
    """The distance of one stage (class) as the timer gives it, in km, or None when it doesn't.
    One Event request per event, cached forever."""
    def fetch():
        e = _get(f"Event/{event_id}")
        return {k: v.get("Km") or None for k, v in (e.get("Etapper") or {}).items()}
    return _cached(f"km:{event_id}", fetch).get(str(stage))


def registry_races(entry, name, rider=None):
    """The rider's results in one registry race on EQ, by EQ id or else by name, shaped like
    races(). Stages matching entry["skip_classes"] (e.g. "uten tid") are left out."""
    import raceresult
    out = []
    skip = re.compile(entry["skip_classes"], re.I) if entry.get("skip_classes") else None
    for stage, stage_name in event_stages(entry["event"]):
        if (skip and skip.search(stage_name)) or (entry.get("stage") and stage != entry["stage"]):
            continue
        rows = [r for r in named_list(entry["event"], stage) if r[1] is not None]  # as before: without anonymised rows
        me = next((r for r in rows if rider and r[0] == rider), None) or raceresult.only_match(rows, name)
        if not me or me[4] == "DNS":
            continue
        pool = [[r[0], r[3], r[4], r[5], r[6]] for r in rows]  # the shape _rank() and races() use
        if OWN_RACE_GROUP.search(me[6]):
            pool = [r for r in pool if r[4] == me[6]]
        pool = _course(pool, me[3], lambda r: r[1])
        try:
            km = stage_km(entry["event"], stage)
        except requests.RequestException:
            km = None
        tt = bool(re.search(r"tempo|\bmila\b|klostermil", f"{entry['name']} {stage_name}", re.I))
        bad = timing_errors([r[3] for r in pool if r[2] == "TIME"], km, tt) | {r[3] for r in pool if r[2] == "TIME" and (r[3] or 0) < 1000}
        if me[4] == "TIME" and me[5] in bad:
            continue
        pool = [r for r in pool if not (r[2] == "TIME" and r[3] in bad)]
        place, n = _rank(pool, me[0])
        age_place, age_n = _rank([r for r in pool if decade(r[1]) == decade(me[3])], me[0])
        finishers = [r[3] for r in pool if r[2] == "TIME"]
        out.append({
            "event_id": entry["event"], "stage_id": stage, "name": entry["name"], "stage": stage_name,
            "group": me[6], "date": entry["date"], "class_place": place, "class_n": n,
            "age_class": decade(me[3]), "age_place": age_place, "age_n": age_n,
            "time": _time(me[4], me[5], me[7:]),
            "class_winner": _hms(min(finishers)) if finishers else "",
            "url": f"https://live.eqtiming.com/{entry['event']}#result",
        })
    return out


def _cached(key, fetch):
    if key not in _cache:
        _cache[key] = fetch()
        _save()
    return _cache[key]


def event(event_id):
    """(name, date) of one event, cached forever."""
    return tuple(_cached(f"event:{event_id}", lambda: (lambda e: [e["Navn"], e["Dato"][:10]])(_get(f"Event/{event_id}"))))


def startlist(event_id):
    """{rider id: [start group, stage id]} for everyone registered for one event, cached forever."""
    def fetch():
        items = _get(f"Startlist/{event_id}", count=5000)["Items"]
        items = items.values() if isinstance(items, dict) else items
        return {str(i["Utover"]["UID"]): [(i["Pulje"]["Navn"] or "").strip(), i["Pulje"]["EtappeUID"]] for i in items}
    return _cached(f"startlist:{event_id}", fetch)


def points_list(event_id, stage):
    """[(rider id, status, points, time in ms, place)] for one group of a points race, cached
    forever. The points are in EQ Timing's "Tillegg" column. Some lists hold only the riders
    who scored; others hold every finisher with an official place."""
    def fetch():
        items = _get(f"Result/Total/{event_id}/{stage}", count=99999)["Items"]
        num = lambda x: int(x) if str(x).strip().isdigit() else 0
        return [[i["Deltaker"]["Utover"]["UID"], i["StatusTekst"], num(i["Tillegg"]), i["AkkumulertTid"],
                 (i.get("Plassering") or {}).get("Total") or 0] for i in items]
    return _cached(f"points:{event_id}:{stage}", fetch)


def kermesse(event_id, rider):
    """A rider's result in a points race (kermesse), or None when they weren't registered.

    The list only has the riders who scored (plus some DNS), so riders without points share
    the places after the last scorer, as in SSK Cup. Riders in class = registered in the group
    minus those marked DNS."""
    me = startlist(event_id).get(str(rider))
    if not me:
        return None
    group, stage = me
    name, date = event(event_id)
    rows = points_list(event_id, stage)
    dns = {r[0] for r in rows if r[1] == "DNS"}
    if rider in dns:
        return None
    field = sum(1 for uid, (_, st) in startlist(event_id).items() if st == stage and int(uid) not in dns)
    scored = [r for r in rows if r[1] == "TIME" and r[2] > 0]
    mine = next((r for r in rows if r[0] == rider and r[1] == "TIME"), None)
    pts = mine[2] if mine else 0
    if mine and mine[4]:  # the list ranks every finisher: use the official place
        place = str(mine[4])
    elif pts:
        place = str(1 + sum(r[2] > pts for r in scored))
    else:  # not a scorer, and the list only has scorers: shared places after them
        place = f"{len(scored) + 1}-{field} (shared)" if field > len(scored) + 1 else str(field)
    times = [r[3] for r in scored if r[3]]
    return {"event_id": event_id, "stage_id": stage, "name": name, "date": date, "group": group,
            "points": pts, "place": place, "field": field, "winner_points": max((r[2] for r in scored), default=0),
            "time": _hms(max(times)) if times else "", "url": f"https://live.eqtiming.com/{event_id}#result"}


def points_races(rider, since=0, extra=()):
    """kermesse() for every points race in the rider's EQ Timing history (they scored), plus the
    events in extra (riders who don't score aren't in their EQ history at all)."""
    ids = [h["ArrangementUID"] for h in history(rider)
           if POINTS_RACE.search(h["ArrangementNavn"]) and int(h["ArrangementDato"][:4]) >= since]
    out = []
    for e in dict.fromkeys(ids + list(extra)):
        k = kermesse(e, rider)
        if k:
            out.append(k)
    return out


if __name__ == "__main__":
    for r in races():
        print(r)
