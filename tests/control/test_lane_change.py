import unittest
from types import SimpleNamespace
from unittest.mock import patch
from ets2pilot.control.lane_change import connect_sibling

class LaneChangeTests(unittest.TestCase):
    def test_early_change_enters_reachable_lane(self):
        a=((0,0,0),(0,0,-200));b=((4.5,0,0),(4.5,0,-200))
        plan=dict(geometry={'a':a,'b':b},successors={},generated=frozenset(),lanes=frozenset(('b',)),destination_reachable=frozenset(('b',)))
        ego=SimpleNamespace(x=0,y=0,z=-10,forward=(0,-1))
        with patch('ets2pilot.control.lane_change.map_outlines',return_value=[]):
            self.assertTrue(connect_sibling('unused',plan,'a',a,ego,['b']))
        virtual=plan['successors']['a'];self.assertEqual(plan['successors'][virtual],'b')
        self.assertEqual(plan['geometry']['a'][-1],plan['geometry'][virtual][0])
        self.assertEqual(plan['geometry'][virtual][-1],plan['geometry']['b'][0])
        self.assertIn('a',plan['destination_reachable'])
    def test_insufficient_runup_does_not_jump_sideways(self):
        a=((0,0,0),(0,0,-20));b=((4.5,0,0),(4.5,0,-20))
        plan=dict(geometry={'b':b},destination_reachable={'b'})
        ego=SimpleNamespace(x=0,y=0,z=-15,forward=(0,-1))
        self.assertFalse(connect_sibling('unused',plan,'a',a,ego,['b']))
