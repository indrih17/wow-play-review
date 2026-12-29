"""Check which Rage values can support a player-facing conclusion."""
import unittest

from rage import annotate


def event(t, kind, spell="", dose=None):
    return dict(seconds=t / 1000, event=kind, source="1", target="1", id=spell, dose=dose)


class ResourcePanel(unittest.TestCase):
    def run_case(self, extra=(), points=(), **attrs):
        row = dict(seconds=1, id="33917", Bear=1, kind="gcd", **attrs)
        values = [[400, 40], [500, 40], [500, 55], *points, [1200, 55]]
        page = dict(start=0, end=1200, values=values)
        events = [event(500, "RAGE_GAIN", "77758", 15), *extra]
        annotate([row], events, "1", [page])
        return row

    def test_graph_alone_or_incomplete_gains(self):
        row = dict(seconds=1, id="33917", Bear=1, kind="gcd")
        page = dict(start=0, end=1200, values=[[500, 0], [1200, 0]])
        report = annotate([row], [], "1", [page])
        self.assertEqual((row["rage_before_estimate"], row["rage_confidence"]), (0, "review"))
        self.assertEqual(report["warnings"], {"gain_stream_unverified": 1})
        self.assertEqual(self.run_case(rage_gains_2s="")["rage_confidence"], "review")
        self.assertEqual(self.run_case(rage_gains_2s=0)["rage_confidence"], "estimated")

    def test_resurrection_requires_later_observation(self):
        res = [event(800, "SPELL_RESURRECT", "20484")]
        for points in ([], [[800, 55]]):
            self.assertEqual(self.run_case(res, points)["rage_before_estimate"], "")
        self.assertEqual(self.run_case(res, [[850, 10]])["rage_before_estimate"], 10)

    def test_form_boundary_at_cast(self):
        row = self.run_case([event(1000, "SPELL_AURA_REMOVED", "5487")])
        self.assertEqual(row["rage_before_estimate"], "")

    def test_ironfur_after_sample_or_in_guard(self):
        cast = lambda t: event(t, "SPELL_CAST_SUCCESS", "192081")
        for t, points in [(800, []), (800, [[800, 55]]), (995, [[998, 55]])]:
            row = self.run_case([cast(t)], points)
            self.assertEqual((row["rage_before_estimate"], row["rage_warning"]), (55, "ironfur_unverified"))
        row = self.run_case([cast(800)], [[800, 55], [800, 15]])
        self.assertEqual((row["rage_before_estimate"], row["rage_confidence"]), (15, "estimated"))

    def test_single_sample_jump_in_guard(self):
        row = self.run_case(points=[[995, 15]])
        self.assertEqual((row["rage_before_estimate"], row["rage_warning"]), (15, "guard_discontinuity"))
        self.assertEqual(self.run_case(points=[[995, 55]])["rage_confidence"], "estimated")


if __name__ == "__main__":
    unittest.main()
