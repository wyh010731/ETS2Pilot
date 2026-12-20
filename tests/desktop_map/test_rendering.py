import unittest
from PySide6.QtGui import QPainterPath
from apps.desktop_map.viewer import rasterize_overview,rasterize_view,Tile

class RenderingTests(unittest.TestCase):
    def test_overview_is_rendered_for_each_view_not_a_fixed_map_texture(self):
        path=QPainterPath()
        path.moveTo(-20000,-12000)
        path.lineTo(20000,12000)
        for scale in (.01,.05,.12):
            image,rect=rasterize_overview({'resolved':path},100,200,scale,640,480)
            self.assertEqual((image.width(),image.height()),(640,480))
            self.assertAlmostEqual(rect.width(),640/scale)
            self.assertAlmostEqual(rect.center().x(),100)
            self.assertAlmostEqual(rect.center().y(),200)
    def test_high_dpi_uses_physical_pixels_for_both_render_modes(self):
        path=QPainterPath()
        path.moveTo(0,0)
        path.lineTo(200,200)
        tile=Tile({'road_candidate':path},{},1,2,0)
        for ratio in (1,1.5,2):
            overview,_=rasterize_overview({'resolved':path},100,100,1,640,480,ratio)
            detail,_=rasterize_view([((0,0),tile)],100,100,1,640,480,{'road_candidate'},False,ratio)
            for image in (overview,detail):
                self.assertEqual(image.width(),int(640*ratio))
                self.assertEqual(image.height(),int(480*ratio))
                self.assertEqual(image.devicePixelRatio(),ratio)
    def test_subpixel_diagonal_keeps_antialiasing_when_zoomed_out(self):
        path=QPainterPath()
        path.moveTo(-900,-400)
        path.lineTo(900,400)
        image,_=rasterize_overview({'resolved':path},0,0,.1,240,180)
        # Anti-aliased edges contain intermediate colors, not just background
        # and the solid stroke color. This checks rendered output, not flags.
        colors={image.pixelColor(x,y).rgb() for x in range(240) for y in range(180)}
        self.assertGreater(len(colors),4)

if __name__=='__main__':
    unittest.main()
