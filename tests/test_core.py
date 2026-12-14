import csv
import json
import os
import tempfile
import unittest
from unittest import mock

import birken
import build
import dashboard
import eqtiming
import raceresult
import rivals
import sskcup
import sync
import turritt
import update


class TestRivalsCore(unittest.TestCase):
    def test_changed_counts_all_non_dnf_when_b_empty(self):
        old = [
            (["1", "1", "r1", "A", "", "Me", "", "Club", "M30-39", "3600"], None),
            (["2", "2", "r2", "A", "", "Opp1", "", "Club", "M30-39", "3700"], None),
            (["3", "3", "r3", "A", "", "Opp2", "", "Club", "M30-39", "3800"], None),
            (["99", "", "r4", "A", "", "DnfOpp", "", "Club", "M30-39", str(rivals.DNF_TIME)], None),
        ]
        # New pool does not contain r1 at all -> b is {} -> 2 non-DNF opponents lost
        new = [[(["1", "1", "r2", "A", "", "Opp1", "", "Club", "M30-39", "3700"], None)]]
        lost, other = rivals.changed(old, new, {"r1"})
        self.assertEqual(lost, 2)
        self.assertEqual(other, 0)

    def test_women_behind_pct_preserves_zero_and_handles_dnf(self):
        sheet = {
            "Race": "Test Race 2026", "Date": "10.05.26", "Type": "Road",
            "Distance (km)": "50", "Elevation gain (m)": "500", "Turritt": "https://example.com/r",
        }
        cats = [
            (["1", "1", "w1", "K", "", "Ada", "A", "CK", "K30-39", "3600"], "Racer"),
            (["2", "2", "w2", "K", "", "Bea", "B", "CK", "K30-39", "3960"], "Racer"),
            (["", "", "w3", "K", "", "Cia", "C", "CK", "K30-39", str(rivals.DNF_TIME)], "Racer"),
        ]
        ev = rivals._event(sheet, "test1", cats, False)
        ev["sex"] = ["K", "K", "K"]
        ev["women_times"] = [3600, 3960, rivals.DNF_TIME]
        with mock.patch.dict(rivals.SEX, {"w1": "K", "w2": "K", "w3": "K"}, clear=False):
            w1 = rivals.rider_object({"id": "w1", "name": "Ada A", "club": "CK", "age_class": "K30-39", "sex": "K"}, [ev], False)
            w3 = rivals.rider_object({"id": "w3", "name": "Cia C", "club": "CK", "age_class": "K30-39", "sex": "K"}, [ev], False)
        self.assertEqual(w1["results"][0]["women_behind_pct"], 0.0)
        self.assertIsNone(w3["results"][0]["women_behind_pct"])

    def test_all_dnf_class_winner_is_dnf(self):
        sheet = {
            "Race": "All DNF 2026", "Date": "10.05.26", "Type": "Road",
            "Distance (km)": "", "Elevation gain (m)": "", "Turritt": "",
        }
        cats = [
            (["", "", "r1", "A", "", "A", "A", "CK", "M30-39", str(rivals.DNF_TIME)], "Racer"),
            (["", "", "r2", "A", "", "B", "B", "CK", "M30-39", str(rivals.DNF_TIME)], "Racer"),
        ]
        ev = rivals._event(sheet, "dnf1", cats, False)
        _, analysis = rivals.build("r1", [ev], keep=[])
        self.assertEqual(analysis[0]["class_winner"], "DNF")
        self.assertEqual(analysis[0]["behind_class_winner_pct"], "")


