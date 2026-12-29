"""Replay adversarial variants of the offline WCL capture."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import rendered
import wcl


URL = "https://www.warcraftlogs.com/reports/AAAAAAAAAAAAAAAA?fight=15&source=1"


class WclPanel(unittest.TestCase):
    def test_scoped_npc_instance(self):
        def replay(target, out):
            url = URL+"&target="+target
            data = dict(url=url, fight=15, source=1, spec=104, rows=[
                [100,"SPELL_CAST_SUCCESS",1,"9.1",33917,"Mangle"],
                [200,"DAMAGE_TAKEN","9.2",1,0,"Melee"]])
            wcl.normalize(url,data,out)
        with tempfile.TemporaryDirectory() as tmp:
            replay("9",Path(tmp)/"all")
            for target in ("9.1","9.2","8"):
                with self.subTest(target=target), self.assertRaisesRegex(ValueError,"target outside"):
                    replay(target,Path(tmp)/"wrong")

    def test_bad_seconds_or_pagination(self):
        self.assertEqual(rendered.stamp("120:59.999"), 7259999)
        with self.assertRaises(ValueError):
            rendered.stamp("00:60.000")
        view = URL + "&type=casts&view=events"
        for suffixes in [["&page=2"], ["&cursor=a"], ["", "&eventstart=2", "&eventstart=1"]]:
            with self.subTest(suffixes=suffixes), self.assertRaises(ValueError):
                rendered.check_view(URL, "casts", dict(
                    view=view, pages=[[n] for n in range(len(suffixes))], cursors=[view+s for s in suffixes]))

    def test_conflicting_enemy_instances_excluded(self):
        def part(kind, row, view=None):
            return dict(url=URL, kind=kind, terminal=True, pages=[[row]],
                        view=URL+"&type="+(view or kind)+"&view=events")
        pages = [dict(url=URL, kind="summary", terminal=True, pages=[{"deaths":"No data"}]),
                 part("counts", ["Mangle 100% 1\t1","33917"]),
                 part("casts", ["00:01.000\tCast\tMangle","33917","1/9.1"]),
                 part("mangle", ["00:01.010\tBear Mangle Enemy 999","33917","1/9.1",["9.2"]],
                      "damage-done&ability=33917"),
                 part("incoming", ["00:01.020\tEnemy hits Bear 999","","9.1/1",["9.2"]],"damage-taken")]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"batch-1.json").write_text(json.dumps(dict(kind="bundle",pages=pages)))
            info = rendered.convert(root, URL, 104, root/"out", "12.1.7")
            self.assertEqual(set(info["gaps"]), {"mangle", "incoming"})
            self.assertEqual([r[1] for r in info["rows"]], ["SPELL_CAST_SUCCESS"])
            hits = (root/"out/impacts.jsonl").read_text().splitlines()
            self.assertEqual(len(hits), 2)
            self.assertTrue(all("excluded" in json.loads(hit) for hit in hits))

    @unittest.skipUnless(shutil.which("node"), "Node needed for the browser fixture")
    def test_actor_link_context(self):
        root = Path(__file__).parent
        fixture = (root/"test_capture.js").read_text(encoding="utf-8")
        for link, error in [("?source=1&target=331.1", None), ("?resource=1", None),
                            ("?source=1&source=2", "Ambiguous actor link"),
                            ("?fight=16&source=1", "another report or fight")]:
            with self.subTest(link=link):
                probe = fixture.replace('"?source=1","?spell=77758"', json.dumps(link)+',"?spell=77758"', 1)
                result = subprocess.run(["node","-"], input=probe, text=True, encoding="utf-8",
                                        cwd=root, capture_output=True)
                if error:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(error, result.stderr)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    casts = json.loads(result.stdout)["pages"][2]
                    self.assertEqual(casts["pages"][0][0][2], "")
