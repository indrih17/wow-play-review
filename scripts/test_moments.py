"""Exercise decision windows with synthetic healer, death, and WCL timelines."""
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import decisions
import moments
import review
import wcl


URL = "https://www.warcraftlogs.com/reports/AAAAAAAAAAAAAAAA?fight=2&source=3"
HEALER = 'Player-1-H,"Healer",0x511,0'
ALLY = 'Player-1-A,"Ally",0x512,0'
FOE = 'Creature-77,"Caster",0,0'


class MomentReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.result = self.root / "out"
        self.path = self.root / "WoWCombatLog-test.txt"
        self.enter = redirect_stdout(io.StringIO())
        self.enter.__enter__()
        self.addCleanup(self.enter.__exit__, None, None, None)

    def local(self, entries):
        rows = [("00.000","COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,12.1.7"),
                ("01.000",'ENCOUNTER_START,1,"Trial",1,5'),
                ("01.010","COMBATANT_INFO,Player-1-H,257,[]"), *entries,
                ("21.000",'ENCOUNTER_END,1,"Trial",1,5,0')]
        self.path.write_text("".join(f"12/28/2026 10:00:{t}  {r}\n" for t,r in rows))
        run, = review.latest([self.path], "boss", 1, False)
        self.result.mkdir()
        review.extract(run, "Player-1-H", self.result)
        decisions.replay(self.result)

    def linked(self):
        rows = [[100,"SPELL_CAST_START",3,3,8936,"Regrowth"],
                [600,"SPELL_AURA_APPLIED",3,3,93622,"Gore"],
                [1100,"SPELL_CAST_SUCCESS",3,3,8936,"Regrowth"],
                [2000,"SPELL_AURA_REMOVED",3,3,93622,"Gore"],
                [2015,"SPELL_CAST_SUCCESS",3,4,77758,"Thrash"]]
        wcl.normalize(URL,dict(url=URL,source=3,fight=2,spec=104,rows=rows),self.result)
        decisions.replay(self.result)

    def test_context_does_not_bury_death_or_hide_rotation(self):
        rows = [[50,"SPELL_AURA_APPLIED",3,3,5487,"Bear Form"],
                [100,"SPELL_AURA_APPLIED",3,3,93622,"Gore"],
                [1000,"SPELL_CAST_SUCCESS",3,4,77758,"Thrash"],
                [2500,"SPELL_CAST_SUCCESS",3,4,213771,"Swipe"],
                [5000,"UNIT_DIED",4,3,0,"Death"]]
        wcl.normalize(URL,dict(url=URL,source=3,fight=2,spec=104,rows=rows),self.result)
        decisions.replay(self.result)
        data = moments.inspect(self.result)
        self.assertEqual(next(iter(data["leads"])), "UNIT_DIED")
        self.assertEqual(data["context_counts"]["Thrash during Gore"],1)
        self.assertNotIn("Thrash during Gore", data["leads"])
        full = moments.inspect(self.result,include_context=True)
        self.assertEqual(full["leads"]["Swipe during Gore"][0]["seconds"],2.5)
        self.assertEqual(data["abilities"], full["abilities"])
        from rotation import audit
        self.assertIn("Mangle",audit(self.result)["buttons"]["leads"][0]["inspect"])

    def test_decision_time_and_guard(self):
        self.linked()
        episode = moments.inspect(self.result, line=3)
        self.assertEqual(episode["before"], [])
        self.assertEqual(episode["seconds"], .1)
        self.assertEqual(episode["after"][0]["name"], "Gore")
        episode = moments.inspect(self.result, line=5)
        self.assertEqual([r["line"] for r in episode["unordered_at_anchor"]], ["4","5"])
        self.assertEqual(moments.inspect(self.result, at=124)["bounds"], "unknown")

    def test_no_success_and_life_boundary(self):
        self.local([("03.200",f'SPELL_CAST_START,{HEALER},{HEALER},11,"Heal",2'),
                    ("03.500",f'UNIT_DIED,{FOE},{HEALER}'),
                    ("04.300",f'SPELL_RESURRECT,{ALLY},{HEALER},12,"Rescue",2')])
        leads = moments.inspect(self.result)["leads"]
        self.assertEqual(leads["unmatched_start"][0]["seconds"], 2.2)
        episode = moments.inspect(self.result, line=leads["UNIT_DIED"][0]["line"])
        self.assertEqual(episode["before"][0]["event"],"SPELL_CAST_START")
        self.assertEqual(episode["after"], [])
        self.assertEqual(moments.inspect(self.result, at=4)["before"], [])
        self.assertEqual(moments.inspect(self.result, at=17)["evidence"],"no_rows_in_window")
        for t in (124, -1, float("nan")):
            with self.assertRaises(ValueError):
                moments.inspect(self.result, at=t)

    def test_group_scope_and_dispel_result(self):
        self.local([("11.000",f'SPELL_AURA_APPLIED,{FOE},{ALLY},99,"Burn",4,DEBUFF'),
                    ("12.500",f'SPELL_CAST_SUCCESS,{HEALER},{FOE},100,"Strike",1'),
                    ("13.500",f'SPELL_PERIODIC_DAMAGE,{FOE},{ALLY},99,"Burn",4,900'),
                    ("13.600",f'SPELL_DAMAGE,{FOE},{ALLY.replace("1-A","1-AB")},44,"Other",1'),
                    ("14.100",f'SPELL_DISPEL,{HEALER},{ALLY},77,"Cleanse",2,99,"Burn",4,DEBUFF')])
        lead, = moments.inspect(self.result)["leads"]["SPELL_DISPEL"]
        self.assertEqual(lead["seconds"],13.1)
        self.assertEqual(moments.inspect(self.result,at=11.5)["before"], [])
        args = dict(at=11.5,group_log=self.path,unit="Player-1-A")
        episode = moments.inspect(self.result,**args)
        self.assertEqual([e["event"] for e in episode["before"]], ["SPELL_AURA_APPLIED"])
        self.assertEqual(episode["unordered_at_anchor"][0]["classification"],"unknown")
        self.assertEqual([e["event"] for e in episode["after"]], ["SPELL_PERIODIC_DAMAGE","SPELL_DISPEL"])
        self.assertEqual(episode["after"][-1]["affected_id"], "99")
        self.path.write_bytes(self.path.read_bytes().replace(b"Burn",b"Cold"))
        with self.assertRaisesRegex(ValueError,"differs"):
            moments.inspect(self.result,**args)

    def test_local_hit_not_a_precast_cue(self):
        self.local([("03.985",f'SPELL_DAMAGE,{HEALER},{FOE},100,"Strike",1'),
                    ("04.000",f'SPELL_CAST_SUCCESS,{HEALER},{FOE},100,"Strike",1')])
        episode = moments.inspect(self.result, line=4)
        self.assertEqual(episode["before"], [])
        self.assertEqual(len(episode["unordered_at_anchor"]), 2)

    def test_stale_and_unverified(self):
        self.linked()
        with self.assertRaises(ValueError):
            moments.inspect(self.result, at=1, group_log=self.path, unit="Player-1-A")
        with self.assertRaises(ValueError):
            moments.inspect(self.result, line=9000)
        (self.result/"events.csv").write_text("")
        with self.assertRaisesRegex(ValueError,"stale"):
            moments.inspect(self.result, at=1)

if __name__ == "__main__":
    unittest.main()
