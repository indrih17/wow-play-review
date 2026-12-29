import unittest
import tempfile
from pathlib import Path
import benchmarks
import coverage_review
import decisions
import episodes
import rendered
import rotation
import wcl
from test_benchmarks import fixture


class Followup(unittest.TestCase):
    def test_incomplete_opening_form_needs_both_anchors(self):
        run=dict(spec=104,url="WCL",guid="1",coverage=dict(bear=1))
        a=dict(seconds="1",line="1",source="1",target="3",event="SPELL_CAST_SUCCESS",id="33917")
        b=dict(seconds="8",line="2",source="1",target="1",event="SPELL_AURA_REMOVED",id="5487")
        self.assertEqual(decisions.initial_bear(run,[a,b])["lines"],["1","2"])
        self.assertEqual(decisions.initial_bear(run,[a,dict(a,id="768",seconds="8"),b])["until"],8)
        for rows in ([a],[b],[a,dict(b,event="UNIT_DIED"),b],[a,dict(a,id="768"),b]):
            self.assertIsNone(decisions.initial_bear(run,rows))
        self.assertIsNone(decisions.initial_bear(dict(run,gaps={"bear":1}),[a,b]))

    def test_isolated_removal_at_success_is_a_choice(self):
        data,meta=fixture(spells=["441605"])
        data["casts"]["0"]["review"]="boundary:441602/93622"
        event=dict(seconds="2",id="441602",event="SPELL_AURA_REMOVED",target="3")
        data["events"].insert(1,event)
        result=benchmarks.metric(data,meta)
        self.assertEqual(result["choices"]["Ravage"]["lines"],["0"])
        self.assertEqual(result["consumer_removals"]["Ravage"],["0"])
        data["events"].insert(2,dict(event,event="SPELL_AURA_APPLIED"))
        self.assertNotIn("Ravage",benchmarks.metric(data,meta)["choices"])

    def test_unrelated_boundary_keeps_success(self):
        data,meta=fixture()
        data["casts"]["0"]["review"]="boundary:93622 | other"
        data["casts"]["1"]["review"]="boundary:441602/93622"
        result=benchmarks.metric(data,meta)
        self.assertEqual(result["choices"]["Ravage"]["lines"],["0"])
        self.assertEqual(result["excluded_boundaries"]["Ravage"],["1"])

    def test_leaderboard_mismatch(self):
        for field in ("class","fight","source","player","rank","text","phase","url"):
            src,m=fixture(1)
            if field=="class":
                m["ranking_url"]=m["ranking_url"].replace("Druid","Mage")
            elif field=="fight":
                m["rank_row"]["report"]=m["rank_row"]["report"].replace("fight=1","fight=2")
            elif field=="url":
                m["ranking_url"]+="&spec=Frost"
            elif field=="phase":
                del m["window_evidence"]["phase"]
            else:
                m["rank_row"][field]="different"
            self.assertFalse(benchmarks.top(*fixture(),[(src,m)])["included"],field)

    def test_boundaries(self):
        for scope,ms in [({"phase":"2"},12000),({},500)]:
            with self.assertRaises(ValueError):
                rendered.fight_bounds(scope,[[1000]],ms,"timeline")
        known=rendered.fight_bounds({},[[1000]],180000,"timeline")
        self.assertEqual(known["duration_s"],180)
        def find(rows,start,end):
            return coverage_review.insertions(rows,end,{"1":60},start)["1"]
        self.assertEqual(find({},None,None)["status"],"incomplete_bounds")
        self.assertEqual(find({},0,180)["windows"][0]["last"],180)
        row=lambda t:dict(id="1",kind="off",seconds=str(t))
        spans=find({"1":row(80)},0,180)["windows"]
        self.assertEqual([(x["first"],x["last"]) for x in spans],[(0,20),(140,180)])
        self.assertEqual(find({"1":row(30)},0,50)["status"],"no_fixed_slot")
        self.assertEqual(find({"1":row(30),"2":row(55)},0,130)["status"],"variable_or_wrong_cooldown")

    def test_other_spec_replay(self):
        url="https://www.warcraftlogs.com/reports/AAAAAAAAAAAAAAAA?fight=2&source=3"
        rows=[[100,"SPELL_AURA_APPLIED","3","3",11,"Buff"],
              [1200,"SPELL_CAST_SUCCESS","3","5",22,"Filler"],
              [2300,"SPELL_CAST_SUCCESS","3","5",22,"Filler"],
              [3300,"SPELL_AURA_REFRESH","3","3",11,"Buff"],
              [3500,"SPELL_CAST_SUCCESS","3","5",33,"Spend"],
              [3501,"SPELL_AURA_REMOVED","3","3",11,"Buff"]]
        run=dict(spec=257,patch="12.1.7",rows=rows,url=url,fight=2,source=3)
        rules=dict(spec=257,patch="12.1.7",source="fixture",gcd=[22,33],
                   signals={"11":dict(name="buff",consumers=[33],fillers=[22])})
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/"raw"
            wcl.normalize(url,run,folder)
            decisions.replay(folder,rules)
            result=rotation.audit(folder)
            self.assertEqual(result["overview"]["adapter"],"custom")
            self.assertEqual(result["inspection_queue"][0]["candidates"],1)
            self.assertEqual(result["inspection_queue"][0]["episodes"][0]["lines"],["2","3"])
            self.assertEqual(result["overview"]["custom_signals"]["11"]["windows"][1]["outcome"],"paired")
        for override in (dict(spec=104),dict(patch="older"),dict(off=[22])):
            with self.assertRaises(ValueError):
                episodes.validate(dict(rules,**override),run)

    def test_one_reset_one_episode_no_empowered_filler(self):
        rows={str(i):dict(id="8921",seconds=str(i)) for i in [1,2,3]}
        ds=[dict(line=k,actual="8921",route="bear",before={"GalacticGuardian":str(int(k=="3"))},
                 compare={"77758":{"witnesses":["AnsweredCalling 11"]},"33917":{"witnesses":[]}},
                 after={}) for k in rows]
        groups=episodes.queue(dict(signals={},decisions=ds),rows,{}, {})
        self.assertEqual(groups[0]["candidates"],1)
        self.assertEqual(groups[0]["episodes"][0]["lines"],["1","2"])

    def test_repeat_chain_and_control(self):
        rows={str(i):dict(id="8921",line=str(i),seconds=str(i),kind="gcd",target="boss",
                          Bear="1",Incarnation="0",AnsweredCalling="1") for i in range(1,6)}
        rows["5"]["id"]="77758"
        ds=[dict(line=k,actual=r["id"],target="boss",route="bear",
                 before=dict(GalacticGuardian="0",swings=[dict(target="boss",offset_s=-.3)]),
                 compare={"77758":{"witnesses":[]},"33917":{"witnesses":["Gore 9"]}},
                 after={}) for k,r in rows.items()]
        history={"8921":[dict(line=str(i),previous_gcd_line=str(i-1)) for i in range(2,5)]}
        choices=dict(signals={},decisions=ds)
        self.assertEqual(episodes.queue(choices,rows,{},history)[0]["episodes"][0]["lines"],["2","3","4"])
        choices["signals"]["AnsweredCalling"]=dict(windows=[dict(start=4.2,end=8,line="12")])
        for d in ds[1:4]:
            d["compare"]["77758"]["witnesses"]=["AnsweredCalling 11"]
        item=episodes.queue(choices,rows,{},history)[0]["examples"][0]
        self.assertEqual(item["control_to_verify"]["line"],"5")
        self.assertEqual(len(item["also_check"]),1)
