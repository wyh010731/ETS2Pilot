"""Check the desktop reference sidecar against authoritative source UID/bounds."""
import hashlib
import json
from pathlib import Path
import sys

root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
from ets2pilot.mapdata import database
filename=root/'map/map.sqlite'
stat=filename.stat()
digest=hashlib.sha256(f'{filename}:{stat.st_size}:{stat.st_mtime_ns}'.encode()).hexdigest()[:16]
cache=root/'output/desktop-map'/('reference-index-'+digest+'.sqlite')
if not cache.is_file():
    raise RuntimeError('请先运行查看器或 check_viewer.py，生成当前数据库的参考线缓存')
with database.connect(filename) as db:
    db.execute('ATTACH DATABASE ? AS refs',(cache.as_uri()+'?mode=ro',))
    count=db.execute('SELECT count(*) FROM refs.features').fetchone()[0]
    assert count==db.execute('SELECT count(*) FROM road_references').fetchone()[0]
    assert count==db.execute('SELECT count(*) FROM refs.feature_index').fetchone()[0]
    assert db.execute('''SELECT count(*) FROM road_references r LEFT JOIN refs.features f ON f.uid=r.uid
        WHERE f.uid IS NULL''').fetchone()[0]==0
    assert db.execute('''SELECT count(*) FROM refs.features f LEFT JOIN road_references r ON r.uid=f.uid
        WHERE r.uid IS NULL''').fetchone()[0]==0
    assert db.execute('''SELECT count(*) FROM refs.features f JOIN road_status s ON s.uid=f.uid
        WHERE s.status<>f.status''').fetchone()[0]==0
    checked=0
    for row in db.execute('''SELECT r.geometry_json,i.min_x,i.max_x,i.min_z,i.max_z
            FROM refs.features f JOIN refs.feature_index i ON i.rowid=f.id
            JOIN road_references r ON r.uid=f.uid'''):
        for p in json.loads(row[0]):
            assert row[1]-.001<=p[0]<=row[2]+.001 and row[3]-.001<=p[2]<=row[4]+.001
        checked+=1
    assert checked==count
result={'sourceReferenceUIDs':count,'cachedReferenceUIDs':count,'missing':0,'extra':0,'statusMismatches':0,'spatialBoundsChecked':checked,'explorationFilterApplied':False}
output=root/'output/completeness-audit/desktop-reference.json'
output.parent.mkdir(parents=True,exist_ok=True)
output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False,indent=2))
