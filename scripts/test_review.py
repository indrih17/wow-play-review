import json,csv,unittest,tempfile
from pathlib import Path
from decisions import replay
from wcl import normalize
from check_actor import build
from rendered import profile
from contextlib import redirect_stdout
import io

class Review(unittest.TestCase):
    def play(self,events,expected=None):
        link="https://www.warcraftlogs.com/reports/AAAAAAAAAAAAAAAA?fight=2&source=3"
        data=dict(url=link,fight=2,source=3,rows=events,spec=104,expected=expected)
        with tempfile.TemporaryDirectory() as td,redirect_stdout(io.StringIO()):
            root=Path(td)/"test"
            normalize(link,data,root)
            report=replay(root)
            with (root/"decisions.csv").open(encoding="utf-8-sig") as f:return report,list(csv.DictReader(f))

    def test_strict_before(self):
        _,rows=self.play([[100,"SPELL_AURA_APPLIED",3,3,93622,"Gore"],
            [997,"SPELL_AURA_REMOVED",3,3,93622,"Gore"],[1000,"SPELL_CAST_SUCCESS",3,7,33917,"Mangle"],
            [1000,"SPELL_AURA_APPLIED",3,3,192081,"Ironfur"],[2100,"SPELL_CAST_SUCCESS",3,7,77758,"Thrash"]])
        self.assertEqual([(r["Gore"],r["Ironfur"]) for r in rows],[("1","?"),("0","1")])
        self.assertIn("boundary",rows[0]["review"])

    def test_companions(self):
        rep,rows=self.play([[1000,"SPELL_CAST_SUCCESS",3,5,93985,"Skull Bash"],
            [1002,"SPELL_CAST_SUCCESS",3,5,106839,"Skull Bash"],[1003,"SPELL_CAST_SUCCESS",3,6,93985,"Skull Bash"],
            [1005,"SPELL_CAST_SUCCESS",3,5,93985,"Skull Bash"]])
        # Two candidates for one canonical cast cannot be resolved by row order.
        self.assertEqual(rep["categories"],dict(off=1,unpaired=3))
        self.assertEqual(len(rows),4)
        rep,_=self.play([[1000,"SPELL_CAST_SUCCESS",3,5,93985,"Skull Bash"],
                         [1002,"SPELL_CAST_SUCCESS",3,5,106839,"Skull Bash"]])
        self.assertEqual(rep["categories"],dict(companion=1,off=1))

    def test_death_and_edge(self):
        rep,rows=self.play([[10,"SPELL_AURA_APPLIED",3,3,102558,"Incarnation"],[20,"SPELL_AURA_APPLIED_DOSE",3,3,192081,"Ironfur",4],
           [500,"SPELL_CAST_SUCCESS",3,7,33917,"Mangle","","1",40,100],[900,"UNIT_DIED",7,3,0,"Death"],
           [2010,"SPELL_CAST_SUCCESS",3,7,77758,"Thrash"]])
        self.assertEqual(rows[0]["Ironfur"],"4")
        self.assertEqual(rows[1]["Ironfur"],"?")
        self.assertEqual(rows[1]["last_power"],"?")
        self.assertFalse(rep["closed_windows"])

    def test_failed_controls(self):
        with self.assertRaises(ValueError):self.play([[10,"SPELL_CAST_SUCCESS",3,7,77758,"Thrash"]],{"77758":2})

    def test_scaled(self):
        run={"profile":{"talents":"AAAAAAAAAAAA","slots":{"head":{"id":"100","ilevel":"324"}}}}
        self.assertIn("ilevel=380",build(run,90,380,"druid/guardian/tank"))
        self.assertEqual(run["profile"]["slots"]["head"]["ilevel"],"324")
        run["profile"]["slots"]["head"]["id"]="100\ninput=x"
        with self.assertRaises(ValueError):build(run,90,None,"druid/guardian/tank")

    def test_cast_start(self):
        _,r=self.play([[100,"CAST_START_ESTIMATE",3,3,8936,"Regrowth"],[250,"SPELL_AURA_APPLIED",3,3,93622,"Gore"],
                       [1200,"SPELL_CAST_SUCCESS",3,3,8936,"Regrowth"]])
        self.assertEqual((r[0]["seconds"],r[0]["Gore"]),("0.1","?"))

if __name__=="__main__":unittest.main()