class TestSyncCore(unittest.TestCase):
    def test_race_window_guards_empty_and_zero(self):
        self.assertIsNone(sync.race_window({"time": [], "watts": [], "distance": []}, 60))
        self.assertIsNone(sync.race_window({"time": [0, 1, 2], "watts": [200, 200, 200], "distance": [0, 10, 20]}, 0))
        self.assertIsNone(sync.race_window({"time": [0, 1, 2], "watts": [200, 200, 200], "distance": [0, 10, 20]}, -5))
        res = sync.race_window({"time": [0, 1, 2, 3], "watts": [200, 200, 300, 300], "distance": [0, 5, 20, 40]}, 2)
        self.assertIsNotNone(res)
        avg, np_, (s0, s1), metres = res
        self.assertEqual((s0, s1), (2, 4))
        self.assertEqual(avg, 300.0)
        self.assertEqual(metres, 20.0)

    def test_match_guards_zero_time(self):
        acts = [{"id": "1", "type": "Ride", "start_date_local": "2026-05-10T10:00:00", "distance": 50000, "elapsed_time": 3600}]
        race = {"Date": "10.05.26", "Time": "00:00:00", "Distance (km)": "50"}
        best, note = sync.match(race, acts)
        self.assertIsNone(best)
        self.assertIn("no valid race time", note)


class TestBuildAndUpdate(unittest.TestCase):
    def test_build_eq_same_day_dedup_keeps_adjacent_days(self):
        eq_races = [
            {
                "event_id": 100, "stage_id": 1, "name": "Stage 1 2026", "stage": "Stage 1", "group": "",
                "date": "2026-05-10", "class_place": 1, "class_n": 10, "age_class": "M30-39",
                "age_place": 1, "age_n": 5, "time": "01:00:00", "class_winner": "01:00:00",
                "url": "https://live.eqtiming.com/100#result",
            },
            {
                "event_id": 100, "stage_id": 2, "name": "Stage 2 2026", "stage": "Stage 2", "group": "",
                "date": "2026-05-11", "class_place": 2, "class_n": 10, "age_class": "M30-39",
                "age_place": 2, "age_n": 5, "time": "01:05:00", "class_winner": "01:00:00",
                "url": "https://live.eqtiming.com/100#result",
            },
        ]
        rider = {"id": "test", "name": "Test Rider", "eq_id": 123}
        with mock.patch("eqtiming.races", return_value=eq_races), \
             mock.patch("eqtiming.stage_km", return_value=40.0), \
             mock.patch("registry.races", return_value=[]), \
             mock.patch("registry.load", return_value=[]), \
             mock.patch("build.add_power"):
            rows, _ = build.build_rider(rider, log=lambda *_: None)
        self.assertEqual([r["Date"] for r in rows], ["10.05.26", "11.05.26"])

    def test_update_prev_power_keyed_on_date_and_race(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "rider.csv")
            prev_rows = [
                {"Date": "10.05.26", "Race": "Morning TT", "Average Power": "310", "Normalized Power": "320",
                 "Average speed (km/h)": "42.0", "intervals.icu activity": "https://intervals.icu/activities/1", "Match note": ""},
                {"Date": "10.05.26", "Race": "Afternoon Crit", "Average Power": "280", "Normalized Power": "305",
                 "Average speed (km/h)": "40.0", "intervals.icu activity": "https://intervals.icu/activities/2", "Match note": ""},
            ]
            with open(csv_path, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=build.CSV_COLS, extrasaction="ignore")
                w.writeheader()
                w.writerows(prev_rows)
            new_rows = [
                {"Date": "10.05.26", "Race": "Morning TT", "Time": "00:20:00"},
                {"Date": "10.05.26", "Race": "Evening Race", "Time": "01:00:00"},
            ]
            rider = {"id": "test", "name": "Test", "csv": csv_path}
            with mock.patch("build.build_rider", return_value=(new_rows, [])), \
                 mock.patch("update.kermesse_rows", return_value=[]), \
                 mock.patch("update.rider_csv", return_value=csv_path):
                rows, _ = update.run_rider(rider, log=lambda *_: None)
            self.assertEqual(rows[0].get("Average Power"), "310")
            # Ambiguous same-date race must not copy another race's power
            self.assertEqual(rows[1].get("Average Power", ""), "")


