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
    def test_eq_event_drops_under_17_like_eqtiming(self):
        """The harvest branch is public: youth rows are dropped as eqtiming._total does."""
        item = lambda uid, cls: {"StatusTekst": "TIME", "AkkumulertTid": 3600000, "Deltaker": {
            "Utover": {"UID": uid, "NavnFormatert": f"Rider {uid}"}, "Klasse": {"Navn": cls}, "Pulje": {"Navn": "P1"}}}
        replies = [{"Etapper": {"1": {"Navn": "Ritt", "Runder": 0}}},
                   {"Items": [item(1, "M30-34"), item(2, "G13-14"), item(3, "Trim (barn)"), item(4, "K17-19")]}]
        with mock.patch.object(harvest, "_get", side_effect=replies):
            got = harvest.eq_event(555)
        self.assertEqual([r[0] for r in got["1"]["rows"]], [1, 4])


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
