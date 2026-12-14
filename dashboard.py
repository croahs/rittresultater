"""Row shaping for export_web.py: the sheet, points races and rivals.json as the web app reads them."""
import csv
import json
import re

import sync


def series_key(name):
    """'Tysværrittet 2025' and 'Tysværrittet' are the same race in different years."""
    return re.sub(r"\s+20\d\d$", "", name).strip().lower()


def rows(path):
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = sync.parse_date(r["Date"])
            num = lambda k: float(r[k]) if r.get(k) else None
            ival = lambda k: int(r[k]) if (r.get(k) or "").strip().isdigit() else None
            out.append({
                "name": re.sub(r"\s+20\d\d$", "", r["Race"]),
                "key": series_key(r["Race"]),
                "date": d.isoformat(), "year": d.year,
                "type": r["Type"],
                "place": ival("Placement in class"),
                "field": ival("Class participants (not officials or DNS, DNF included)"),
                "top": num("Percentile in class"),
                "behind": num("% behind winner"),
                "np": num("Normalized Power"), "ap": num("Average Power"),
                "speed": num("Average speed (km/h)"),
                "km": num("Distance (km)"), "climb": num("Elevation gain (m)"),
                "time": r["Time"], "winner": r["Class winner"],
                "age_class": r.get("Age class", ""),
                "age_place": ival("Age class placement"),
                "age_n": ival("Age class participants"),
                "uci_class": r.get("UCI class", ""),
                "uci_place": ival("UCI class placement"),
                "uci_n": ival("UCI class participants"),
                "turritt": r.get("Turritt", "") or r.get("EQ Timing", "") or r.get("raceresult", ""),
                "icu": r.get("intervals.icu activity", ""),
            })
    return out


def points_rows(path):
    try:
        with open(path, newline="", encoding="utf-8") as f:
            return [{"name": r["Race"], "date": r["Date"], "cls": r["Class"], "place": r["Placement"],
                     "n": r["Riders in class"], "pts": r["Points"], "win": r["Winner points"],
                     "laps": r["Race laps"], "time": r["Race time"], "speed": r["Average speed (km/h)"],
                     "np": r["Normalized Power"], "ap": r["Average Power"], "note": r["Note"],
                     "icu": r["intervals.icu activity"]} for r in csv.DictReader(f)]
    except OSError:
        return []


def rivals_payload(path):
    """Compact rivals.json for the page: every opponent with meetings as short arrays, plus the insights."""
    try:
        with open(path, encoding="utf-8") as f:
            r = json.load(f)
    except OSError:
        return {}
    iso = lambda d: f"20{d[6:8]}-{d[3:5]}-{d[0:2]}"  # "14.09.25" -> "2025-09-14"
    opps = [[o["turritt_id"], o["name"], o["club"], o["wins"], o["losses"], o["median_gap_pct"],
             [[re.sub(r"\s+20\d\d$", "", m["race"]), iso(m["date"]), m["type"], m["result"][0],
               m["gap_s"], m["gap_pct"], m["places"],
               m.get("my_class"), m.get("their_class"), int(m.get("same_class", True))] for m in o["meetings"]]]
            for o in r["opponents"]]
    ins = {k: v for k, v in r["insights"].items() if k != "gap_curves"}
    ins["closest"] = r["rivals"][:10]
    return {"opponents": opps, "insights": ins}
