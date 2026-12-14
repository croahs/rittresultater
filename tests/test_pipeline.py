"""Data-safety tests for the pipeline (build, update, caches). No requests: sources are mocked."""
import csv
import datetime
import os
import tempfile
import unittest
from unittest import mock

import build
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


if __name__ == "__main__":
    unittest.main()
