"""Only local fixtures. Never invoke a simulator or a live ranking site."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import benchmarks as b
import profile_review as pr


def fixture(i=0, spells=("33917","77758")):
    profile=dict(stats="Crit: 741\nHaste: 1,276\nMastery: 945\nVersatility: 422",
                 talents="A"*24,item_level=335,
                 slots={k:dict(id=str(n+1),ilevel="335") for n,k in enumerate(sorted(pr.SLOTS))})
    run=dict(url=f"https://www.warcraftlogs.com/reports/{i:016d}?fight=1&source=3",
             guid="3",spec=104,patch="12.1.7",profile=profile,coverage={"ravage":1})
    events=[dict(seconds="1",id="441602",event="SPELL_AURA_APPLIED",target="3"),
            dict(seconds="5",id="441602",event="SPELL_AURA_REFRESH",target="3")]
    acts={str(n):dict(id=k,line=str(n),seconds=str(2+n),kind="gcd",Bear="1",Ravage="1",
            rage_before_estimate="48",rage_confidence="estimated",aura_age_s='{"Ravage":1}')
          for n,k in enumerate(spells)}
    src=dict(run=run,events=events,casts=acts,profile=pr.recorded(run),report={"counts_match":True},
             identity="id"+str(i),fingerprint=str(i))
    ctx=dict.fromkeys(b.MATCH,"verified-example")
    ctx.update(fingerprint=str(i),player="p"+str(i),verified=True,evidence="boss timeline",
               mode="Live",patch="12.1.7",difficulty="+19",level=90,window=[0,60],fight_seconds=80,
               success=True,effective_ilvl=335,rank=i,max_rank=20,
               ranking_url="https://www.warcraftlogs.com/zone/rankings/1",shared_buttons=["33917","77758"])
    ctx.update(ranking_zone="1",ranking_filters=dict(boss="2",metric="dps",spec="Guardian",**{"class":"Druid"}),
               ranking_url="https://www.warcraftlogs.com/zone/rankings/1?class=Druid&spec=Guardian&boss=2&metric=dps",
               rank_row=dict(rank=i,player=ctx["player"],report=run["url"],source="3",key="+19",
                             date="2026-11-01",text=f"{i} p{i} +19"),
               window_evidence=dict(targets="boss",phase="pull",duties="tank",buffs="same"))
    return src,ctx


def model(src):
    player=src["profile"]
    p=dict(name="A",dbc={"version_used":"Live","Live":{"wow_version":"12.1.7.12345"}},
           role="tank",level=90,specialization="Guardian Druid",talents=player["talents"],
           gear={k:dict(encoded_item="item,id="+str(v["id"]),ilevel=v["ilevel"]) for k,v in player["slots"].items()},
           stats=[dict(id=33917,name="mangle",num_executes={"mean":12},num_direct_results={"mean":50})],
           collected_data={"fight_length":{"mean":60,"count":20},"buffed_stats":{
               "stats":{k.lower()+"_rating":v for k,v in player["stats"].items()}}})
    return dict(sim=dict(players=[p],options={"desired_targets":1,"fight_style":"Patchwerk"}))


class Benchmarks(unittest.TestCase):
    def test_per_player_median_includes_zero_and_cue(self):
        peers=[fixture(1,["77758"]),fixture(2,["33917"]*2),fixture(3,["33917"]*9)]
        x=b.top(*fixture(),peers)
        self.assertEqual(x["medians"]["33917"]["median_per_minute"],2)
        self.assertEqual(x["medians"]["77758"]["median_per_minute"],0)
        self.assertEqual(x["signals"]["Ravage"]["median_refresh_fraction"],.5)
        self.assertEqual(x["choices"]["Ravage"]["median_fraction"]["33917"],1)
        self.assertEqual(x["choices"]["Ravage"]["player"]["lines"],["0","1"])

    def test_no_duplicate_or_self_or_fabricated_ranking(self):
        a=fixture(1)
        c=fixture(2)
        c[1].pop("ranking_url")
        d=fixture(3)
        d[1]["player"]="P1"
        result=b.top(*fixture(),[a,a,fixture(),c,d,fixture(99)])
        self.assertEqual(result["sample_size"],1)
        self.assertEqual(len(result["excluded"]),5)
        self.assertFalse(result["medians"])

    def test_context_mismatch(self):
        for k,v in dict(hero="other",patch="12.2.0",tier="other",difficulty="+20",effective_ilvl=350,
                        mode="PTR",targets="other",fingerprint="stale",window=[0,70],fight_seconds=55,
                        phase="transition",verified=False,success=False,shared_buttons=[]).items():
            src,m=fixture(1)
            m[k]=v
            self.assertFalse(b.top(*fixture(),[(src,m)])["included"],k)

    def test_missing_data_not_zero(self):
        src,m=fixture(1)
        src["run"]["coverage"]={}
        result=b.metric(src,m)
        self.assertNotIn("Ravage",result["signals"])
        self.assertNotIn("Ravage",result["choices"])
        src["events"].append(dict(event="UNIT_DIED",target="3",seconds="50"))
        with self.assertRaises(ValueError):
            b.metric(src,m)

    def test_bad_rank_url_and_partial_scope(self):
        src,m=fixture(1)
        m["ranking_url"]="https://www.warcraftlogs.com/reports/AAAAAAAAAAAAAAAA"
        self.assertFalse(b.top(*fixture(),[(src,m)])["included"])
        src["run"]["url"]+="&phase=2"
        with self.assertRaises(ValueError):
            b.metric(src,m)

    def test_placeholder_is_not_evidence(self):
        src,m=fixture()
        m["evidence"]="<fight reference>"
        with self.assertRaises(ValueError):
            b.metric(src,m)

    def test_unknown_resource_not_opportunity(self):
        src,m=fixture()
        src["casts"]["0"]["rage_warning"]="boundary"
        src["casts"]["1"]["rage_before_estimate"]="18"
        self.assertFalse(b.metric(src,m)["choices"])

    def test_slots_and_talents(self):
        s,t=fixture()[0]["profile"],fixture()[0]["profile"]
        g=t["slots"]
        g["finger1"],g["finger2"]=g["finger2"],g["finger1"]
        g["shoulder"]["enchant_id"]=123
        t["stats"]["Haste"]+=71
        t["talents"]="B"*24
        x=pr.differences(s,t)
        self.assertFalse(x["same_talents"])
        self.assertEqual(x["changed_slots"],{"shoulder":{"enchant_id":[None,123]}})
        self.assertEqual(x["snapshot_delta_reference_minus_player"]["Haste"],71)
        self.assertTrue(b.top(*fixture(),[(dict(fixture(1)[0],profile=t),fixture(1)[1])])["excluded"])

    def test_snapshot_ranges_and_loadout_change(self):
        def raw(haste,rank):
            values=["COMBATANT_INFO","P","1"]+["0"]*22+["104"]
            values[16:19]=[str(haste)]*3
            gear=[(j+1,331,(12,),(),(101,301)) for j in range(18)]
            return ",".join(values)+f",[(1,12,{rank})],(),{gear},[]"
        run=dict(version="COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,12.1.0",
                 guid="P",spec=104,snapshots=[raw(100,1),raw(200,1)])
        a=pr.recorded(run)
        self.assertEqual(a["variable_stats"]["Haste"],[100,200])
        self.assertNotIn("Haste",a["stats"])
        self.assertEqual(a["slots"]["head"]["gem_id"],[101])
        run["snapshots"].append(raw(150,2))
        self.assertFalse(pr.recorded(run)["slots"])

    def saved(self,src,data,selector=None):
        with tempfile.TemporaryDirectory() as work, patch("subprocess.run",side_effect=AssertionError):
            f=Path(work)/"saved.json"
            f.write_text(json.dumps(data),encoding="utf-8")
            return pr.saved_model(f,src["run"],src["profile"],selector)

    def test_saved_no_process_no_hits(self):
        src,ctx=fixture()
        x=self.saved(src,model(src))
        self.assertFalse(x["blockers"])
        b.compare_model(src,x,ctx)
        self.assertNotIn("rates",x)
        x=self.saved(src,model(src))
        ctx.update(sim_sha256=x["sha256"],scenario_evidence="verified same single target",
                   sim_targets=1,sim_style="Patchwerk")
        b.compare_model(src,x,ctx)
        self.assertEqual(x["rates"]["33917"]["mean_sim"],12)
        self.assertEqual(x["rates"]["33917"]["observed"],1)

    def test_wrong_actor_or_build(self):
        src,m=fixture()
        data=model(src)
        with self.assertRaises(ValueError):
            self.saved(src,data,"other")
        data["sim"]["players"][0]["talents"]="B"*15
        self.assertTrue(self.saved(src,data)["blockers"])
        data=model(src)
        data["logs"]=[{"message":"unknown"}]
        self.assertTrue(self.saved(src,data)["blockers"])
        data["sim"]["players"]*=2
        with self.assertRaises(ValueError):
            self.saved(src,data)

    def test_temporary_bonus_bound_to_fight_and_preserves_original(self):
        src,_=fixture()
        with tempfile.TemporaryDirectory() as work, patch("benchmarks.replay",return_value=src):
            f=Path(work)/"facts.json"
            facts=dict(url=src["run"]["url"],source="aura event",temporary={"Haste":141})
            f.write_text(json.dumps(facts))
            out=b.audit("mock",evidence_path=f)
            self.assertEqual(out["adjustment"]["without_temporary"]["Haste"],1135)
            self.assertEqual(out["player"]["stats"]["Haste"],1276)
            f.write_text(json.dumps(dict(facts,url=facts["url"]+"0")))
            self.assertNotIn("adjustment",b.audit("mock",evidence_path=f))

    def test_no_automatic_model_or_peer(self):
        with patch("benchmarks.replay",return_value=fixture()[0]),patch("subprocess.run",side_effect=AssertionError):
            r=b.audit("mock")
        self.assertNotIn("model",r)
        self.assertNotIn("peers",r)
        self.assertEqual(r["player"]["stats"]["Haste"],1276)
