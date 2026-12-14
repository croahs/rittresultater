"""SSK Cup (Stavanger SK's points races) from raceresult, joined with intervals.icu.

SSK Cup is scored on sprint points, not time, so it doesn't fit the main sheet
(no time, no % behind winner). It gets its own file, points_races.csv.

raceresult serves each round's list as JSON (the same call its results page makes).
Each round's list is fetched once and cached for good in cache/raceresult.json.
The list shows everyone registered for the series in each round; riders with
0 points share the places after the last scorer, so a 0-point place is "shared".
Power, speed and time cover only the race laps (auto-laps of the circuit).

Run through update.py for every rider in riders.json with an "ssk_cup" entry
(their name as raceresult writes it, and the rounds they rode in Sort klasse).
Riders without an intervals.icu key get placing and points from the lists alone.
The lap window per ride is cached in cache/metrics.json like the other races.
"""
import csv
import datetime
import json
import os
import re
import time
import unicodedata

import requests

import jsonio
import sync

STREAMS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache", "intervals")
CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache", "raceresult.json")
PAUSE = 2
# Riders can ride Sort klasse in rounds where raceresult lists them in Blå
# (Pedår did in rounds 1 and 6; it isn't recorded anywhere). That goes in riders.json.
NEUTRAL_LAPS = 15  # Sort klasse rides 15 neutral laps before the race starts
ROUNDS = range(1, 7)
# The cup by year on raceresult: event id, list key and the rounds' dates. raceresult's lists carry
# no dates; 2026's are from Stavanger SK's calendar (stavangersk.no/calendar), which matches Pedår's
# rides in rounds 1, 4, 5 and 6. A ride in a year not here is never matched: "SSK Cup 2" would
# otherwise get another year's placing and race id.
CUPS = {2026: {"event": "391696", "key": "3edeb65ff357cd58e6d7f8c77340819c",
               "dates": {1: "2026-04-22", 2: "2026-05-20", 3: "2026-06-17", 4: "2026-08-19", 5: "2026-09-02",
                         6: "2026-09-16"}}}
REF = 2026  # the year earlier years' dates are estimated from (round_date)
# The same cup in earlier years, then called GeoProvider Cup (found in raceresult's calendar,
# Norway, cycling). Their lists are shaped like this year's but named differently.
EARLIER = {2025: "311036", 2024: "263244", 2023: "179392"}
# The cup runs on the same weeks every year: each of these dates, found in calendars, is this
# year's date moved back whole years of 52 weeks. The other rounds' dates are estimated that way.
CONFIRMED = {"2025-04-23", "2025-08-20", "2025-09-03", "2024-04-24", "2024-09-18", "2023-04-26"}

_cache = jsonio.load(CACHE_FILE, {})


def page(year):
    return f"https://my.raceresult.com/{CUPS[year]['event']}/"


def race_id(year, n):
    return f"raceresult:{CUPS[year]['event']}:cup{n}"


def round_list(year, n):
    """{class: [(place, name, points)]} for cup round n in a year in CUPS."""
    cup = CUPS[year]
    key = f"{cup['event']}:cup{n}"
    if key not in _cache:
        time.sleep(PAUSE)
        r = requests.get(f"https://my-us-1.raceresult.com/{cup['event']}/results/list",
                         params={"key": cup["key"], "listname": f"2 - Results|{n} Cup {n}",
                                 "contest": "0", "r": "all", "l": "0"}, timeout=60)
        r.raise_for_status()
        _cache[key] = {g.split("_", 1)[1]: [[row[2].rstrip("."), row[3].split(" (")[0], row[6]] for row in rows]
                       for g, rows in r.json()["data"].items() if "_" in g and g.split("_", 1)[1]}
        jsonio.dump(CACHE_FILE, _cache, ensure_ascii=False)
    return _cache[key]


def round_date(year, n):
    """(date, confirmed) of round n in a year of the cup."""
    if year in CUPS:
        return CUPS[year]["dates"][n], True
    d = (datetime.date.fromisoformat(CUPS[REF]["dates"][n]) - datetime.timedelta(weeks=52 * (REF - year))).isoformat()
    return d, d in CONFIRMED


