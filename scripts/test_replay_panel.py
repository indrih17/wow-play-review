"""Replay invariants for ambiguous ordering, missing boundaries and hit attribution."""
import contextlib
import csv
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import decisions
import wcl

URL = "https://www.warcraftlogs.com/reports/AAAAAAAAAAAAAAAA?fight=2&source=3"
CAST = "SPELL_CAST_SUCCESS"
START = "SPELL_CAST_START"
APPLY = "SPELL_AURA_APPLIED"


class ReplayPanel(unittest.TestCase):
    def play(self, events):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            folder = Path(tmp) / "attempt"
            wcl.normalize(URL, dict(url=URL, fight=2, source=3, rows=events, spec=104), folder)
            report = decisions.replay(folder)
            with (folder / "decisions.csv").open(encoding="utf-8-sig") as f:
                return report, list(csv.DictReader(f))

    def test_resurrection_breaks_state_even_if_death_missing(self):
        report, rows = self.play([
            [100, APPLY, 3, 3, 102558, "Incarnation"],
            [200, CAST, 3, 7, 33917, "Mangle", "", "1", 50, 100],
            [250, "SPELL_DAMAGE", 3, 7, 33917, "Mangle"],
            [300, "SPELL_RESURRECT", 8, 3, 20484, "Rebirth"],
            [1200, CAST, 3, 7, 77758, "Thrash"],
            [1500, "SPELL_AURA_REMOVED", 3, 3, 102558, "Incarnation"]])
        self.assertFalse(report["closed_windows"])
        self.assertEqual(report["interrupted_windows"], [dict(start=.1, end=.3, reason="resurrection")])
        for field in ("Incarnation", "last_power"):
            self.assertEqual(rows[-1][field], "?")
        for field in ("mangle_age_s", "previous_gcd_s", "targets_hit_previous_2s"):
            self.assertEqual(rows[-1][field], "")

    def test_death_batch_is_order_independent(self):
        batch = [[1000, APPLY, 3, 3, 93622, "Gore"],
                 [1000, CAST, 3, 7, 33917, "Mangle", "", "1", 50, 100],
                 [1000, "UNIT_DIED", 8, 3, 0, "Death"]]
        for events in [batch, list(reversed(batch))]:
            _, rows = self.play(events + [[3000, CAST, 3, 7, 77758, "Thrash"]])
            self.assertIn("life-boundary", rows[0]["review"])
            self.assertIn("first-action-after-death", rows[1]["review"])
            self.assertEqual((rows[1]["Gore"], rows[1]["last_power"], rows[1]["mangle_age_s"]),
                             ("?", "?", ""))

    def test_start_same_time_as_cancellation(self):
        for boundary in [[100, "SPELL_INTERRUPT", 7, 3, 1, "Kick"],
                         [100, "UNIT_DIED", 8, 3, 0, "Death"]]:
            pair = [boundary, [100, START, 3, 3, 8936, "Regrowth"]]
            for events in [pair, pair[::-1]]:
                report, rows = self.play(events + [[1500, CAST, 3, 3, 8936, "Regrowth"]])
                self.assertEqual(rows[0]["clock"], CAST)
                self.assertEqual(len(report["unmatched_starts"]), 1)

    def test_superseded_start(self):
        report, rows = self.play([[100, START, 3, 3, 8936, "Regrowth"],
                                  [400, START, 3, 4, 20484, "Rebirth"],
                                  [1200, CAST, 3, 3, 8936, "Regrowth"]])
        self.assertEqual(rows[0]["clock"], CAST)
        self.assertIn("start-intervening-start", rows[0]["review"])
        self.assertEqual(len(report["unmatched_starts"]), 2)

    def test_link_provenance(self):
        _, rows = self.play([[100, START, 3, 3, 8936, "Regrowth"],
                             [400, CAST, 3, 3, 22812, "Barkskin"],
                             [1200, CAST, 3, 3, 8936, "Regrowth"]])
        self.assertEqual((rows[0]["start_line"], rows[0]["line"]), ("1", "3"))
        self.assertEqual(rows[1]["start_line"], "")

    def test_ambiguous_outcome_does_not_count_twice(self):
        _, rows = self.play([[1000, CAST, 3, 7, 77758, "Thrash"],
                             [1005, CAST, 3, 7, 77758, "Thrash"],
                             [1010, "SPELL_DAMAGE", 3, 7, 77758, "Thrash"],
                             [1010, "SPELL_ABSORBED", 3, 8, 77758, "Thrash"]])
        for r in rows:
            self.assertEqual((r["outcome_hits"], r["outcome_absorbed"]), ("", ""))
            self.assertIn("outcome-ambiguous", r["review"])

    def test_single_cast_multiple_targets_inclusive_boundaries(self):
        _, rows = self.play([[985, "SPELL_DAMAGE", 3, 7, 77758, "Thrash"],
                             [1000, CAST, 3, 7, 77758, "Thrash"],
                             [1250, "SPELL_DAMAGE", 3, 8, 77758, "Thrash"]])
        self.assertEqual(rows[0]["outcome_hits"], "2")
        self.assertEqual(rows[0]["targets_hit_previous_2s"], "")

    def test_companions_do_not_cross_resurrection(self):
        _, rows = self.play([[1000, CAST, 3, 7, 93985, "Skull Bash"],
                             [1005, "SPELL_RESURRECT", 8, 3, 20484, "Rebirth"],
                             [1010, CAST, 3, 7, 106839, "Skull Bash"]])
        self.assertEqual(rows[0]["kind"], "unpaired")

    def test_threshold_rounding(self):
        _, rows = self.play([[1000, CAST, 3, 7, 33917, "Mangle"],
                             [1720, CAST, 3, 7, 77758, "Thrash"],
                             [2440, CAST, 3, 7, 33917, "Mangle"],
                             [3160, CAST, 3, 7, 77758, "Thrash"],
                             [3880, CAST, 3, 7, 33917, "Mangle"]])
        self.assertEqual([r["kind"] for r in rows], ["gcd"] * 5)

    def test_self_damage_and_early_outcome_are_not_previous_enemies(self):
        events = [[200, "SPELL_DAMAGE", 3, 3, 123, "Self cost"],
                  [996, "SPELL_DAMAGE", 3, 7, 77758, "Thrash"],
                  [1000, CAST, 3, 7, 77758, "Thrash"],
                  [2000, CAST, 3, 7, 33917, "Mangle"]]
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            folder = Path(tmp) / "attempt"
            wcl.normalize(URL, dict(url=URL, fight=2, source=3, rows=events, spec=104), folder)
            # Use local clock semantics.
            (folder/"review.json").write_text(json.dumps(dict(guid="3",spec=104)))
            decisions.replay(folder)
            with (folder/"decisions.csv").open(encoding="utf-8-sig") as f:
                first, second = csv.DictReader(f)
            self.assertEqual(first["outcome_hits"], "1")
            self.assertEqual((first["targets_hit_previous_2s"], second["targets_hit_previous_2s"]), ("", "1"))

    def test_no_cast_and_source_fingerprints(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            folder = Path(tmp) / "attempt"
            wcl.normalize(URL, dict(url=URL, fight=2, source=3, spec=104,
                                    rows=[[100, "UNIT_DIED", 8, 3, 0, "Death"]]), folder)
            report = decisions.replay(folder)
            self.assertEqual((folder/"decisions.csv").read_bytes(), b"")
            for name in ("review.json", "events.csv", "decisions.csv", "gcd.csv"):
                self.assertEqual(report["files_sha256"][name], hashlib.sha256((folder/name).read_bytes()).hexdigest())
