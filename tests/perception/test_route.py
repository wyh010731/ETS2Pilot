import unittest,struct
from ets2pilot.perception.route import HEADER,ITEM,decode_route

class RouteTests(unittest.TestCase):
    def blob(self,tasks):
        data=bytearray(96032);HEADER.pack_into(data,0,b'ETS2RTE1',1,len(tasks),100,42,0)
        for i,task in enumerate(tasks):ITEM.pack_into(data,32+16*i,*task)
        return data
    def test_order_unsigned_ids_and_empty_route(self):
        tasks=((0xffffffffffffffff,120.,60.),(12,30.,20.))
        self.assertEqual(decode_route(self.blob(tasks)),(tasks,100,42))
        self.assertEqual(decode_route(self.blob(()))[0],())
    def test_reject_invalid_packets(self):
        for tasks in (((0,1,1),),((1,float('nan'),1),),((1,-1,1),)):
            with self.assertRaises(ValueError):decode_route(self.blob(tasks))
        blob=self.blob(());struct.pack_into('<I',blob,12,6001)
        with self.assertRaises(ValueError):decode_route(blob)
        with self.assertRaises(ValueError):decode_route(b'bad')

if __name__=='__main__':unittest.main()
