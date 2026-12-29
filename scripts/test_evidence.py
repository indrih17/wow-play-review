"""Offline boundary cases for the replay and its evidence sources."""
import contextlib
import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import actor
import check_actor
import compare
import decisions
import rage
import rendered
import review
import wcl

URL = "https://www.warcraftlogs.com/reports/AAAAAAAAAAAAAAAA?fight=2&source=3"
CAST = "SPELL_CAST_SUCCESS"
VERSION = "COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,12.1.7"


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def play(self, events):
        folder = self.root / "replay"
        wcl.normalize(URL, dict(url=URL, fight=2, source=3, rows=events, spec=104), folder)
        report = decisions.replay(folder)
        with (folder/"decisions.csv").open(encoding="utf-8-sig") as f:
            return report, list(csv.DictReader(f))

    def test_death_breaks_pending_cast(self):
        rep, rows = self.play([[100, "SPELL_CAST_START", 3, 5, 8936, "Regrowth"],
                             [300, "UNIT_DIED", 7, 3, 0, "Death"],
                             [4000, "SPELL_RESURRECT", 8, 3, 20484, "Rebirth"],
                             [5000, CAST, 3, 5, 8936, "Regrowth"]])
        self.assertEqual(float(rows[0]["seconds"]), 5)
        self.assertEqual(rep["unmatched_starts"], [dict(seconds=.1, line="1", id="8936")])
        self.assertIn("first-action-after-death", rows[0]["review"])

    def test_real_start_wins_over_estimate(self):
        _, rows = self.play([[100, "SPELL_CAST_START", 3, 5, 8936, "Regrowth"],
                             [250, "SPELL_AURA_APPLIED", 3, 3, 93622, "Gore"],
                             [400, "CAST_START_ESTIMATE", 3, 5, 8936, "Regrowth"],
                             [1500, CAST, 3, 5, 8936, "Regrowth"]])
        self.assertEqual((rows[0]["seconds"], rows[0]["Gore"]), ("0.1", "?"))
        self.assertIn("start-estimate-conflict", rows[0]["review"])

    def test_target_mismatch(self):
        _, rows = self.play([[100, "SPELL_CAST_START", 3, 5, 8936, "Regrowth"],
                             [1200, CAST, 3, 6, 8936, "Regrowth"]])
        self.assertIn("start-target-conflict", rows[0]["review"])
        self.assertEqual(rows[0]["clock"], CAST)

    def test_empty_targets_are_not_a_pair(self):
        rep, _ = self.play([[1000, CAST, 3, "", 93985, "Skull Bash"],
                            [1002, CAST, 3, "", 106839, "Skull Bash"]])
        self.assertEqual(rep["canonical"], 2)

    def test_rage_evidence(self):
        gain = dict(seconds=1, id="77758", event="RAGE_GAIN", source="3", target="3", dose=10)
        for t, values, basis in [
            (1010, [[900,40],[1000,40],[1000,20],[1000,30],[1200,30]], "mixed"),
            (1100, [[900,40],[1000,40],[1200,40]], "stable"),
            (1000, [[900,20],[1000,45],[1000,50],[1200,50]], "conflicting_left_limit")
        ]:
            with self.subTest(basis=basis):
                row = dict(seconds=t/1000, id="6807", Bear=1, kind="gcd")
                report = rage.annotate([row], [gain], "3", [dict(start=0,end=5000,values=values)])
                self.assertEqual((report["timestamp_matches"], report["matched_gains"]), (1,0))
                self.assertEqual(row["rage_basis"], basis)
                if basis != "stable":
                    self.assertEqual(row["rage_before_estimate"], "")

    def test_overlapping_rage_paths(self):
        page = lambda v: dict(start=0, end=2000, values=[[1000,v],[1000,40]])
        with self.assertRaises(ValueError):
            rage.merge([page(20),page(30)])
        self.assertEqual(rage.merge([page(20),page(20)])[0][1000], [20,40])
        clipped = dict(start=1000,end=2000,values=[[1000,40]])
        for pair in ([page(20),clipped],[clipped,page(20)]):
            self.assertEqual(rage.merge(pair)[0][1000], [20,40])
        with self.assertRaises(ValueError):
            rage.merge([dict(clipped,start=900),page(20)])

    def test_form_change_inside_guard(self):
        _, rows = self.play([[100,"SPELL_AURA_APPLIED",3,3,5487,"Bear"],
                             [995,"SPELL_AURA_REMOVED",3,3,5487,"Bear"],
                             [1000,CAST,3,7,33917,"Mangle"]])
        row = rows[0]
        self.assertEqual(row["form_boundary"],"True")
        rage.annotate([row], [], "3", [dict(start=0,end=2000,values=[[900,40],[1200,40]])])
        self.assertEqual((row["rage_basis"],row["rage_before_estimate"]),("form",""))

    def batch(self, kind, pages, view=None, **kw):
        return dict(url=URL,kind=kind,pages=pages,terminal=True,view=URL+"&type="+(view or kind),**kw)

    def capture(self, *extras, casts=None, spell="33917"):
        streams = [
            self.batch("summary",[dict(deaths="No data")]),
            self.batch("counts",[[["Ability\t100% 1\tX",spell]]]),
            self.batch("casts",[casts or [["0:01.000\tCast\tMangle\tActor\tTarget","33917","3/5"]]],
                       "casts&view=events"), *extras]
        (self.root/"batch-000.json").write_text(json.dumps(dict(kind="bundle", pages=streams)))
        dst = self.root/"out"
        rendered.convert(self.root, URL, 104, dst, "12.1.7")
        return decisions.replay(dst)

    def test_wrong_death_rejected(self):
        with self.assertRaisesRegex(ValueError, "victim"):
            self.capture(self.batch("death",[[["0:00.500\tDeath\tOther","","8/9"]]],"deaths&view=events"))

    def test_conflicting_death_summary(self):
        rep=self.capture(self.batch("death",[[["0:00.500\tDeath\tBear","","8/3"]]],"deaths&view=events"))
        self.assertIn("death",rep["gaps"])
        self.assertNotIn("death",rep["coverage"])

    def test_distinct_npc_cast_targets(self):
        casts=[["0:01.000\tCast\tSkull Bash","93985","3/3",["331.1"]],
               ["0:01.002\tCast\tSkull Bash","106839","3/3",["331.2"]]]
        with self.assertRaisesRegex(ValueError,"totals disagree"):
            self.capture(casts=casts,spell="106839")
        rep=json.loads((self.root/"out/replay.json").read_text())
        self.assertEqual(rep["canonical"],2)
        self.assertEqual(rep["categories"]["unpaired"],1)
        self.assertEqual(rendered.cast_target(["3","3"],[], "Bear → Bear"),"3")
        self.assertEqual(rendered.cast_target(["3","3"],[]),"")
        self.assertEqual(rendered.cast_target(["3","5"],[]),"5")
        self.assertEqual(rendered.cast_target(["3","331","331.2"],["331.1"]),"")

    def test_matching_npc_cast_targets(self):
        casts=[["0:01.000\tCast\tSkull Bash","93985","3/3",["331.1"]],
               ["0:01.002\tCast\tSkull Bash","106839","3/3",["331","331.1"]]]
        rep=self.capture(casts=casts,spell="106839")
        self.assertTrue(rep["counts_match"])
        self.assertEqual(rep["categories"]["companion"],1)

    def test_damage_types(self):
        records=[[f"0:01.020\tBear Mangle Enemy 1 {label}","33917","3",["331.7"]]
                 for label in ("Miss","(A: 120)","Tick 233","*1234*","?")]
        rep=self.capture(self.batch("mangle",[records],"damage-done&view=events&ability=33917"))
        self.assertEqual(rep["impact_results"],dict(miss=1,absorbed=1,periodic=1,direct=1,unknown=1))
        with (self.root/"out/gcd.csv").open(encoding="utf-8-sig") as f:
            row=next(csv.DictReader(f))
        self.assertEqual((row["outcome_hits"],row["outcome_absorbed"]),("1","1"))
        self.assertEqual(len((self.root/"out/impacts.jsonl").read_text().splitlines()),5)

    def test_overlapping_pages(self):
        view="damage-taken&view=events"
        a=["0:00.510\tEnemy Melee Bear 123","","3",["331.1"]]
        b=["0:00.610\tEnemy Melee Bear 124","","3",["331.2"]]
        cursor=URL+"&type="+view
        rep=self.capture(self.batch("incoming",[[a],[a,b,b]],view,cursors=[cursor,cursor+"&eventstart=510"]))
        self.assertEqual(rep["incoming_rows"],3)
        self.assertEqual(rep["page_overlaps"][0]["rows"],[a])
        self.assertIn("incoming",rep["gaps"])
        self.assertEqual(len((self.root/"out/impacts.jsonl").read_text().splitlines()),4)

    def test_inc_boundary_excluded(self):
        rep,rows=self.play([[100,"SPELL_AURA_APPLIED",3,3,102558,"Inc"],
                            [30095,"SPELL_AURA_REMOVED",3,3,102558,"Inc"],
                            [30100,CAST,3,5,33917,"Mangle"]])
        self.assertEqual(rows[0]["closed_inc_window"],"")
        self.assertFalse(rep["in_closed_windows"])
        self.assertEqual(rep["uncertain_inc_gcd"],{"33917":1})

    def test_intervening_gcd(self):
        rep,rows=self.play([[100,"SPELL_CAST_START",3,3,8936,"Regrowth"],
                            [2500,CAST,3,5,33917,"Mangle"],
                            [6000,"SPELL_AURA_APPLIED",3,3,93622,"Gore"],
                            [12000,CAST,3,3,8936,"Regrowth"]])
        self.assertEqual((rows[-1]["seconds"],rows[-1]["Gore"]),("12.0","1"))
        self.assertEqual((rep["timing_conflicts"],len(rep["unmatched_starts"])),(1,1))

    def test_life_boundary_in_guard(self):
        rep,rows=self.play([[100,"SPELL_AURA_APPLIED",3,3,93622,"Gore"],
                            [990,"UNIT_DIED",7,3,0,"Death"],[995,"SPELL_RESURRECT",8,3,20484,"Rebirth"],
                            [1000,CAST,3,5,77758,"Thrash"]])
        self.assertEqual(rep["life_boundary_actions"],1)
        self.assertEqual(rows[0]["Gore"],"?")
        self.assertNotIn("Thrash during Gore",rows[0]["review"])

    def test_unknown_ironfur_stacks(self):
        rep,rows=self.play([[300,"SPELL_AURA_REFRESH",3,3,192081,"Ironfur"],
                            [1500,CAST,3,5,33917,"Mangle"],
                            [1800,"SPELL_AURA_APPLIED_DOSE",3,3,192081,"Ironfur",3],
                            [2400,"SPELL_AURA_REFRESH",3,3,192081,"Ironfur"],
                            [3000,CAST,3,5,77758,"Thrash"]])
        self.assertEqual([(r["Ironfur_active"],r["Ironfur"]) for r in rows],[("1","?"),("1","3")])
        self.assertEqual(rep["ironfur_active_unknown_stacks"],1)

    def test_damage_ownership_and_incomplete_profile(self):
        foreign = ["0:00.750\tOther hits Enemy 123","33917","8/9"]
        taken = ["0:00.650\tEnemy hits Bear 234","77758","8/3"]
        rep = self.capture(self.batch("mangle",[[foreign]],"damage-done&view=events&ability=33917"),
                           self.batch("incoming",[[taken]],"damage-taken&view=events"))
        self.assertTrue(rep["counts_match"])
        self.assertTrue(rep["profile_issue"])
        self.assertEqual(rep["incoming_rows"], 1)
        self.assertIn("mangle", rep["gaps"])
        impacts = [json.loads(line) for line in (self.root/"out/impacts.jsonl").read_text().splitlines()]
        self.assertEqual([x["text"] for x in impacts if "excluded" in x], [foreign[0]])
        impact, = [x for x in impacts if "excluded" not in x]
        self.assertEqual(impact["text"],taken[0])
        self.assertNotIn("Other", (self.root/"out/events.csv").read_text())

    def test_wrong_cursor(self):
        with self.assertRaisesRegex(ValueError,"page scope"):
            self.capture(self.batch("gore",[[["0:00.250\tApply Buff\tGore","93622","3/3"]]],
                                    "auras&view=events&ability=93622",cursors=[URL+"&type=casts&view=events"]))

    def test_missing_optional_data_is_unknown(self):
        gap=dict(kind="gore", url=URL, pages=[], terminal=False, gap="unavailable")
        rep=self.capture(gap)
        self.assertIn("gore",rep["gaps"])
        self.assertNotIn("gore",rep["coverage"])

    def test_manual_filters(self):
        with self.assertRaisesRegex(ValueError,"scope"):
            wcl.normalize(URL+"&ability=33917",dict(url=URL+"&ability=77758",fight=2,source=3,spec=104,
                          rows=[[100,CAST,3,7,77758,"Thrash"]]),self.root/"bad")

    def test_manual_scope_and_recipient(self):
        for suffix, row in [("&ability=33917",[100,CAST,3,7,77758,"Thrash"]),
                            ("",[100,"UNIT_DIED",3,7,0,"Death"]),
                            ("",[100,"CAST_START_ESTIMATE",7,3,8936,"Regrowth"]),
                            ("&source=5",[100,CAST,3,7,33917,"Mangle"])]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                wcl.normalize(URL+suffix,dict(url=URL+suffix,fight=2,source=3,spec=104,rows=[row]),self.root/"bad")
            self.assertFalse((self.root/"bad").exists())

    def test_wrong_ability_under_right_label(self):
        with self.assertRaisesRegex(ValueError,"wrong ability"):
            self.capture(self.batch("gore",[[["0:00.250\tApply Buff\tIncarnation","102558","3/3"]]],
                                    "auras&view=events&ability=102558"))

    def test_closed_window_and_valid_buff(self):
        rep=self.capture(self.batch("inc",[[["0:00.250\tApply Buff\tIncarnation","102558","3/3"],
                                             ["0:01.750\tRemove Buff\tIncarnation","102558","3/3"]]],
                                    "auras&view=events&ability=102558"))
        self.assertEqual(rep["closed_windows"],[[.25,1.75]])
        self.assertEqual(rep["in_closed_windows"],{"33917":1})
        self.assertFalse(rep["interrupted_windows"])

    def test_csv_safe_display(self):
        _, rows = self.play([[100, CAST, 3, 5, 33917, "=TEST"]])
        self.assertEqual(rows[0]["spell"], "'=TEST")
        with (self.root/"replay/events.csv").open(encoding="utf-8") as f:
            self.assertEqual(next(csv.DictReader(f))["name"], "=TEST")

    def test_missing_replay_inputs(self):
        with self.assertRaisesRegex(ValueError,"--mode boss"):
            decisions.replay(self.root)

    def test_local_damage_and_interrupted_window(self):
        player='Player-1-A,"Bear",0x1,0x0'
        enemy='Creature-7,"Enemy",0,0'
        events=[VERSION,'ENCOUNTER_START,1,"Boss",1,5','COMBATANT_INFO,Player-1-A,104,[]',
                f'SPELL_AURA_APPLIED,{player},{player},102558,"Incarnation",1,BUFF',
                f'SPELL_DAMAGE,{player},{enemy},33917,"Mangle",1,123',
                f'SWING_DAMAGE,{enemy},{player},500', f'UNIT_DIED,{enemy},{player}',
                f'SPELL_RESURRECT,Player-2,"Healer",0,0,{player},20484,"Rebirth",1',
                f'SPELL_CAST_SUCCESS,{player},{enemy},33917,"Mangle",1',
                f'SPELL_AURA_REMOVED,{player},{player},102558,"Incarnation",1,BUFF',
                'ENCOUNTER_END,1,"Boss",1,5,1']
        log=self.root/"WoWCombatLog-test.txt"
        log.write_text("".join(f"12/28/2026 10:00:{i:02d}.000  {e}\n" for i,e in enumerate(events)))
        run=next(review.scan(log,"boss"))
        review.extract(run,None,self.root)
        self.assertNotIn("incarnation_closed",run)
        rep=decisions.replay(self.root)
        self.assertEqual(rep["incoming_rows"],1)
        self.assertEqual(rep["closed_windows"],[])
        self.assertEqual(rep["interrupted_windows"],[dict(start=2,end=5,reason="death")])
        self.assertEqual(len((self.root/"impacts.jsonl").read_text().splitlines()),2)
        out=self.root/"unexpected"
        p=subprocess.run([sys.executable,"-B",review.__file__,"--logs",str(log),"--mode","boss",
                          "--index","0","--out",str(out)],capture_output=True)
        self.assertEqual(p.returncode,2)
        self.assertFalse(out.exists())

    def test_listed_ilvl(self):
        dbc=self.root/"trait_data.inc"
        dbc.write_text("// Player trait definitions, wow build 12.1.7.71319\n")
        for ilvl in (320,380):
            gear=[[123,ilvl,[],[],[]]]+[[0,0,[],[],[]] for _ in range(17)]
            run=dict(version=VERSION,loadout=dict(talents="A"*12,gear=gear))
            self.assertIn(f"head=,id=123,ilevel={ilvl}",actor.actor(run,dbc,"druid/guardian/tank",90))

    def test_actor_identity(self):
        profile=dict(talents="A"*12,slots={"head":{"id":"123","ilevel":"350"}},stats="Haste: 100",item_level=350)
        (self.root/"review.json").write_text(json.dumps(dict(profile=profile,spec=104,url=URL,patch="12.1.7")))
        def fake(cmd,cwd,**kw):
            player=dict(talents="A"*12,gear=dict(head=dict(encoded_item=",id=123",ilevel=350)),
                        specialization=spec,level=90,role=role,dbc={"version_used":"Live","Live":{"wow_version":"12.1.7.71319"}},
                        collected_data={"buffed_stats":{"stats":{"haste_rating":100}}})
            (cwd/"check.json").write_text(json.dumps({"sim":{"players":[player]}}))
        for spec,role,status in [("Feral Druid","tank","exploratory"),("Guardian Druid","attack","exploratory"),
                                 ("Guardian Druid","tank","checked fields match")]:
            with patch.object(check_actor.subprocess,"run",side_effect=fake):
                result=check_actor.check("STUB",self.root,False,None,90,"druid/guardian/tank")
                self.assertEqual(result["status"],status)

    def test_duration_check(self):
        for name in ("options","actor","baseline","player","alternative"):
            (self.root/(name+".simc")).write_text("actions=mangle\n" if name!="alternative" else "actions=thrash\n")
        def fake(cmd,cwd,**kw):
            name=next(x.split("=",1)[1] for x in cmd if x.startswith("json2="))
            alt=name.startswith("alternative-")
            cd={"dps":{"count":100,"mean":120 if alt else 100},"fight_length":{"mean":60 if alt else 120}}
            player=dict(specialization="Guardian Druid",level=90,role="tank",race="tauren",talents="A"*12,dbc={"version_used":"Live"},
                        gear={"head":{"ilevel":350}},collected_data=cd)
            if cwd.name=="missing": del player["specialization"]
            if alt and cwd.name=="role": player["role"]="attack"
            if alt and cwd.name=="race": player["race"]="night_elf"
            data={"sim":{"players":[player],"options":{"iterations":100}}}
            (cwd/name).write_text(json.dumps(data))
        with patch.object(compare.subprocess,"run",side_effect=fake):
            for case in ("missing","race","role"):
                with self.assertRaisesRegex(ValueError,"withheld"):
                    compare.compare("STUB",self.root,self.root/case,2,100,10,variable_length=True)
            with self.assertRaisesRegex(ValueError,"withheld"):
                compare.compare("STUB",self.root,self.root/"fixed",2,100,10)
            compare.compare("STUB",self.root,self.root/"variable",2,100,10,variable_length=True)
        blocked=json.loads((self.root/"fixed/comparison.json").read_text())
        self.assertEqual(blocked["contrasts"],{})
        model=json.loads((self.root/"variable/comparison.json").read_text())
        self.assertEqual(model["status"],"model_only")
        self.assertEqual(model["contrasts"]["alternative minus baseline"]["dps"]["mean"],20)
        ci=compare.paired_interval([1,2,3,4,5])
        self.assertAlmostEqual(ci["ci95"][1],4.963,places=3)


if __name__=="__main__":
    unittest.main()
