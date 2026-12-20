import unittest
from ets2pilot.mapdata.semantics import OBSERVATIONS,display_kind

class SemanticsTests(unittest.TestCase):
    def test_observed_barrier_and_marking_remain_distinct(self):
        barrier='06dd08e12c630030:marking-outline:0'
        marking='06dd08e1a2e30093:right_template:2:line:45000'
        self.assertEqual(display_kind(barrier,'line_outline'),'physical_boundary')
        self.assertFalse(OBSERVATIONS[barrier]['crossable'])
        self.assertEqual(display_kind(marking,'line'),'crossable_marking')
        self.assertTrue(OBSERVATIONS[marking]['crossable'])
        self.assertEqual(display_kind('other','line_outline'),'line_outline')
        self.assertEqual(display_kind('other','line'),'crossable_marking')
