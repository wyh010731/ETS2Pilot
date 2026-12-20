"""Run real DLL control tests on separate names, without touching a live game."""
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from ets2pilot.telemetry import control
from tests.telemetry import test_control
from ets2pilot.telemetry.receiver import MappingReader

ROOT=Path(__file__).resolve().parents[2]
DLLS=ROOT/'.runtime/toolchains/control-test-dlls'

def test_reader(name='Local\\ETS2Pilot.Test.Ego.v1',**kwargs):
    return MappingReader(name,**kwargs)

def main():
    if not (DLLS/'ets2pilot_control.dll').exists():
        raise RuntimeError('Build isolated DLLs first: tools/telemetry/plugin/build.ps1 -IsolatedTests')
    namespace='Local\\ETS2Pilot.Test.'
    with patch.dict(os.environ,ETS2PILOT_TEST_DLL_DIRECTORY=str(DLLS)), \
         patch.object(control,'NAME',namespace+'Control.v1'), \
         patch.object(control,'PACKET_LOCK',namespace+'Control.Packet.v1'), \
         patch.object(control,'FEEDBACK_NAME',namespace+'Control.Status.v1'), \
         patch.object(test_control,'NAME',namespace+'Control.v1'), \
         patch.object(test_control,'MappingReader',test_reader):
        result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(test_control.NativeControlTests))
        return 0 if result.wasSuccessful() and not result.skipped else 1

if __name__=='__main__': raise SystemExit(main())
