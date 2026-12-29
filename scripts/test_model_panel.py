"""Fixture reports only. Never invoke SimC."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import compare


class ComparisonChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for variant in ("baseline", "player", "alternative"):
            (self.root / (variant + ".simc")).write_text(
                "actions=" + ("mangle" if variant == "alternative" else "thrash"))
        (self.root / "options.simc").write_text("desired_targets=1")
        (self.root / "actor.simc").write_text("druid=Review")

    def fake(self, cmd, cwd, **kwargs):
        filename = cmd[-1].split("=")[1]
        alt = filename.startswith("alternative")
        options = dict(iterations=10, desired_targets=1, fight_style="Patchwerk",
                       seed=300 if alt else 100, threads=1, deterministic=True)
        event = dict(name="adds", first=15, saved_duration=7 if alt else 8)
        player = dict(specialization="Guardian Druid", level=90, talents="A"*12,
                      race="tauren", role="tank", dbc={"version_used":"Live"},
                      gear={"head":{"ilevel":350}}, valid_fight_style=True,
                      collected_data={"dps":{"count":10,"mean":102 if alt else 100},
                                      "fight_length":{"mean":60}})
        sim = dict(options=options, raid_events=[event], overrides={}, players=[player])
        if cwd.name == "first":
            (self.root / "actor.simc").write_text("druid=Other")
        if alt:
            if cwd.name == "enemies":
                options["desired_targets"] = 2
            elif cwd.name == "pull":
                event["first"] = 25
            elif cwd.name == "lust":
                sim["overrides"]["bloodlust"] = True
            elif cwd.name == "invalid":
                player["valid_fight_style"] = False
            elif cwd.name == "changed":
                (self.root / "options.simc").write_text("desired_targets=2")
        (cwd / filename).write_text(json.dumps(dict(sim=sim, git_revision="mock")))

    def test_equal_duration_and_actor_are_insufficient(self):
        with patch.object(compare.subprocess, "run", side_effect=self.fake):
            for case in ("enemies", "pull", "lust", "invalid", "changed", "first"):
                with self.subTest(case=case):
                    out = self.root / case
                    with self.assertRaisesRegex(ValueError, "withheld"):
                        compare.compare("stub", self.root, out, 2, 10, 5, variable_length=True)
                    result = json.loads((out / "comparison.json").read_text())
                    self.assertEqual((result["status"], result["contrasts"]), ("blocked", {}))

    def test_final_rng_state_and_sampled_duration_can_differ(self):
        out = self.root / "valid"
        with patch.object(compare.subprocess, "run", side_effect=self.fake), contextlib.redirect_stdout(io.StringIO()):
            compare.compare("stub", self.root, out, 2, 10, 5)
        result = json.loads((out / "comparison.json").read_text())
        self.assertEqual(result["status"], "model_only")
        self.assertEqual(result["contrasts"]["alternative minus player"]["dps"]["mean"], 2)
