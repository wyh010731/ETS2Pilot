import unittest
from apps.desktop_map.viewer import direction_markers

class DirectionTests(unittest.TestCase):
    def test_opposite_travel_orders_produce_opposite_arrows(self):
        points=[[0,0,0],[0,0,-100]]
        forward=direction_markers(points)
        reverse=direction_markers(list(reversed(points)))
        self.assertTrue(all(m[3]==-1 for m in forward))
        self.assertTrue(all(m[3]==1 for m in reverse))
        self.assertEqual(next(m[1] for m in forward if m[4]==0),-50)
    def test_degenerate_segments_do_not_create_invalid_directions(self):
        self.assertEqual(direction_markers([[0,0,0],[0,10,0]]),[])
        markers=direction_markers([[0,0,0],[0,0,0],[10,0,0]])
        self.assertEqual(len(markers),1)
        self.assertEqual(markers[0][:4],(5.,0.,1.,0.))
    def test_curved_path_uses_its_local_segment_tangent(self):
        markers=direction_markers([[0,0,0],[50,0,0],[50,0,100]])
        middle=next(m for m in markers if m[4]==0)
        self.assertEqual(middle[:4],(50.,25.,0.,1.))

if __name__=='__main__':
    unittest.main()
