"""Data-safety tests for the pipeline (build, update, caches). No requests: sources are mocked."""
import csv
import datetime
import os
import tempfile
import unittest
from unittest import mock

import requests

import build
import eqtiming
import fetch_queue
import sync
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


if __name__ == "__main__":
    unittest.main()
