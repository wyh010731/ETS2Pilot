import math,unittest
from ets2pilot.telemetry.vehicle import HEADER,WHEEL,SIZE,decode,geometry,equivalent_curvature

class VehicleTests(unittest.TestCase):
    def test_multiaxle_curvature_sign_and_geometry(self):
        for curvature in (-.03,0.,.03):
            wheels=[]
            for z in (-2.,0.,2.,3.):
                for x in (-1.,1.):
                    angle=math.atan((.02-curvature*z)/(1+curvature*x))
                    wheels.append(dict(x=x,z=z,angle_rad=angle,valid=31,flags=3))
            estimate=equivalent_curvature(wheels)
            self.assertAlmostEqual(estimate['curvature'],curvature)
            self.assertAlmostEqual(estimate['lateral_velocity_ratio'],.02)
            self.assertLess(estimate['rolling_residual'],1e-10)
        self.assertIsNone(equivalent_curvature([]))
    def test_protocol_units_and_geometry(self):
        b=bytearray(SIZE);HEADER.pack_into(b,0,b'ETS2VEH1',1,SIZE,2,7,42,1,10,4,1,0.,.1,0.,0)
        for i,(x,z,flags) in enumerate(((-1,-2,3),(1,-2,3),(-1,2,2),(1,2,2))):
            WHEEL.pack_into(b,72+i*32,x,0,z,.5,.01,flags,31,0)
        data=decode(b)
        self.assertAlmostEqual(data['wheels'][0]['angle_rad'],.01*math.tau,places=6)
        self.assertAlmostEqual(data['angular_rad_s'][1],.1*math.tau,places=6)
        self.assertEqual(geometry(data['wheels'])[0],4.)
        data['wheels'].append(dict(data['wheels'][0],z=5))
        self.assertIsNone(geometry(data['wheels'])[0])
    def test_invalid_protocol(self):
        with self.assertRaises(ValueError):decode(bytes(SIZE))
        with self.assertRaises(ValueError):decode(b'')

if __name__=='__main__':unittest.main()
