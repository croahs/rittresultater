"""Data-safety tests for the pipeline (build, update, caches). No requests: sources are mocked."""
import csv
import datetime
import json
import os
import tempfile
import unittest
from unittest import mock

import requests

import build
import eqtiming
import fetch_queue
import harvest
import jsonio
import raceresult
import riderids
import sskcup
import sync
import ultimate
import update


def _quiet(*_):
    pass


class TestTurrittDnf(unittest.TestCase):
    def test_sheet_row_matched_by_turritt_dnf_builds(self):
        """A sheet race the rider DNF'd on Turritt (empty place) must not kill the build."""
        with tempfile.TemporaryDirectory() as tmp:
            sheet = os.path.join(tmp, "sheet.csv")
            with open(sheet, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=sync.COLS)
                w.writeheader()
                w.writerow({"Race": "Testritt 2026", "Date": "10.05.26", "Type": "Road", "Time": "01:10:00",
                            "Placement in class": "5", build.C_N: "10", "Overall placement": "6", build.O_N: "12",
                            "Class winner": "01:00:00", "Distance (km)": "50"})
            dnf = {"turritt_race_id": "900", "turritt_name": "Testritt", "date": datetime.date(2026, 5, 10),
                   "distance_km": 50.0, "time": "DNF", "class_place": "", "class_n": 10, "overall_place": "",
                   "overall_n": 12, "class_winner": "01:00:00", "age_class": "M30-39"}
            rider = {"id": "t", "name": "Test Rider", "turritt_id": "42", "sheet": sheet}
            with mock.patch("turritt.find_rider", return_value="7"), \
                 mock.patch("turritt.rider_races", return_value=[("900", 2026)]), \
                 mock.patch("turritt.one_off_races", return_value=[]), \
                 mock.patch("turritt.race_row", return_value=dnf), \
                 mock.patch("registry.races", return_value=[]), \
                 mock.patch("registry.load", return_value=[]), \
                 mock.patch("build.add_power"):
                rows, _ = build.build_rider(rider, log=_quiet)
        self.assertEqual(rows[0]["Time"], "DNF")
        self.assertEqual(rows[0]["Percentile in class"], "")
        self.assertEqual(rows[0]["Overall percentile"], "")
        out = update.race_json({"id": "t"}, rows[0])
        self.assertIsNone(out["class_place"])
        self.assertIsNone(out["time_s"])


class TestSourceFailureFailsLoudly(unittest.TestCase):
    """A timer that doesn't answer must fail the rider's build, never shrink their races."""

    def test_eq_history_failure_raises(self):
        rider = {"id": "t", "name": "Test Rider", "eq_id": 123}
        with mock.patch("eqtiming.races", side_effect=requests.ConnectionError("down")), \
             mock.patch("registry.races", return_value=[]), \
             mock.patch("registry.load", return_value=[]), \
             mock.patch("build.add_power"):
            with self.assertRaises(requests.ConnectionError):
                build.build_rider(rider, log=_quiet)

    def test_kermesse_failure_raises(self):
        rider = {"id": "t", "name": "Test Rider", "eq_id": 123}
        with mock.patch("eqtiming.points_races", side_effect=requests.ConnectionError("down")):
            with self.assertRaises(requests.ConnectionError):
                update.kermesse_rows(rider, _quiet)

    def test_kermesse_spent_budget_is_skipped(self):
        """fetch_queue's per-request list budget is a deliberate limit, not a failure."""
        rider = {"id": "t", "name": "Test Rider", "eq_id": 123}
        with mock.patch("eqtiming.points_races", side_effect=eqtiming.BudgetSpent("Startlist/1")):
            self.assertEqual(update.kermesse_rows(rider, _quiet), [])

    def test_failed_rider_writes_no_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.csv")
            rider = {"id": "t", "name": "Test Rider", "eq_id": 123, "csv": path}
            rows = [{"Date": "10.05.26", "Race": "A", "Time": "01:00:00"}]
            with mock.patch("build.build_rider", return_value=(rows, [])), \
                 mock.patch("update.rider_csv", return_value=path), \
                 mock.patch("eqtiming.points_races", side_effect=requests.ConnectionError("down")):
                with self.assertRaises(requests.ConnectionError):
                    update.run_rider(rider, _quiet)
            self.assertFalse(os.path.exists(path))

    def test_queue_eq_search_failure_raises(self):
        """Building a queued rider without their EQ id would commit them with races missing."""
        with mock.patch("eqtiming._get", side_effect=requests.ConnectionError("down")):
            with self.assertRaises(requests.ConnectionError):
                fetch_queue.eq_id_for("Test Rider")


