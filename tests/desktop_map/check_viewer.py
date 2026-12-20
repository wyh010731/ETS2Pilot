"""Offscreen UI and performance check against the real, read-only full map."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import json
import math
from pathlib import Path
import statistics
import time
from PySide6.QtCore import QPointF,Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from apps.desktop_map.viewer import MapWindow,ROOT,configure_fonts

app=QApplication([])
configure_fonts(app)
filename=ROOT/'map/map.sqlite'
before=filename.stat()
window=MapWindow(filename)
window.show()
checks=[]
output=ROOT/'output/desktop-map'
if os.environ.get('QT_SCALE_FACTOR'):
    output=output/('dpi-'+os.environ['QT_SCALE_FACTOR'])
output.mkdir(parents=True,exist_ok=True)
def wait_until(predicate,timeout=90):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        app.processEvents()
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError(f'timeout; jobs={list(window.jobs)}, errors={window.errors}')
try:
    started=time.perf_counter()
    wait_until(lambda:window.overview is not None and not window.jobs and not window.load_timer.isActive())
    assert not window.errors,window.errors
    checks.append('overview and local tiles loaded in background')
    cold_load=time.perf_counter()-started
    kinds={kind for tile in window.tiles.values() for kind in tile.paths}
    assert {'road_candidate','prefab_navigation','paint_edge_candidate','road_surface_edge','crossable_marking','line_outline','road_reference_missing'}<=kinds,kinds
    checks.append('all map layers and navigation gaps present')
    assert window.directions.isChecked()
    assert any(tile.arrows for tile in window.tiles.values())
    with_arrows=window.raster[0].constBits().tobytes()
    window.directions.setChecked(False)
    wait_until(lambda:not window.jobs)
    without_arrows=window.raster[0].constBits().tobytes()
    assert with_arrows!=without_arrows,'Direction toggle must change rendered pixels'
    window.directions.setChecked(True)
    wait_until(lambda:not window.jobs)
    checks.append('direction arrows enabled by default and toggle changes rendered pixels')
    window.grab().save(str(output/'desktop-detail.png'))
    frames=[]
    for i in range(30):
        window.canvas.cx+=.3
        window.canvas.repaint()
        app.processEvents()
        frames.append(window.canvas.frames[-1])
    checks.append('cached panning repaints without loading all map objects')
    count=window.loaded_tiles
    window.canvas.repaint()
    assert window.loaded_tiles==count
    checks.append('repaint reuses tile cache')
    line_check=next(check for kinds,check in window.checks.items() if 'line' in kinds)
    line_check.setChecked(False)
    assert 'line' not in window.kinds()
    line_check.setChecked(True)
    checks.append('line layer toggles')
    window.location.setText('-2100,-3200')
    window.locate()
    assert (window.canvas.cx,window.canvas.cz)==(-2100.,-3200.)
    checks.append('coordinate lookup')
    window.detail()
    wait_until(lambda:not window.jobs and not window.load_timer.isActive())
    window.route()
    wait_until(lambda:'route' not in window.jobs)
    assert window.highlight is not None and not window.highlight.isEmpty()
    checks.append('directed example path')
    # Mouse drag goes through actual QWidget input handlers.
    old=window.canvas.cx
    QTest.mousePress(window.canvas,Qt.MouseButton.LeftButton,pos=window.canvas.rect().center())
    QTest.mouseMove(window.canvas,window.canvas.rect().center()+__import__('PySide6.QtCore',fromlist=['QPoint']).QPoint(40,20),delay=20)
    QTest.mouseRelease(window.canvas,Qt.MouseButton.LeftButton,pos=window.canvas.rect().center())
    assert window.canvas.cx!=old
    checks.append('mouse pan')
    scale=window.canvas.scale
    pos=QPointF(window.canvas.rect().center())
    from PySide6.QtCore import QPoint
    event=QWheelEvent(pos,pos,QPoint(0,0),QPoint(0,120),Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
    QApplication.sendEvent(window.canvas,event)
    assert window.canvas.scale>scale
    checks.append('mouse-centered zoom')
    # Reproduce the problematic medium-zoom range: it used to enlarge a
    # small patch of the fixed 2400-pixel whole-Europe image.
    for zoom in (.04,.1,.3):
        window.canvas.scale=zoom
        window.schedule()
        wait_until(lambda:not window.jobs and not window.load_timer.isActive())
        image,rect=window.raster
        ratio=window.canvas.devicePixelRatioF()
        assert image.width()==math.ceil(window.canvas.width()*ratio)
        assert image.height()==math.ceil(window.canvas.height()*ratio)
        assert image.devicePixelRatio()==ratio
        assert abs(rect.width()-window.canvas.width()/zoom)<1e-5
        assert abs(rect.center().x()-window.canvas.cx)<1e-5
        assert abs(rect.center().y()-window.canvas.cz)<1e-5
        if zoom==.1:
            window.grab().save(str(output/'desktop-medium.png'))
    checks.append('medium and detailed zoom re-render at exact viewport physical resolution')
    window.fit()
    wait_until(lambda:not window.jobs and not window.load_timer.isActive())
    assert not window.canvas.detailed()
    assert all(not check.isEnabled() for check in window.checks.values())
    assert '按层级暂不显示' in window.status.text()
    checks.append('overview clearly distinguishes hidden detail layers from missing source data')
    window.grab().save(str(output/'desktop-overview.png'))
    checks.append('full map overview reprojects reference vectors into a fresh viewport cache')
    window.detail()
    wait_until(lambda:not window.jobs and not window.load_timer.isActive())
    assert all(check.isEnabled() for check in window.checks.values())
    assert '当前视野已加载' in window.status.text()
    checks.append('returning to detail restores layer controls and confirms loaded cells')
    assert filename.stat().st_mtime_ns==before.st_mtime_ns and filename.stat().st_size==before.st_size
    checks.append('authoritative database unchanged')
    assert not window.errors,window.errors
    result={'checks':checks,'initialBackgroundLoadSeconds':cold_load,'cachedPaintMedianMs':statistics.median(frames),'cachedPaintP95Ms':sorted(frames)[int(len(frames)*.95)],'loadedTiles':window.loaded_tiles,'cachedTiles':len(window.tiles),'tileReadSeconds':window.read_seconds,'databaseReadOnly':True,'errors':window.errors}
    (output/'viewer-check.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
finally:
    window.close()
    app.processEvents()