def earlier_list(event, n):
    """{class: [(place, name, points)]} for round n of an earlier year, cached forever. The
    columns are found from the list's own field names (rank, name, points), which vary by year."""
    key = f"{event}:cup{n}"
    if key not in _cache:
        time.sleep(PAUSE)
        cr = requests.get(f"https://my.raceresult.com/{event}/RRPublish/data/config",
                          params={"page": "results", "noVisitor": "1"}, timeout=60)
        cr.raise_for_status()
        conf = cr.json()
        listname = next(l["Name"] for l in conf["lists"] if re.search(rf"\|{n} Cup {n}$", l["Name"]))
        time.sleep(PAUSE)
        r = requests.get(f"https://{conf['server']}/{event}/results/list",
                         params={"key": conf["key"], "listname": listname, "contest": "0", "r": "all", "l": "0"},
                         timeout=60)
        r.raise_for_status()
        j = r.json()
        f = j["DataFields"]
        pc = next(i for i, x in enumerate(f) if "Rank" in x)
        nc = next(i for i, x in enumerate(f) if x.startswith("DisplayName"))
        tc = f.index("ClubAndTeam") + 1  # this round's points follow the club (TIME182, LastSplit5, ...)
        _cache[key] = {g.split("_", 1)[1]: [[row[pc].rstrip("."), row[nc].split(" (")[0].strip(), row[tc]] for row in rows]
                       for g, rows in j["data"].items() if "_" in g and g.split("_", 1)[1]}
        jsonio.dump(CACHE_FILE, _cache, ensure_ascii=False)
    return _cache[key]


def fetch_earlier(log=print):
    """Fetch the earlier years' round lists not cached yet (2 s apart; 18 lists in all)."""
    for year, event in EARLIER.items():
        for n in ROUNDS:
            try:
                earlier_list(event, n)
            except (requests.RequestException, ValueError, StopIteration, KeyError) as x:
                log(f"GeoProvider Cup {year} round {n}: {x}")


def fold(name):
    s = unicodedata.normalize("NFD", name.lower().replace("ø", "o").replace("æ", "ae"))
    return sorted(re.sub(r"[^\w\s-]", " ", re.sub(r"[\u0300-\u036f]", "", s)).split())


def name_for(name):
    """The rider's name as raceresult writes it ("SURNAME Given names") when it is in
    exactly one form in the cup's lists, else None. Only reads the cached round lists
    (a round not cached yet costs one request, 2 s apart)."""
    want = fold(name)
    found = {r[1] for year in CUPS for n in ROUNDS for rows in round_list(year, n).values() for r in rows
             if fold(r[1]) == want}
    return found.pop() if len(found) == 1 else None


def class_result(year, n, name):
    """(class, place, riders in class, points, winner points) in round n of a year in CUPS, or None."""
    for cls, rows in round_list(year, n).items():
        me = next((r for r in rows if r[1] == name), None)
        if me:
            pts = int(me[2] or 0)
            scorers = [r for r in rows if int(r[2] or 0) > 0]
            return (cls, me[0] if pts else f"{len(scorers) + 1}-{len(rows)} (shared)",
                    len(rows), pts, max(int(r[2] or 0) for r in rows))
    return None


def list_rows(rider, log=print):
    """Points-race rows from the result lists alone, for riders with no intervals.icu key:
    placing and points, no watts. Rounds with no known date are left out."""
    out = []
    for year, cup in CUPS.items():
        for n in ROUNDS:
            res = class_result(year, n, rider["ssk_cup"]["name"])
            if not res:
                continue
            if n not in cup["dates"]:
                log(f"{rider['id']}: SSK Cup {n} {year} skipped, its date isn't known")
                continue
            cls, place, field, pts, top = res
            out.append({"Race": f"SSK Cup {n}", "Date": cup["dates"][n], "Class": cls, "Placement": place,
                        "Riders in class": field, "Points": pts, "Winner points": top, "Race laps": "",
                        "Race time": "", "Distance (km)": "", "Average speed (km/h)": "", "Average Power": "",
                        "Normalized Power": "", "raceresult": page(year), "intervals.icu activity": "", "Note": ""})
    return out


def scored_rounds():
    """{folded name: [points race in the site's format]} for everyone who scored in a dated round,
    from the cached lists only (nothing is fetched). The lists show every rider registered for the
    cup in every round, so only a rider with points surely rode it; 0-point rounds are left out."""
    out = {}
    for year, event in [*((y, c["event"]) for y, c in CUPS.items()), *EARLIER.items()]:
        for n in ROUNDS:
            rows_by_class = _cache.get(f"{event}:cup{n}")
            if not rows_by_class or n not in CUPS[REF]["dates"]:
                continue
            date, sure = round_date(year, n)
            for cls, rows in rows_by_class.items():
                top = max((int(r[2] or 0) for r in rows), default=0)
                for place, name, pts in rows:
                    if int(pts or 0) > 0:
                        out.setdefault(tuple(fold(name)), []).append({
                            "name": f"{'SSK' if year in CUPS else 'GeoProvider'} Cup {n}", "date": date, "cls": cls,
                            "place": place, "n": str(len(rows)), "pts": str(pts), "win": str(top), "laps": "",
                            "time": "", "speed": "", "np": "", "ap": "",
                            "note": "" if sure else "dato anslått (samme uker hvert år)", "icu": ""})
    for rounds in out.values():
        rounds.sort(key=lambda p: p["date"])
    return out