class TestJsonFiles(unittest.TestCase):
    def test_missing_file_gives_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(jsonio.load(os.path.join(tmp, "none.json"), {"x": 1}), {"x": 1})

    def test_truncated_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "cut.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"riders": {"r1": {"name": "A')
            with self.assertRaises(ValueError):
                jsonio.load(p, {})

    def test_truncated_aliases_raise_instead_of_reassigning_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "aliases.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"next": 3, "riders": {"r1": {"name": "A')
            with mock.patch.object(riderids, "ALIASES", p):
                with self.assertRaises(ValueError):
                    riderids.load()

    def test_dump_is_atomic_and_keeps_formatting(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "sub", "f.json")
            obj = {"b": "ø", "a": [1, 2]}
            jsonio.dump(p, obj, end="\n", ensure_ascii=False, indent=1)
            with open(p, encoding="utf-8") as f:
                self.assertEqual(f.read(), json.dumps(obj, ensure_ascii=False, indent=1) + "\n")
            self.assertEqual(os.listdir(os.path.dirname(p)), ["f.json"])

    def test_failed_write_keeps_old_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "f.json")
            jsonio.dump(p, {"a": 1})
            with self.assertRaises(TypeError):
                jsonio.dump(p, {"a": object()})
            self.assertEqual(jsonio.load(p), {"a": 1})

    def test_gzip_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "f.json.gz")
            jsonio.dump(p, {"a": "æ"}, ensure_ascii=False, separators=(",", ":"))
            self.assertEqual(jsonio.load(p), {"a": "æ"})


class TestSskCupYears(unittest.TestCase):
    def _main(self, start_date):
        act = {"id": "a1", "name": "SSK Cup 2", "type": "Ride", "start_date_local": start_date}
        icu = mock.Mock()
        icu.activities.return_value = [act]
        icu.s.get.return_value.json.return_value = {"icu_intervals": []}
        rider = {"id": "t", "ssk_cup": {"name": "NOBODY Test"}}
        with mock.patch.dict(build.METRICS, {}, clear=False), mock.patch("build.save_metrics"):
            build.METRICS.pop("ssk:a1:0", None)
            return sskcup.main(rider, icu, _quiet)

    def test_activity_in_a_year_without_a_cup_is_not_matched(self):
        """'SSK Cup 2' in 2027 must not get 2026's round 2 (only 2026 is configured)."""
        self.assertEqual(self._main("2027-05-19T18:00:00"), [])

    def test_activity_in_a_configured_year_is_matched(self):
        rows = self._main("2026-05-20T18:00:00")
        self.assertEqual([r["Race"] for r in rows], ["SSK Cup 2"])

    def test_race_id_and_dates_unchanged_for_2026(self):
        row = {"Race": "SSK Cup 2", "Date": "2026-05-20", "Class": "", "Placement": "", "Riders in class": "",
               "Points": "", "Winner points": "", "Race laps": "", "Race time": "", "Distance (km)": "",
               "Average speed (km/h)": "", "Average Power": "", "Normalized Power": "", "Note": "",
               "intervals.icu activity": ""}
        self.assertEqual(update.points_json({"id": "t"}, row)["race_id"], "raceresult:391696:cup2")
        self.assertEqual(sskcup.round_date(2026, 2), ("2026-05-20", True))
        self.assertEqual(sskcup.round_date(2025, 1), ("2025-04-23", True))


