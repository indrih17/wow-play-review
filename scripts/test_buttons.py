import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import buttons
import rotation
from test_rotation import URL, row


def aura(i, t, sid=1308647, kind="APPLIED"):
    return dict(line=str(i), seconds=str(t), event="SPELL_AURA_"+kind,
                id=str(sid), target="3", source="3")


def button(i, t, sid=8921, **overrides):
    data = dict(Bear="1", Incarnation="0", AnsweredCalling="1", mangle_age_s="1.1",
                thrash_age_s="2.276", snapshot_s=str(t-.015), GalacticGuardian="0")
    return row(i, t, sid, **dict(data, **overrides))


def audit(events, *casts, swings=()):
    return buttons.audit("3", events, {x["line"]:x for x in casts}, swings)


class ButtonReview(unittest.TestCase):
    def test_boss_single_moonfire_after_spirit(self):
        r = audit([aura(1, .719)], button(2, 1.625, 33917), button(3, 2.767),
                  button(4, 3.938), button(5, 5.087, 77758),
                  swings=[(2624,"47",""),(4569,"47","")])
        self.assertEqual(len(r["decisions"]), 4)
        x = r["decisions"][1]
        self.assertEqual(x["compare"]["77758"]["witnesses"], ["AnsweredCalling 1"])
        self.assertFalse(x["compare"]["33917"]["witnesses"])
        self.assertEqual(x["before"]["swings"][0]["target"], "47")
        self.assertEqual(x["after"]["next_use"]["77758"], 5.087)
        self.assertIn("3", [q["line"] for q in r["leads"]])

    def test_queue_and_future_are_not_preconditions(self):
        for t in (1.7, 1.99, 2, 2.022):
            r = audit([aura(1,t,93622)], button(2,2,Gore="1"))
            self.assertFalse(r["leads"])
        x = audit([aura(1,2.022,93622)],button(2,2))["decisions"][0]
        self.assertIn("Gore", x["after"]["aura_events"])

    def test_maul_vs_mangle(self):
        r = audit([aura(1,1,93622),aura(2,2.1,93622,"REFRESH")],
                  button(3,2,6807,Gore="1",DreamConduit="0",mangle_age_s="4"))
        self.assertIn("Mangle",r["leads"][0]["inspect"])
        self.assertEqual(r["decisions"][0]["after"]["aura_events"]["Gore"][1],"REFRESH")

    def test_consumed_reset(self):
        self.assertFalse(audit([aura(1,.2,93622)],button(2,2,Gore="1"))["leads"])

    def test_refresh_and_protected_gcd(self):
        events = [aura(1,1,1301286),aura(2,4,1301286,"REFRESH")]
        r = audit(events,button(3,2,22842,GorestainedClaws="1"),
                  button(4,3,GorestainedClaws="1",mangle_age_s="8"))
        self.assertEqual(r["refreshes"][0]["inspect"],["4"])
        self.assertEqual([x["line"] for x in r["leads"]],["4"])

    def test_life_boundary_and_wrong_actor(self):
        r = audit([aura(1,1),dict(aura(2,1.1),event="UNIT_DIED"),dict(aura(3,1.2),target="4")],
                  button(4,2),swings=[(1001,"47","")])
        self.assertFalse(r["leads"])
        self.assertNotIn("swings",r["decisions"][0]["before"])

    def test_resource_constraints(self):
        for rage, warning, expected in (("40","",True), ("26","",False), ("40","boundary",False)):
            b = button(1,5,AnsweredCalling="0",DreamConduit="1",rage_confidence="estimated",
                       rage_warning=warning,rage_before_estimate=rage,aura_age_s='{"DreamConduit":3}')
            self.assertEqual(bool(audit([],b)["leads"]),expected)

    def test_nominal_edge_is_separate(self):
        r = audit([], button(1,1,33917,Incarnation="1"),button(2,2,77758,Incarnation="1"),
                  button(3,3,Incarnation="1",mangle_age_s="2"))
        self.assertEqual(r["leads"][-1]["inspect"],["Mangle timing only"])

    def test_ability_summary_cannot_cover_button(self):
        b = button(1,8,mangle_age_s="7")
        with patch("moments.load",return_value=({"guid":"3","spec":104},
                   dict(canonical=1,counts_match=True,gaps={},files_sha256={}),[],{"1":b})):
            r = rotation.audit(None)
            note = dict(status="unknown",evidence="button",reason="range")
            notes = dict(fingerprint=r["fingerprint"], abilities={"8921":note})
            with self.assertRaisesRegex(ValueError,"button decisions"):
                rotation.audit(None,assessment=notes)
            notes["buttons"]={"1":note}
            self.assertFalse(rotation.audit(None,assessment=notes)["unreviewed_buttons"])

    def test_auto_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/"batch-auto.json"
            run=dict(url=URL,spec=104,guid="3")
            stream=dict(url=URL,kind="rotation_auto",terminal=True,
                        view=URL+"&type=damage-done&view=events&ability=1",
                        pages=[[["00:01.100\tA Melee B 111","","3/3",["57","57.2"]]]])
            f.write_text(json.dumps(stream))
            self.assertEqual(rotation.effects(run,Path(tmp))[0]["auto"][0][1],"57.2")
            stream["pages"][0][0][3]=["57","58.2"]
            f.write_text(json.dumps(stream))
            self.assertIn("auto",rotation.effects(run,Path(tmp))[1])
