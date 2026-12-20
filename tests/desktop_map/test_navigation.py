import time,unittest
from concurrent.futures import Future
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication,QWidget
from apps.desktop_map.navigation import NavigationPanel
from ets2pilot.perception.route import Route

class NavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_busy_frame_preserves_plan_and_cancel_rearms_same_route(self):
        canvas=QWidget();panel=NavigationPanel('unused',canvas)
        ego=SimpleNamespace(usable=True,received_monotonic=time.monotonic(),x=0,y=0,z=0,forward=(0,1))
        plan={'nodes':{'0000000000000001':(0,0,0)},'lanes':{'lane'},'successors':{},'geometry':{'lane':((0,0,0),(0,0,10))}}
        panel.key=(1,);panel.plan=plan;panel.nodes=plan['nodes'];panel.attempted=(1,);panel.last_live=time.monotonic()
        route=Route(message='导航正在更新')
        panel.receiver.poll=lambda ego:route
        panel.poll(ego)
        self.assertIs(panel.plan,plan);self.assertEqual(panel.key,(1,));self.assertTrue(panel.valid)
        route=Route(((1,10.,1.),),'live',True);panel.poll(ego)
        self.assertIs(panel.plan,plan)
        cached=panel.cached_path;panel.poll(ego)
        self.assertIs(panel.path,cached);self.assertIs(panel.cached_path,cached)
        route=Route((),'none',True);panel.poll(ego)
        self.assertIsNone(panel.plan);self.assertIsNone(panel.attempted);self.assertFalse(panel.valid)
        panel.close_receiver();panel.close();canvas.close()