class TestHarvestYouth(unittest.TestCase):
    """The harvest branch is public: rows of riders under 17 are never stored (eqtiming.is_youth)."""

    def test_eq_lists_drop_under_17_like_eqtiming(self):
        item = lambda uid, cls: {"StatusTekst": "TIME", "AkkumulertTid": 3600000, "Deltaker": {
            "Utover": {"UID": uid, "NavnFormatert": f"Rider {uid}"}, "Klasse": {"Navn": cls}, "Pulje": {"Navn": "P1"}}}
        replies = [{"Etapper": {"1": {"Navn": "Ritt", "Runder": 0}}},
                   {"Items": [item(1, "M30-34"), item(2, "G13-14"), item(3, "Trim (barn)"), item(4, "K17-19"),
                              item(5, "M15/16"), item(6, "G2010"), item(7, "J2009"), item(8, "M1990")]}]
        with mock.patch.object(harvest, "_get", side_effect=replies):
            got = harvest.without_youth("eq", harvest.eq_event(555), 2026)
        self.assertEqual([r[0] for r in got["1"]["rows"]], [1, 4, 7, 8])  # J2009 turns 17 in 2026
        self.assertEqual(got["1"]["name"], "Ritt")

    def test_eq_rows_without_an_age_take_their_stage(self):
        lists = {"1": {"name": "Barneritt", "km": None, "laps": 0, "rows": [[1, "x", "TIME", "Trim"], [2, "x", "TIME", "M40-49"]]},
                 "2": {"name": "Turritt", "km": None, "laps": 0, "rows": [[3, "x", "TIME", "Trim"]]}}
        got = harvest.without_youth("eq", lists, 2015)
        self.assertEqual([r[0] for st in got.values() for r in st["rows"]], [2, 3])

    def test_rr_lists_drop_under_17_by_group_class_column_or_birth_year(self):
        fields = ["BIB", "DisplayName", "AGEGROUP.NAMESHORT", "YEAR"]
        lists = {"Resultater": {"fields": fields, "groups": {
            "#1_Tempo 10 km / #9_M15-16": [[1, "A", "M15-16", "2010"]],
            "#1_Tempo 10 km / #2_Menn Senior": [[2, "B", "M Senior", "1990"], [3, "C", "M13-14", ""],
                                                [4, "D", "", "2012"], [5, "E", "", "2009"], [6, "F"]]}}}
        got = harvest.without_youth("rr", lists, 2026)["Resultater"]
        self.assertEqual(got["fields"], fields)
        self.assertEqual(got["groups"]["#1_Tempo 10 km / #9_M15-16"], [])
        # 2009 is 17 in 2026; a row whose columns don't line up is judged by its group only
        self.assertEqual([r[0] for r in got["groups"]["#1_Tempo 10 km / #2_Menn Senior"]], [2, 5, 6])

    def test_rr_nested_groups_age_column_list_name_and_bracketed_year(self):
        """Groups nested a level deeper than rr_event flattened (101 such on the branch) are flattened,
        not mangled; an AGE column, a youth list name and a padded [YEAR] each drop the row."""
        lists = {"Results|Class": {"fields": ["BIB", "[YEAR]", "AGE"], "groups": {
                     "#1_Ritt": {"#1_Menn": [[1, "1990", "36"], [2, " 2012 ", ""]], "#2_Kvinner": [[3, "", "15"]]}}},
                 "01.1 - Results 30/50|02 - Total Ungdom": {"fields": ["BIB"], "groups": {"": [[4]]}}}
        got = harvest.without_youth("rr", lists, 2026)
        self.assertEqual(got["Results|Class"]["groups"], {"#1_Ritt / #1_Menn": [[1, "1990", "36"]], "#1_Ritt / #2_Kvinner": []})
        self.assertEqual(got["01.1 - Results 30/50|02 - Total Ungdom"]["groups"], {"": []})
        with self.assertRaises(ValueError):
            harvest.without_youth("ultimate", {}, 2026)

    def test_rr_year_over_age_no_zero_age_one_group_name_and_numbered_list_name(self):
        """YEAR (the age turned this year) wins over a chronological AGE; an age of 0 or less is a
        missing birth date; " / " inside one group name is not a level; a list name counts by its
        words or a youth class, never by bare numbers (menu numbers, dates and cup rounds)."""
        lists = {"Results": {"fields": ["BIB", "YEAR", "AGE"], "groups": {
                     "#1_Ritt / #2_Menn": [[1, "2009", "16"], [2, "", "0"], [3, "2026", ""], [4, "", "15"],
                                           [5, "2012", "30"], [6, "2027", ""], [10, "2026", "15"]],
                     "#1_Jenter / Kvinner": [[7, "1990", ""]], "#1_Ritt / #3_Gutter": [[8, "1990", ""]]}},
                 "01-02 Resultater": {"fields": ["BIB"], "groups": {"#1_Senior": [[9]]}},
                 "Twice": {"fields": ["BIB", "[YEAR]", "YEAR"], "groups": {"#1_Menn": [[11, "2012", ""]]}}}
        got = harvest.without_youth("rr", lists, 2026)
        groups = got["Results"]["groups"]
        self.assertEqual([r[0] for r in groups["#1_Ritt / #2_Menn"]], [1, 2, 3, 6])
        self.assertEqual(groups["#1_Jenter / Kvinner"], [[7, "1990", ""]])
        self.assertEqual(groups["#1_Ritt / #3_Gutter"], [])
        self.assertEqual(got["01-02 Resultater"]["groups"], {"#1_Senior": [[9]]})
        self.assertEqual(got["Twice"]["groups"], {"#1_Menn": []})  # a repeated column doesn't hide the first

    def test_rr_event_flattens_every_level(self):
        replies = [{"lists": [{"Name": "Resultater", "Contest": "0"}], "server": "s", "key": "k"},
                   {"DataFields": ["BIB"], "data": {"#1_A": {"#1_B": {"#1_C": [[1]]}}, "#2_D": [[2]]}}]
        with mock.patch.object(harvest, "_get", side_effect=replies):
            got = harvest.rr_event(1)
        self.assertEqual(got["Resultater"]["groups"], {"#1_A / #1_B / #1_C": [[1]], "#2_D": [[2]]})

    def test_fetch_and_scrub_store_no_youth(self):
        rows = lambda: [[1, "A", "C", "M40-44", "TIME", 1, "P", 1], [2, "B", "C", "Rekrutt 8-9", "TIME", 1, "P", 1]]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(harvest, "DIR", d), \
                mock.patch.object(harvest, "CALENDAR", os.path.join(d, "calendar.json")):
            jsonio.dump(harvest.CALENDAR, {"years": {}, "events": {"eq:7": {"name": "R", "date": "2020-05-01"}}})
            with mock.patch.object(harvest, "eq_event", return_value={"1": {"name": "", "km": None, "laps": 0, "rows": rows()}}):
                harvest.fetch_lists(1, log=lambda *a: None)
            self.assertEqual([r[0] for r in harvest.lists("eq:7", "2020-05-01")["1"]["rows"]], [1])
            old = os.path.join(d, "eq", "2019", "8.json.gz")
            harvest._dump(old, {"1": {"name": "", "km": None, "laps": 0, "rows": rows()}})
            rr = os.path.join(d, "rr", "2019", "9.json.gz")
            harvest._dump(rr, {"L": {"fields": ["BIB"], "groups": {"#1_M13-14": [[5]], "#2_Senior": [[6]]}}})
            nested = os.path.join(d, "rr", "2019", "10.json.gz")  # no youth, but nested and an empty group
            harvest._dump(nested, {"L": {"fields": ["BIB"], "groups": {"#1_A": {"#1_Senior": [[7]]}, "#2_B": None}}})
            for stray in (os.path.join(d, "eq", ".gitkeep"), os.path.join(d, "eq", "2019", "notes.txt")):
                open(stray, "w").close()
            self.assertEqual(harvest.scrub(log=lambda *a: None), (3, 2))
            self.assertEqual([r[0] for r in jsonio.load(old)["1"]["rows"]], [1])
            self.assertEqual(jsonio.load(rr)["L"]["groups"], {"#1_M13-14": [], "#2_Senior": [[6]]})
            self.assertEqual(jsonio.load(nested)["L"]["groups"], {"#1_A / #1_Senior": [[7]], "#2_B": []})
            self.assertEqual(harvest.scrub(log=lambda *a: None), (0, 0))


