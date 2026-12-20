import fs from 'node:fs';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { fileURLToPath } from 'node:url';
export function pointPolylineGap(point, lines) {
  let best = Infinity;
  for (const points of lines) for (let i = 1; i < points.length; i++) {
    const a = points[i - 1], b = points[i], dx = b[0] - a[0], dz = b[2] - a[2], vx = point[0] - a[0], vz = point[2] - a[2], n = dx * dx + dz * dz, t = n ? Math.max(0, Math.min(1, (vx * dx + vz * dz) / n)) : 0;
    // Exclude a vertically separate path, even if its XZ projection crosses.
    if (Math.abs(point[1] - a[1] - t * (b[1] - a[1])) > 1) continue;
    best = Math.min(best, Math.hypot(vx - t * dx, vz - t * dz));
  } return best;
}
export function overlapAudit(output = 'output/road-boundaries') {
  const read = name => JSON.parse(fs.readFileSync(path.join(output, name))), features = read('boundaries.json'), wanted = new Set(features.map(f => f.roadUid)), byRoad = new Map();
  const db = new DatabaseSync('output/lanes-full/lane-map.sqlite', { readOnly: true });
  try {
    for (const r of db.prepare("SELECT geometry_json,properties_json FROM lanes WHERE kind='road_candidate'").iterate()) {
      const props = JSON.parse(r.properties_json), ids = (props.sourceUids ?? [props.sourceUid]).filter(id => wanted.has(id)); if (!ids.length) continue;
      const points = JSON.parse(r.geometry_json);
      for (const id of ids) { if (!byRoad.has(id)) byRoad.set(id, []); const range = props.sourceRanges?.find(s => s.roadUid === id); byRoad.get(id).push(range ? points.slice(range.firstPoint, range.lastPoint + 1) : points); }
    }
  } finally { db.close(); }
  function measure(fs) {
    const results = [];
    for (const f of fs) { const lines = byRoad.get(f.roadUid); if (!lines) continue; const gaps = [.15, .3, .5, .7, .85].map(t => pointPolylineGap(f.points[Math.round(t * (f.points.length - 1))], lines)).sort((a, b) => a - b); if (!Number.isFinite(gaps[2])) continue; results.push({ id: f.id, roadUid: f.roadUid, kind: f.kind, medianGapM: gaps[2], minSampleGapM: gaps[0], model: f.source.model, roadOffset: f.source.roadOffset ?? null }); }
    const near = results.filter(r => r.medianGapM < .3); return { compared: results.length, paintCompared: results.filter(r => r.kind === 'paint_edge_candidate').length, nearNavigation: near.length, paintNear: near.filter(r => r.kind === 'paint_edge_candidate').length, surfaceNear: near.filter(r => r.kind === 'road_surface_edge').length, near, results };
  }
  const current = measure(features), baselinePath = path.join(output, 'boundaries-before-offset-fix.json'), baseline = fs.existsSync(baselinePath) ? measure(JSON.parse(fs.readFileSync(baselinePath))) : null;
  const afterById = new Map(current.results.map(r => [r.id, r])), changes = (baseline?.near ?? []).map(old => ({ id: old.id, beforeMedianGapM: old.medianGapM, afterMedianGapM: afterById.get(old.id)?.medianGapM ?? null, roadOffset: afterById.get(old.id)?.roadOffset ?? null }));
  const summary = { thresholdM: .3, sampleFractions: [.15, .3, .5, .7, .85], sameSourceRoadRangesOnly: true, heightToleranceM: 1, before: baseline ? { compared: baseline.compared, nearNavigation: baseline.nearNavigation, paintNear: baseline.paintNear, surfaceNear: baseline.surfaceNear } : null, after: { compared: current.compared, nearNavigation: current.nearNavigation, paintNear: current.paintNear, surfaceNear: current.surfaceNear }, resolvedBaselineConflicts: changes.filter(c => c.afterMedianGapM !== null && c.afterMedianGapM >= .3).length, gameValidated: false };
  fs.writeFileSync(path.join(output, 'overlap-audit.json'), JSON.stringify({ summary, changes, remaining: current.near, measurements: current.results }, null, 2)); console.log(JSON.stringify(summary, null, 2)); return summary;
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) overlapAudit(process.argv[2]);