class TestPiiAndScrapers(unittest.TestCase):
    def test_eqtiming_is_youth(self):
        for cls in ("G6-9", "J6-9", "M10", "K10", "M11-12", "K11-12", "M13-14", "M15-16", "Menn 15-16",
                    "Aktiv menn 10", "Aktiv kvinner 15-16", "Trim (barn)",
                    # free-form names organisers use (from the harvested lists)
                    "M15/16", "M 11´12", "MK9-10", "M/K 6-9", "Rekrutt 8-9", "Minirekrutt 3-5 år", "Mini7-9",
                    "Sykkelkross, M15-16", "M6-9 (2 km)", "Menn 15-16 Individuell tempo", "Ungdom", "13-16",
                    "Åpen klasse, M13-14", "Kvinne 15 Tur", "U16", "Under 9 år", "Barne - Familie (12 km)",
                    "Gjesterytter11-12", "1-4 klasse", "G0-6", "M12-17",
                    # from the review of 24c3e9e, and the names on the harvest branch it led to
                    "M-15/16 +K junior", "M15-16 + Junior", "Jenter 10 klasse", "U-15", "U-17", "u/16",
                    "Søgne Grand Prix - Åpen klasse <17 år", "Mini", "Trim (mini)", "Mini/Trim", "Barna",
                    "Barnerittet", "Barnetrim", "Barnehelten", "Barnesykkelrittet", "Småbarn", "Rekrut",
                    "1.-3. Klasse", "4. - 6. kl", "G", "J", "Gutter", "10 år", "15/16 år", "Gutter10",
                    "Gutter15/16", "GJ10", "Tempo-15-16", "Gut 10", "Mann 10", "Herre 10", "Dame 10", "M6",
                    # from the review of 2f07fb2
                    "G/J", "Gutter/Jenter", "Gutter og jenter", "M 1-5", "M3-5",
                    # from the review of 1f6716e
                    "Tempo 20 min 10 år", "Alderskategori 13-14", "Tempo 20 min. 10 år",
                    # from the review of 0d0ec29: a class code right after a dot
                    "Kl.M10", "1.M10", "Kl.M15/16", "Kl.U16", "1.U16", "Kl.U-15"):
            self.assertTrue(eqtiming.is_youth(cls), f"expected youth: {cls}")
        for cls in ("M17+", "K17-19", "M 17-19", "M20-24", "K30-39", "M Senior", "K Junior", "Trim kl. 10.00",
                    "U23", "M Junior elite", "Trim 14+", "Menn Mosjon 16 år +", "Herrer 16 år og eldre, 2 runder",
                    "M 15 og oppover", "M10-99", "35K Familieritt 10-99 år", "52.7 km M40-44", "M 1 runde",
                    "Men Pro 1/2/3", "M Ekspress 1", "Pulje 2", "Master M30-34", "Follorittet Tur P1 under 1.55",
                    "2-mans lag menn under 110 år", "Minimax Cycling Team", "Barnes",
                    "Under 3 timer", "Under 4 t", "Under 15 km", "Pulje 2 - 3 til 4 timer", "Menn 3 timer",
                    "Menn 15 mil", "Pulje 1-4", "Startnr 1-20", "Trim kl. 10-12", "Etappe 1-3", "14-15 mai",
                    "40 km 1", "50 km - 2", "M1", "M5", "K4", "Menn 1", "Aktiv 1", "Herrer 2",
                    "Aldersbestemt menn 35-39 (78km)", "M Master <50", "Aktiv menn U-23", "15 år og eldre",
                    "TRIM 11 år og eldre", "Turritt (10 års klasser)", "M70 (70 år og eldre)", "Menn 17 - 75 år",
                    # from the review of 2f07fb2
                    "14-15 august", "14-15. mai", "Menn 10. mai", "1-2 desember", "Turklasse fra og med 16 år",
                    "f.o.m. 16 år", "Min. 16 år", "Aldersgrense 16 år", "Pulje-1-4", "Etappe-1-3",
                    "Startnr: 1-20", "Kategori 1-3", "Jenter/Kvinner", "Menn / Gutter", "Aldersgrense: 16 år", "Min: 16 år",
                    # from the review of a47aa77
                    "Turklasse f.o.m 16 år", "Etappe 2 minimum 16 år", "Pulje 1 minimum 15 år"):
            self.assertFalse(eqtiming.is_youth(cls), f"expected adult: {cls}")

    def test_eqtiming_is_youth_birth_year_class(self):
        """A class by year of birth ("G2003", "G2003-2004") counts by the age the youngest turns in the race
        year; without the year, any class with a birth year counts (none is an adult class in the data)."""
        for cls, year in (("G2003", 2015), ("J2008", 2020), ("M2005", 2018), ("Gutter 2010", 2024), ("G2003", None),
                          ("M1980", None), ("G2003-2004", 2020), ("G2009/2010", 2026), ("Rakettlaget 2013-2014", 2026),
                          ("G2010-2009", 2026), ("Rakettlaget 2013 TIL 2014", 2026)):
            self.assertTrue(eqtiming.is_youth(cls, year), f"expected youth: {cls} in {year}")
        for cls, year in (("G2003", 2020), ("M1980", 2020), ("Menn 2024", 2024), ("ML2024", 2024), ("M30-34", 2020),
                          ("K2010", 2010), ("Rakettlaget 2013-2014", None), ("Sesong 2023-2024", 2024),
                          ("Vintercup 2024-2025", 2026), ("Jubileum 2015-2025", 2026), ("1940-2010", 2026)):
            self.assertFalse(eqtiming.is_youth(cls, year), f"expected adult: {cls} in {year}")
        self.assertTrue(eqtiming.is_youth_name("Resultater|G2010", 2020))
        self.assertFalse(eqtiming.is_youth_name("Online|RITT4 2024", 2024))
        self.assertFalse(eqtiming.is_youth_name("Resultater|Rakettlaget 2013-2014", 2026))  # bare years: not in list names

    def test_eqtiming_is_youth_row_by_stage(self):
        """A class that says nothing of age (Trim, Familie, none) takes its stage's age: "Barneritt"."""
        for cls, stage in (("Trim", "Barneritt"), ("Familie ", "Barnehelten"), ("", "Mosjøen Sti 6-9år 1,6km"),
                           ("Utenfor konkurranse", "Fellesstart M 15-16"), ("M15-16", "Ritt"),
                           # a number that is no age (distance, wave, start time, team size) says nothing either
                           ("Trim 27 km", "Landsbyens ungdomsritt 27"), ("Familie 1,6 km", "Barnehelten"),
                           ("Pulje 1", "Barneritt"), ("Trim kl. 10.00", "Barneritt"), ("1. klasse", "Barneritt"),
                           ("2`er lag", "Barneritt")):
            self.assertTrue(eqtiming.is_youth_row(cls, stage, 2020), f"expected youth: {cls} in {stage}")
        for cls, stage in (("K Junior", "M15-16/K-Junior"), ("Herre 60 km", "Halvhelten 56 km / Ungdomshelten M15 og M16"),
                           ("M Ekspress 1", "M15-16/MK Ekspress 1"), ("Trim Menn", "Barn 11 km"), ("Trim", "Turritt 50 km"),
                           ("Trim", None), ("M17-29", "K15-16/K Sport"), ("K 19+ åpen", "4 runder M/K 15-16 og K17+"),
                           ("M15+ Åpen Klasse", "Heat 1 UngdomsCross/Åpen Klasse"), ("K U21", "M15/16 + KJunior + KU21"),
                           ("M60+", "MK15-16/K-Jun/K17+/M60+"), ("17 år og eldre", "Ungdomsrittet"), ("KJunior", "Ungdom")):
            self.assertFalse(eqtiming.is_youth_row(cls, stage, 2020), f"expected adult: {cls} in {stage}")

    def test_eqtiming_is_youth_name(self):
        """A raceresult list name is youth by words or a class in one of its "|" parts, never by bare numbers."""
        for name in ("01.1 - Results 30/50|02 - Total Ungdom", "Resultater|U16", "02 - Resultater M15-16",
                     "Resultater|Gutter 13-14", "Resultater|Gutter", "Resultater|M10", "02.M15-16", "Resultater|Kl.M10",
                     "02.U16"):
            self.assertTrue(eqtiming.is_youth_name(name), f"expected youth: {name}")
        for name in ("01-02 Resultater", "Online|1 Cup 1", "Online|Ritt 4 12.9. online", "Online|RITT4 2025",
                     "RESULTATLISTE 2025|Resultatliste", "2 - Results|6 Cup 6", "Result Book|09 - Communiqué",
                     "Resultater|M Senior", "Resultater|K30-39", "Resultater|Turklasse f.o.m 16 år"):
            self.assertFalse(eqtiming.is_youth_name(name), f"expected not youth: {name}")

    def test_eqtiming_total_drops_dns_and_youth(self):
        fake_items = [
            {"StatusTekst": "TIME", "AkkumulertTid": 3600000, "Deltaker": {
                "Utover": {"UID": 1, "NavnFormatert": "Adult One"}, "Klasse": {"Navn": "M30-34"}, "Pulje": {"Navn": "P1"}}},
            {"StatusTekst": "DNS", "AkkumulertTid": 0, "Deltaker": {
                "Utover": {"UID": 2, "NavnFormatert": "Dns Two"}, "Klasse": {"Navn": "M30-34"}, "Pulje": {"Navn": "P1"}}},
            {"StatusTekst": "TIME", "AkkumulertTid": 1800000, "Deltaker": {
                "Utover": {"UID": 3, "NavnFormatert": "Kid Three"}, "Klasse": {"Navn": "J6-9"}, "Pulje": {"Navn": "P1"}}},
        ]
        fake_cache = {}
        with mock.patch.object(eqtiming, "_cache", fake_cache), \
             mock.patch.object(eqtiming, "stage_laps", return_value={"1": 0}), \
             mock.patch.object(eqtiming, "_get", return_value={"Items": fake_items}), \
             mock.patch.object(eqtiming, "_save"):
            eqtiming._total(999999, 1)
        self.assertEqual(len(fake_cache["named:999999:1"]), 1)
        self.assertEqual(fake_cache["named:999999:1"][0][0], 1)
        self.assertEqual(len(fake_cache["results:999999:1"]), 1)

    def test_birken_stores_bucket_only_and_rejects_duplicate_names(self):
        fake_cache = {
            "list:9999": [
                ["1", "Ola Nordmann", "CK A", "M30", "3:00:00", "rid1"],
                ["2", "Ola Nordmann", "CK B", "M40", "3:10:00", "rid2"],
                ["3", "Kari Hansen", "CK C", "K30", "3:20:00", "rid3"],
            ],
        }
        with mock.patch.object(birken, "_cache", fake_cache), \
             mock.patch.object(birken, "_get", return_value=json.dumps([{"Alder": 37}])), \
             mock.patch.object(birken, "_save"):
            bucket = birken.uci_for("rid3", "K30", 2026)
            self.assertEqual(bucket, "K35-39")
            self.assertEqual(fake_cache.get("uci:rid3"), "K35-39")
            self.assertNotIn("age:rid3", fake_cache)
            # Duplicate name must return [] instead of guessing
            entry = {"event": 9999, "name": "Test Birken 2026", "date": "2026-08-29"}
            self.assertEqual(birken.races(entry, "Ola Nordmann"), [])

    def test_sskcup_fold_matches_raceresult_punctuation(self):
        self.assertEqual(sskcup.fold("SKAILAND, Odd."), raceresult.fold("SKAILAND, Odd."))

    def test_dashboard_handles_dnf_and_uci_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "r.csv")
            with open(p, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=build.CSV_COLS)
                w.writeheader()
                w.writerow({
                    "Race": "GravelBirken 2026", "Date": "29.08.26", "Type": "Gravel",
                    "Placement in class": "", "Class participants (not officials or DNS, DNF included)": "100",
                    "Time": "DNF", "Class winner": "03:00:00",
                    "UCI class": "M35-39", "UCI class placement": "12", "UCI class participants": "80",
                })
            rows = dashboard.rows(p)
            self.assertIsNone(rows[0]["place"])
            self.assertEqual(rows[0]["uci_class"], "M35-39")
            self.assertEqual(rows[0]["uci_place"], 12)
            self.assertEqual(rows[0]["uci_n"], 80)

    def test_turritt_excludes_dns_and_funksjonaer(self):
        self.assertFalse(turritt._counts(["99998", "", "1", "Pulje 1", "", "A", "B", "CK", "M30-39", "359990"]))
        self.assertFalse(turritt._counts(["1", "", "1", "Funksjonærritt", "", "A", "B", "CK", "M30-39", "3600"]))


if __name__ == "__main__":
    unittest.main()
