import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import rotation

URL = "https://www.warcraftlogs.com/reports/AAAAAAAAAAAAAAAA?fight=2&source=3"


def row(i,t,sid,kind="gcd",**data):
    return dict(line=str(i),seconds=str(t),success_s=str(t),spell="button",
                id=str(sid),kind=kind,target="55",**data)


class Rotation(unittest.TestCase):
    def test_inventory(self):
        casts={"1":row(1,1,1),"2":row(2,2,2,"off"),"3":row(3,3,3,"companion"),
               "4":row(4,4,4,"unknown"),"5":row(5,5,5,"triggered")}
        inv=rotation.inventory(casts,{"6":"learned"})
        self.assertEqual(len(inv),6)
        self.assertEqual(inv["3"]["disposition"],"paired_only")
        self.assertEqual(inv["6"]["count"],0)
        self.assertEqual(inv["4"]["disposition"],"review")

    def test_activation(self):
        rules=json.loads((Path(__file__).resolve().parents[1]/"references/104.json").read_text())
        self.assertIn(1269658,rules["off"])
        self.assertNotIn(1269658,rules["triggered"])

    def test_unmatched_and_consumed(self):
        e=dict(id="1308176",event="SPELL_AURA_REMOVED",target="3",seconds="12",line="2")
        self.assertEqual(len(rotation.timeline("3",[e],{}, {},True)[1]),1)
        self.assertFalse(rotation.timeline("3",[e],{"1":row(1,12,6807)}, {},True)[1])
        self.assertFalse(rotation.timeline("3",[e],{}, {},False)[1])

    def test_outcome_channels(self):
        casts={"1":row(1,1,204066),"2":row(2,5,22842)}
        streams={"beam":[(11000,"414613","hit")],"beam2":[(2000,"1270292","tick")],
                 "frenzy":[(5000,"22842","Tick +0 (O: 123)")],"resilience":[(5050,"1278800","X absorbs 7")]}
        history,leads=rotation.timeline("3",[],casts,streams,True)
        self.assertEqual(len(leads),2)
        self.assertEqual(history["22842"][0]["frenzy"]["absorb_rows_in_window"],1)
        self.assertEqual(history["204066"][0]["beam2"]["nearby_rows"],1)
        self.assertFalse(rotation.timeline("3",[],casts,{},True)[1])

    def test_repeat(self):
        casts={"1":row(1,1,8921),"2":row(2,1.3,192081,"off"),
               "3":row(3,2,8921,GalacticGuardian="0",Gore="1",gore_since_mangle_s="0.9")}
        self.assertEqual(len(rotation.timeline("3",[],casts,{},True)[1]),1)
        death=dict(event="UNIT_DIED",seconds="1.5",target="3",line="7",id="")
        self.assertFalse(rotation.timeline("3",[death],casts,{},True)[1])
        casts["3"]["gore_since_mangle_s"]="0.03"
        self.assertFalse(rotation.timeline("3",[],casts,{},True)[1])

    def test_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/"batch-000.json"
            run=dict(url=URL,spec=104,guid="3")
            stream=dict(url=URL,kind="rotation_beam",terminal=True,
                        view=URL+"&type=damage-done&view=events&ability=414613",
                        pages=[[["00:01.100\thit","414613","3",[]]]])
            f.write_text(json.dumps(stream))
            self.assertIn("beam",rotation.effects(run,Path(tmp))[0])
            stream["pages"][0][0][2]="5"
            f.write_text(json.dumps(stream))
            self.assertIn("beam",rotation.effects(run,Path(tmp))[1])
            stream["view"]=stream["view"].replace("414613","1270292")
            f.write_text(json.dumps(stream))
            with self.assertRaises(ValueError):rotation.effects(run,Path(tmp))

    def test_no_silent_omissions(self):
        with patch("moments.load",return_value=({"guid":"3","spec":257},
                   dict(canonical=1,counts_match=None,gaps={},files_sha256={}),[],{"1":row(1,1,2)})):
            kit={"5":"uncast"}
            result=rotation.audit(None,kit)
            note=dict(evidence="e",reason="r",status="unknown")
            data=dict(fingerprint=result["fingerprint"],abilities={"2":note},buttons={"1":note})
            with self.assertRaises(ValueError):rotation.audit(None,kit,assessment=data)
            data["abilities"]["5"]=note
            self.assertEqual(rotation.audit(None,kit,assessment=data)["unreviewed"],[])
            with self.assertRaises(ValueError):rotation.audit(None,{"5":"different"},assessment=data)