class TestSameNameRiders(unittest.TestCase):
    """Two riders with one name can't be told apart by name: neither is taken (as birken.races)."""

    def test_ultimate_duplicate_name_matches_nobody(self):
        rows = [["1", "Ola Nordmann", "CK A", "M40", "3:00:00"], ["2", "Ola Nordmann", "CK B", "M50", "3:10:00"],
                ["3", "Kari Hansen", "CK C", "K40", "3:20:00"]]
        entry = {"event": 1, "name": "Test 2026", "date": "2026-06-01"}
        with mock.patch.object(ultimate, "result_list", return_value=rows):
            self.assertEqual(ultimate.races(entry, "Ola Nordmann"), [])
            self.assertEqual(ultimate.races(entry, "Kari Hansen")[0]["class_place"], 3)

    def test_raceresult_duplicate_name_matches_nobody(self):
        lists = {"M40": [["1", "NORDMANN Ola", "03:00:00"]], "M50": [["1", "NORDMANN Ola", "03:10:00"]],
                 "K40": [["1", "HANSEN Kari", "03:20:00"]]}
        entry = {"event": 1, "name": "Test 2026", "date": "2026-06-01"}
        with mock.patch.object(raceresult, "result_list", return_value=lists):
            self.assertEqual(raceresult.races(entry, "Ola Nordmann"), [])
            self.assertEqual([r["stage"] for r in raceresult.races(entry, "Kari Hansen")], ["K40"])

    def test_raceresult_dns_namesake_does_not_hide_a_finisher(self):
        lists = {"M40": [["1", "NORDMANN Ola", "03:00:00"]], "M50": [["DNS", "NORDMANN Ola", ""]]}
        entry = {"event": 1, "name": "Test 2026", "date": "2026-06-01"}
        with mock.patch.object(raceresult, "result_list", return_value=lists):
            self.assertEqual([r["stage"] for r in raceresult.races(entry, "Ola Nordmann")], ["M40"])

    def test_eqtiming_duplicate_name_matches_only_by_id(self):
        rows = [[11, "Ola Nordmann", "CK A", "M40-44", "TIME", 3600000, "P1"],
                [12, "Ola Nordmann", "CK B", "M50-54", "TIME", 3700000, "P1"]]
        entry = {"event": 1, "name": "Test 2026", "date": "2026-06-01"}
        with mock.patch.object(eqtiming, "event_stages", return_value=[(1, "Ritt")]), \
             mock.patch.object(eqtiming, "named_list", return_value=rows), \
             mock.patch.object(eqtiming, "stage_km", return_value=None):
            self.assertEqual(eqtiming.registry_races(entry, "Ola Nordmann"), [])
            self.assertEqual(eqtiming.registry_races(entry, "Ola Nordmann", rider=12)[0]["class_place"], 2)


class TestOneFold(unittest.TestCase):
    def test_sskcup_uses_raceresult_fold(self):
        self.assertIs(sskcup.fold, raceresult.fold)


if __name__ == "__main__":
    unittest.main()
