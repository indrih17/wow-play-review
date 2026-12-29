import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import review
import rotation
import windows
from coverage_review import insertions, dot_gaps
from test_buttons import audit, aura, button
from test_local_panel import VERSION


class WindowReview(unittest.TestCase):
    def ravage(self, i, t, kind="APPLIED"):
        return aura(i,t,441602,kind)

    def test_refresh_chain_and_spend(self):
        events=[self.ravage(1,1),self.ravage(4,3,"REFRESH"),self.ravage(5,3.2,"REFRESH"),
                self.ravage(7,4.004,"REMOVED"),self.ravage(8,5)]
        r=audit(events,button(2,2,213771,Ravage="1",rage_confidence="estimated",
                              rage_before_estimate="47",aura_age_s='{"Ravage":1}'),
                button(3,2.96,33917,Ravage="1"),button(6,4,441605,Ravage="1"))
        s=r["signals"]["Ravage"]
        self.assertEqual(s["outcomes"],dict(refresh=2,paired=1,open=1))
        self.assertEqual(s["windows"][0]["inspect"],["2"])
        self.assertEqual(s["windows"][0]["edge"],["3"])
        self.assertEqual(s["windows"][0]["rage"],{"at_least_40":1})
        self.assertEqual(s["windows"][1]["inspect"],[])
        self.assertEqual(s["windows"][2]["consumer"],"6")
        self.assertEqual(r["decisions"][0]["compare"]["441605"]["rage"],"at_least_40")

    def test_wrong_consumer_or_foreign_gain(self):
        events=[dict(self.ravage(1,1),target="4"), self.ravage(2,2,"REFRESH"),
                self.ravage(4,22,"REMOVED")]
        s=audit(events,button(3,22,400254))["signals"]["Ravage"]
        self.assertEqual(s["outcomes"],{"removed":1})
        self.assertEqual(s["issues"][0]["line"],"2")

    def test_partial_and_death(self):
        events=[self.ravage(1,1),dict(aura(2,2),event="UNIT_DIED"),self.ravage(3,3,"REMOVED")]
        s=audit(events,button(4,3,441605))["signals"]["Ravage"]
        self.assertEqual(s["outcomes"],{"life":1})
        self.assertEqual(s["issues"][0]["reason"],"missing start")

    def test_multiple_consumers_not_paired(self):
        events=[aura(1,1,1308176),aura(5,2,1308176,"REMOVED")]
        s=audit(events,button(2,1.98,400254),button(3,2,441605))["signals"]["DreamConduit"]
        self.assertEqual(s["outcomes"],{"removed":1})
        self.assertTrue(s["issues"])

    def test_distinct_effects_and_protected_gcd(self):
        events=[aura(1,1,93622),aura(2,1,1301286),aura(5,3,93622,"REFRESH"),
                aura(6,3,1301286,"REFRESH")]
        s=audit(events,button(3,1.6,22842),button(4,2.8,213771,Gore="1",GorestainedClaws="1",
            mangle_age_s="3",aura_age_s='{"GorestainedClaws":1.8}'))
        self.assertIn("empowered Mangle",s["leads"][0]["inspect"])
        self.assertEqual([x["inspect"] for x in s["refreshes"]],[["4"],["4"]])

    def test_no_self_gain_or_unresolved_spend(self):
        def sample(i,t,v,cost="0",sid=33917):
            return dict(aura(i,t,sid),power=str(v),power_type="1",max_power="1200",
                        cost=cost,event="SPELL_CAST_SUCCESS")
        cases=[(sample(1,1,380),38),(sample(1,1,810,"400",192081),41),
               (sample(1,1,810,"400",441605),""),(sample(1,.1,500),"")]
        for earlier,expected in cases:
            row=button(2,2,33917)
            windows.local_rage([row],[earlier,sample(2,2,590)],"3")
            self.assertEqual(row["rage_before_estimate"],expected)
        row=button(2,2,33917)
        windows.local_rage([row],[sample(1,1,460),sample(3,1.997,650)],"3")
        self.assertEqual(windows.resource(row),"unknown")

    def test_no_hidden_proc_or_unflagged_gcd(self):
        b=button(2,2,213771,Ravage="1")
        events=[self.ravage(1,1),self.ravage(3,3,"REFRESH")]
        with patch("moments.load",return_value=({"guid":"3","spec":104},
                  dict(canonical=1,counts_match=True,gaps={},files_sha256={}),events,{"2":b})):
            result=rotation.audit(None)
            note=dict(status="unknown",reason="no rage",evidence="2")
            self.assertEqual(result["unreviewed_buttons"],["2"])
            notes=dict(abilities={"213771":note},buttons={"2":note},fingerprint=result["fingerprint"])
            with self.assertRaisesRegex(ValueError,"windows"):
                rotation.audit(None,assessment=notes)
            notes["windows"]={"1":note,"3":note}
            self.assertEqual(rotation.audit(None,assessment=notes)["unreviewed_windows"],[])

    def test_spare_cooldown_without_moving_next_cast(self):
        casts={i:button(i,t,sid) for i,(t,sid) in enumerate(
              [(10,204066),(68.5,33917),(72,77758),(133,204066)])}
        spans=insertions(casts,151,{"204066":60})["204066"]["windows"]
        self.assertEqual(len(spans),1)
        self.assertEqual(spans[0]["interior_gaps"],[dict(first=70,last=70.5,between=["1","2"])])
        self.assertEqual(insertions(casts,151,{"204066":63})["204066"]["windows"],[])
        self.assertEqual(insertions({},50,{"5":60})["5"]["windows"][0]["last"],50)

    def test_key_header_only_directly_after_initial_roster(self):
        with tempfile.TemporaryDirectory() as path:
            f=Path(path)/"key.txt"
            roster=[f"COMBATANT_INFO,Player-1-{i},104,[]" for i in range(5)]
            for middle,ok in [(roster+[VERSION],True),(roster+[VERSION,VERSION],False),
                              (roster+[VERSION+"9"],False),(roster+["UNIT_DIED",VERSION],False),
                              (roster[:-1]+[VERSION],False)]:
                data=[VERSION,'CHALLENGE_MODE_START,"Place",42,7,10',*middle,
                      "CHALLENGE_MODE_END,42,1,10,1234"]
                f.write_text("".join(f"12/28/2026 10:00:{int(i==len(data)-1):02d}.000  {x}\n"
                                    for i,x in enumerate(data)))
                self.assertEqual(bool(next(review.scan(f,"key"))["end"]),ok)

    def test_dot_gap_uses_instance_and_life(self):
        removal=dict(aura(1,1,451177,"REMOVED"),target="Creature-1")
        gain=dict(aura(3,3,451177),target="Creature-1")
        actions=[dict(seconds=2,line="2",before={"Ravage":"1"})]
        self.assertEqual(dot_gaps([removal,dict(gain,target="Creature-2")],"3",actions),[])
        self.assertEqual(dot_gaps([removal,dict(aura(2,2),event="UNIT_DIED"),gain],"3",actions),[])
        self.assertEqual(dot_gaps([removal,gain],"3",actions)[0]["ravage_up"],["2"])
