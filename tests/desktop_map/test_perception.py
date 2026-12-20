import unittest
from types import SimpleNamespace
from PySide6.QtGui import QImage,QPainter,QColor
from PySide6.QtWidgets import QApplication,QWidget
from apps.desktop_map.perception import PerceptionPanel,draw_perception
from ets2pilot.perception.receiver import Actor,Scene

class PerceptionDrawingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def test_overlay_toggles_and_disconnection_remove_objects(self):
        canvas=QWidget();panel=PerceptionPanel(canvas)
        actor=Actor('vehicle:7','vehicle',0,0,0,1,0,0,0,2,3,6,5)
        ego=SimpleNamespace(x=0,z=0)
        panel.update_scene(Scene('live','fixture',(actor,),1),ego)
        def render():
            image=QImage(120,120,QImage.Format.Format_ARGB32);image.fill(QColor('black'))
            painter=QPainter(image);draw_perception(painter,panel,0,0,5,120,120);painter.end();return image
        visible=render();self.assertEqual(panel.table.rowCount(),1)
        panel.checks['vehicle'].setChecked(False);hidden=render();self.assertNotEqual(visible,hidden)
        panel.checks['vehicle'].setChecked(True);panel.update_scene(Scene(),ego)
        self.assertEqual(panel.table.rowCount(),0);self.assertEqual(render(),hidden)
        panel.close();canvas.close()
