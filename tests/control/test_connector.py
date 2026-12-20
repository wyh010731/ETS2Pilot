import unittest,math
from ets2pilot.control.connector import connect_endpoints,crosses_outlines

class ConnectorTests(unittest.TestCase):
    def test_outline_intersection_overlap_and_bridge_filter(self):
        line=((0,0,0),(0,0,-10))
        self.assertTrue(crosses_outlines(line,[[(-2,0,-5),(2,0,-5)]]))
        self.assertTrue(crosses_outlines(line,[[(0,0,-2),(0,0,-8)]]))
        self.assertFalse(crosses_outlines(line,[[(-2,5,-5),(2,5,-5)]]))
        self.assertIsNone(connect_endpoints(((0,0,10),(0,0,0)),((0,0,-20),(0,0,-30)),outlines=[[(-20,0,-10),(20,0,-10)]]))
    def test_multilane_gap_requires_explicit_mode(self):
        a=((0,0,10),(0,0,0));b=((15,0,-40),(18,0,-50))
        self.assertIsNone(connect_endpoints(a,b))
        points=connect_endpoints(a,b,multilane=True)
        self.assertIsNotNone(points);self.assertEqual(points[0],a[-1]);self.assertEqual(points[-1],b[0])
        self.assertTrue(all(q[2]<p[2] for p,q in zip(points,points[1:])))
    def test_small_gap_and_smooth_lateral_transition(self):
        a=((0,0,10),(0,0,0))
        for b in (((0,0,-2),(0,0,-12)),((4.5,0,-50),(4.5,0,-60))):
            points=connect_endpoints(a,b)
            self.assertIsNotNone(points);self.assertEqual(points[0],a[-1]);self.assertEqual(points[-1],b[0])
            first=(points[1][0]-points[0][0],points[1][2]-points[0][2])
            self.assertLess(abs(first[0])/math.hypot(*first),.02)
    def test_reject_opposite_grade_and_short_side_jump(self):
        a=((0,0,10),(0,0,0))
        for b in (((0,0,-20),(0,0,-10)),((0,5,-20),(0,5,-30)),((4.5,0,-2),(4.5,0,-12))):
            self.assertIsNone(connect_endpoints(a,b))
