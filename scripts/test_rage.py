import json
import tempfile
import unittest
from pathlib import Path
from rage import annotate, merge
import evidence


class RageTest(unittest.TestCase):
    def run_case(self, t, sid, points, events=(), bear=1):
        row=dict(seconds=t/1000,id=sid,Bear=bear,kind="gcd")
        pages=[dict(start=0,end=59000,values=points)] if points else []
        annotate([row],events,"1",pages)
        return row["rage_before_estimate"],row["rage_basis"]

    def test_preceding_gain(self):
        gain=dict(seconds=11.054,id="77758",event="RAGE_GAIN",target="1",source="1",dose=5)
        points=[[10500,23],[11054,23],[11054,28],[12000,28]]
        self.assertEqual(self.run_case(11057,"77758",points,[gain]),(23,"linked_gain"))
        self.assertEqual(self.run_case(11057,"77758",points),("","mixed"))
        points[0][0]=2000
        self.assertEqual(self.run_case(11057,"77758",points,[gain]),("","old"))

    def test_swipe(self):
        points=[[47317,33],[49000,33],[49000,40]]
        self.assertEqual(self.run_case(48036,"213771",points),(33,"stable"))
        self.assertEqual(self.run_case(49000,"213771",points),(33,"before_same_ms"))
        self.assertEqual(self.run_case(48036,"213771",points,bear=0),("","form"))
        self.assertEqual(self.run_case(48036,"213771",[]),("","no_graph"))

    def test_death_zero(self):
        points=[[1000,0],[3000,10]]
        death=dict(seconds=1.2,event="UNIT_DIED",source="",target="1")
        self.assertEqual(self.run_case(2000,"1",points),(0,"stable"))
        self.assertEqual(self.run_case(2000,"1",points,[death]),("","gap"))

    def test_bad_capture(self):
        page=lambda v:dict(start=0,end=5000,values=[[1000,v]])
        with self.assertRaises(ValueError):merge([page(1),page(2)])
        with self.assertRaises(ValueError):merge([page(32.2)])
        gain=dict(seconds=2,id="1",event="RAGE_GAIN",target="1",source="1",dose=5)
        with self.assertRaises(ValueError):annotate([], [gain],"1",[page(1)])

    def test_scope_and_options(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/"profile.json"
            for url,flask in [("other","disabled"),("here","abc\ninput=x")]:
                p.write_text(json.dumps(dict(url=url,source="Buffs",flask=flask)))
                with self.assertRaises(ValueError):evidence.read(p,dict(url="here"))

    def test_return_to_bear_needs_a_new_sample(self):
        events=[dict(seconds=t,event="SPELL_AURA_"+kind,source="1",target="1",id="5487")
                for t,kind in [(.8,"REMOVED"),(2.3,"APPLIED")]]
        self.assertEqual(self.run_case(3200,"33917",[[700,80],[4000,10]],events),("","form_change"))
        self.assertEqual(self.run_case(3200,"33917",[[700,80],[2500,10],[4000,10]],events),(10,"stable"))

    def test_conflict_between_samples(self):
        pages=[dict(start=0,end=59000,values=[[54900,80],[59000,80],[59000,75]]),
               dict(start=55000,end=90000,values=[[55500,10],[58800,10]])]
        for pair in (pages,pages[::-1]):
            with self.assertRaises(ValueError):merge(pair)
            rows=[dict(seconds=s,id="33917",Bear=1,kind="gcd") for s in (55.2,56.5)]
            report=annotate(rows,[],"1",pair)
            self.assertEqual(report["conflicting_intervals_ms"],[(55500,58800)])
            self.assertEqual(rows[0]["rage_before_estimate"],80)
            self.assertEqual((rows[1]["rage_basis"],rows[1]["rage_before_estimate"]),("graph_conflict",""))

    def test_disputed_gain_and_recovery(self):
        gain=dict(seconds=1,id="77758",event="RAGE_GAIN",target="1",source="1",dose=10)
        rows=[dict(seconds=s,id="33917",Bear=1,kind="gcd") for s in (1,1.5,2.1)]
        pages=[dict(start=0,end=3000,values=[[500,40],[1000,40],[2000,40],[3000,40]])]
        report=annotate(rows,[gain],"1",pages)
        self.assertEqual([r["rage_warning"] for r in rows],["same_ms_order","unreconciled_gain",""])
        self.assertEqual(report["confidence"],{"estimated":1,"review":2})
        self.assertEqual(report["matched_gains"],0)
        self.assertEqual(report["gcd_estimated"],3)

