"""Synthetic v22 boundaries and survival evidence. No private captures required."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

import review


VERSION = "COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,12.1.7"
START = 'ENCOUNTER_START,1,"Boss",1,5'
END = 'ENCOUNTER_END,1,"Boss",1,5,1'
INFO = 'COMBATANT_INFO,Player-1-A,104,[]'
BEAR = 'Player-1-A,"Bear-Realm",0x511,0x0'
ENEMY = 'Creature-7,"Enemy",0,0'
ALLY = 'Player-1-B,"Healer-Realm",0x512,0'


class LocalPanel(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def write(self, records, name="WoWCombatLog-test.txt"):
        path = self.root / name
        path.write_text("".join(f"12/28/2026 10:00:{i:02d}.000  {r}\n"
                                for i, r in enumerate(records)), encoding="utf-8")
        return path

    def test_partial_endings_and_new_version(self):
        for end in (END.replace(",1,", ",2,", 1), "ENCOUNTER_END,1", END[:-1], END[:-1]+"2"):
            with self.subTest(end=end):
                path = self.write([VERSION, START, END, START, end])
                partial, completed = review.latest([path], "boss", None, False)
                self.assertIsNone(partial["end"])
                self.assertTrue(completed["success"])
        path = self.write([VERSION, START, VERSION, END])
        self.assertIsNone(next(review.scan(path, "boss"))["end"])

    def test_key_ignores_nested_boss(self):
        path = self.write([VERSION, 'CHALLENGE_MODE_START,"Place",42,7,10',
                           START, END, 'CHALLENGE_MODE_END,42,0,10,1234'])
        run, = review.latest([path], "key", 1, False)
        self.assertFalse(run["success"])
        self.assertTrue(run["end"])
        self.assertTrue(next(review.scan(path, "boss"))["success"])

    def test_tied_success_needs_scope(self):
        files = [self.write([VERSION, START, END], f"WoWCombatLog-{i}.txt") for i in range(2)]
        self.assertEqual(len(review.latest(files, "boss", None, True)), 2)
        with self.assertRaisesRegex(ValueError, "--index"):
            review.latest(files, "boss", None, False)

    def test_survival_before_first_action(self):
        path = self.write([VERSION, START, INFO,
                           f'SPELL_HEAL,{ALLY},{BEAR},123,"Heal",2,1234,100,0',
                           f'SPELL_PERIODIC_HEAL,{ALLY},{BEAR},124,"HoT",2,500,0,0',
                           f'SWING_DAMAGE,{ENEMY},{BEAR},99999',
                           f'UNIT_DIED,{ENEMY},{BEAR},0,1',
                           END])
        run = next(review.scan(path, "boss"))
        review.extract(run, "Bear-Realm", self.root)
        self.assertEqual(run["casts"], {})
        self.assertEqual(run["guid"], "Player-1-A")
        with (self.root / "events.csv").open(encoding="utf-8") as file:
            events = {int(r["line"]): r["event"] for r in csv.DictReader(file)}
        rows = [json.loads(r) for r in (self.root / "survival.jsonl").read_text().splitlines()]
        self.assertEqual([events[r["line"]] for r in rows], ["SPELL_HEAL", "SPELL_PERIODIC_HEAL", "UNIT_DIED"])
        self.assertEqual(rows[0]["fields"][-3:], ["1234", "100", "0"])
        self.assertEqual(rows[-1]["fields"][-2:], ["0", "1"])
        self.assertEqual(run["coverage"]["local_impacts"], {"SWING_DAMAGE": 1})

    def test_action_without_cast_and_conflicting_recorders(self):
        records = [VERSION, START, INFO, f'SWING_DAMAGE,{BEAR},{ENEMY},200']
        path = self.write(records + [END])
        run = next(review.scan(path, "boss"))
        review.extract(run, None, self.root)
        self.assertEqual(run["name"], "Bear-Realm")
        other = ALLY.replace("0x512", "0x511")
        path = self.write(records + [f'SPELL_CAST_SUCCESS,{other},{ENEMY},123,"Cast",1', END])
        with self.assertRaisesRegex(ValueError, "--player"):
            review.extract(next(review.scan(path, "boss")), None, self.root)

    def test_interrupted_cast_preserves_evidence(self):
        path = self.write([VERSION, START, INFO, f'SPELL_CAST_START,{BEAR},{BEAR},8936,"Regrowth",8',
                           f'SPELL_INTERRUPT,{ENEMY},{BEAR},123,"Kick",1,8936,"Regrowth",8',
                           f'SPELL_CAST_FAILED,{BEAR},{BEAR},8936,"Regrowth",8,"Interrupted"',
                           END])
        run = next(review.scan(path, "boss"))
        review.extract(run, None, self.root)
        rows = [json.loads(r) for r in (self.root / "survival.jsonl").read_text().splitlines()]
        self.assertEqual(rows[0]["fields"][0], "SPELL_CAST_START")
        self.assertEqual(rows[1]["fields"][-3:], ["8936", "Regrowth", "8"])
        self.assertEqual(rows[2]["fields"][-1], "Interrupted")

    def test_name_ambiguity_even_without_second_snapshot(self):
        namesake = ALLY.replace("Healer-Realm", "Bear-Realm")
        path = self.write([VERSION, START, INFO, f'SPELL_HEAL,{namesake},{BEAR},123,"Heal",2,1234', END])
        run = next(review.scan(path, "boss"))
        with self.assertRaisesRegex(ValueError, "--player"):
            review.extract(run, "Bear-Realm", self.root)
        review.extract(run, "Player-1-A", self.root)
        self.assertEqual(run["guid"], "Player-1-A")


if __name__ == "__main__":
    unittest.main()