def race_laps(laps, sort_class):
    """The laps that are the race: drop the ride to the start (first lap) and a
    trailing stub lap; in Sort klasse also the neutral laps, up to the first lap
    ridden clearly harder than them."""
    laps = [l for l in laps[1:] if (l.get("distance") or 0) > 500]
    if sort_class:
        easy = sorted(l.get("average_watts") or 0 for l in laps[:NEUTRAL_LAPS])
        base = easy[len(easy) // 2]
        start = next((i for i, l in enumerate(laps) if i >= NEUTRAL_LAPS
                      and (l.get("average_watts") or 0) > 1.5 * base), None)
        laps = laps[start:] if start is not None else []
    return laps


def window_stats(streams, t0, t1):
    t, w, d = streams["time"], streams.get("watts") or [], streams.get("distance") or []
    idx = [i for i, s in enumerate(t) if t0 <= s < t1]
    win = [w[i] or 0 for i in idx] if w else []
    avg = sum(win) / len(win) if win else None
    roll = [sum(win[i - 29:i + 1]) / 30 for i in range(29, len(win))]
    np_ = (sum(x ** 4 for x in roll) / len(roll)) ** 0.25 if roll else avg
    km = (d[idx[-1]] - d[idx[0]]) / 1000 if d and idx else None
    return avg, np_, km, t1 - t0


def main(rider, icu, log=print):
    """Points-race rows for one rider (needs their intervals.icu rides to find the rounds)."""
    import build
    conf = rider["ssk_cup"]
    try:
        from datetime import date
        acts = icu.activities(date(min(CUPS), 1, 1), date.today())
    except Exception as e:
        log(f"{rider['id']}: SSK Cup skipped: {e}")
        return None
    out = []
    for a in sorted(acts, key=lambda a: a["start_date_local"]):
        m = re.search(r"ssk cup\s*#?\s*(\d+)", a.get("name") or "", re.I)
        year = int(a["start_date_local"][:4])
        if not m or a.get("type") not in sync.RIDE_TYPES or year not in CUPS:
            continue
        n = int(m.group(1))
        sort_class = n in set(conf.get("rode_sort") or [])
        k = f"ssk:{a['id']}:{int(sort_class)}"
        if k not in build.METRICS:
            fr = icu.s.get(f"{sync.INTERVALS}/activity/{a['id']}", params={"intervals": "true"})
            fr.raise_for_status()
            full = fr.json()
            laps = race_laps(full.get("icu_intervals") or [], sort_class)
            stats = [None, None, None, None]
            if laps:
                t0 = laps[0]["start_time"]
                t1 = laps[-1]["start_time"] + laps[-1]["elapsed_time"]
                stats = list(window_stats(icu.streams(a["id"], STREAMS_DIR), t0, t1))
            build.METRICS[k] = [len(laps)] + stats
        nlaps, avg, np_, km, secs = build.METRICS[k]
        row = {"Race": f"SSK Cup {n}", "Date": a["start_date_local"][:10],
               "Class": "Sort klasse" if sort_class else "", "Placement": "", "Riders in class": "",
               "Points": "", "Winner points": ""}
        res = None if sort_class else class_result(year, n, conf["name"])
        if res:
            row.update(dict(zip(("Class", "Placement", "Riders in class", "Points", "Winner points"), res)))
        row.update({
            "Race laps": nlaps, "Race time": f"{secs // 60}:{secs % 60:02d}" if secs else "",
            "Distance (km)": f"{km:.1f}" if km else "",
            "Average speed (km/h)": f"{km / secs * 3600:.1f}" if km and secs else "",
            "Average Power": round(avg) if avg else "", "Normalized Power": round(np_) if np_ else "",
            "raceresult": page(year), "intervals.icu activity": f"https://intervals.icu/activities/{a['id']}",
            "Note": (f"rode Sort klasse, dropped after {nlaps} laps (not in its results list); " if sort_class else "")
                    + "power, speed and time over the race laps only",
        })
        out.append(row)
    build.save_metrics()
    return out


def write_csv(rows, dst):
    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
