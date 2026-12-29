"""Real WCL row shapes with anonymized actors. Node is optional for the browser fixture."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import compare
import decisions
import rage
import rendered
import wcl

URL = "https://www.warcraftlogs.com/reports/AAAAAAAAAAAAAAAA?fight=15&source=1"


class Regressions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    @unittest.skipUnless(shutil.which("node"), "Node needed for the browser fixture")
    def test_adapter_to_replay(self):
        saved = subprocess.check_output(["node", str(Path(__file__).with_name("test_capture.js"))])
        (self.root/"batch-001.json").write_bytes(saved)
        out = self.root/"out"
        rendered.convert(self.root,URL,104,out,"12.1.7")
        replay = decisions.replay(out)
        self.assertTrue(replay["counts_match"])
        self.assertEqual(replay["incoming_rows"],1)
        with (out/"gcd.csv").open(encoding="utf-8-sig") as f:
            thrash, swipe = csv.DictReader(f)
        self.assertEqual(thrash["targets_hit_previous_2s"],"")
        self.assertEqual((swipe["targets_hit_previous_2s"],swipe["target_basis"]),("17","ids"))
        hits = [json.loads(x) for x in (out/"impacts.jsonl").read_text().splitlines()]
        self.assertEqual((hits[0]["attacker"],hits[0]["victim"]),("331.1","1"))
        self.assertIn("A: 131586",hits[0]["text"])

    def test_death_states(self):
        self.assertTrue(rendered.no_deaths("Name\tKilling Blow\tTime\t\nNo data available in table\n"))
        for text in ("", "Death", "Name\tKilling Blow\tTime\t\nBear\tMelee\t21:17"):
            self.assertFalse(rendered.no_deaths(text))

    def test_pagination_scope(self):
        view = URL+"&type=casts&view=events"
        def check(cursor, row):
            rendered.check_view(URL,"casts",dict(view=view,cursors=[view,cursor],pages=[["a"],[row]]))
        check(view+"&eventstart=13054416","b")
        for suffix in ("&eventstart=invalid","&eventstart=13054416&ability=1"):
            with self.assertRaises(ValueError):
                check(view+suffix,"b")
        with self.assertRaisesRegex(ValueError,"repeated page"):
            check(view+"&eventstart=13054416","a")

    def test_overlapping_first_sample(self):
        left = dict(start=0,end=59000,values=[[54300,16],[54533,16],[54533,24],[54533,29]])
        right = dict(start=54500,end=90000,values=[[54533,24],[54533,29]])
        for pages in ([left,right],[right,left]):
            self.assertEqual(rage.merge(pages)[0][54533],[16,24,29])
        for bad in ([[54533,22],[54533,29]],[[54532,16],[54533,29]],[[54533,26]]):
            with self.assertRaises(ValueError):
                rage.merge([left,dict(right,values=bad)])

    def test_discontinuous_cost(self):
        row = dict(seconds=1.010,id="6807",Bear=1,kind="gcd")
        rage.annotate([row],[],"1",[dict(start=0,end=1500,values=[[900,20],[1000,60],[1000,20],[1200,20]])])
        self.assertEqual((row["rage_before_estimate"],row["rage_basis"]),("","conflicting_left_limit"))

    def test_graph_scope_and_format(self):
        out = self.root/"out"
        events = [[100,"SPELL_AURA_APPLIED",1,1,5487,"Bear"],[1100,"SPELL_CAST_SUCCESS",1,2,33917,"Mangle"]]
        wcl.normalize(URL,dict(url=URL,fight=15,source=1,spec=104,rows=events),out)
        graph = dict(url=URL.replace("fight=15&source=1","source=1&fight=15"),terminal=True,
                     pages=[dict(start=0,end=2000,values=[[900,40],[1200,40]])])
        path = out/"rage_graph.json"
        path.write_text(json.dumps(graph))
        self.assertEqual(decisions.replay(out)["rage"]["gcd_estimated"],1)
        for bad in (dict(graph,pages=[{}]),dict(graph,url=URL+"&target=7")):
            path.write_text(json.dumps(bad))
            rep=decisions.replay(out)
            self.assertIn("rage_graph",rep["gaps"])
            self.assertEqual(rep["gcd_count"],1)

    def test_conflicting_items(self):
        def summary(bonus):
            link="https://wowhead.com/item=123?pcs=123"+":0"*17+"&spec=104&bonus="+bonus
            return dict(url=URL,kind="summary",terminal=True,pages=[
                dict(deaths="No data",gear="Item Level: 350",stats="Haste: 100",talents="A"*12,
                     items=[[["350","Head"],link]])])
        for i,b in enumerate(["11","12","11"]):
            (self.root/f"batch-{i}.json").write_text(json.dumps(summary(b)))
        self.assertTrue(rendered.load(self.root,URL)["summary"]["profile_conflict"])

    def test_message_review(self):
        for k in ("options","actor","player","alternative","baseline"):
            (self.root/f"{k}.simc").write_text("actions="+("mangle" if k=="player" else "thrash"))
        warning=dict(level="implementation_not_yet_verified",message="Item proc model")
        review=self.root/"review.json"
        review.write_text(json.dumps(dict(messages=[warning],reason="Matched assumptions, exploratory")))
        def sim(cmd,cwd,**kwargs):
            name=cmd[-1].split("=")[1]
            logs=[warning]
            if cwd.name=="different" and name.startswith("player"):logs=[]
            if cwd.name=="error":logs.append(dict(level="error",message="bad input"))
            player=dict(level=90,specialization="Guardian Druid",role="tank",race="tauren",talents="A"*12,dbc={"mode":"Live"},
                        gear={"head":1},collected_data={"dps":{"count":10,"mean":100},"fight_length":{"mean":38}})
            (cwd/name).write_text(json.dumps(dict(logs=logs,sim=dict(players=[player],options=dict(iterations=10)))))
        with patch.object(compare.subprocess,"run",side_effect=sim):
            for case in ("unreviewed","different","error"):
                with self.assertRaisesRegex(ValueError,"withheld"):
                    compare.compare("stub",self.root,self.root/case,2,10,1,
                                    reviewed_messages=None if case=="unreviewed" else review)
            compare.compare("stub",self.root,self.root/"ok",2,10,1,reviewed_messages=review)
        self.assertEqual(json.loads((self.root/"ok/comparison.json").read_text())["status"],"model_only")
