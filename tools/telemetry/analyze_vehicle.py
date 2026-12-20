"""Offline identification diagnostics. Does not install or activate a model."""
import json
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[2]

def fit(x,y):
    a,b=np.linalg.lstsq(np.column_stack((x,np.ones(len(x)))),y,rcond=None)[0]
    prediction=a*x+b
    total=float(np.sum((y-y.mean())**2))
    return dict(gain=float(a),offset=float(b),rmse=float(np.sqrt(np.mean((prediction-y)**2))),r2=1-float(np.sum((prediction-y)**2))/total if total>1e-12 else None)

def analyze(rows):
    # Simulation time avoids treating background stalls/time scaling as dynamics.
    clean=[]
    for row in rows:
        if clean and row['simulation_us']<=clean[-1]['simulation_us']:continue
        if row.get('estimate') and row.get('effective_steering') is not None:clean.append(row)
    if len(clean)<10:raise ValueError('有效样本不足')
    t=np.array([r['simulation_us'] for r in clean],float)/1e6;t-=t[0]
    speed=np.array([r['speed'] for r in clean]);u=np.array([r['effective_steering'] for r in clean])
    k=np.array([r['estimate']['curvature'] for r in clean]);omega=np.array([r['vehicle']['angular_rad_s'][1] if r['vehicle']['angular_rad_s'] else np.nan for r in clean])
    moving=(speed>2)&np.isfinite(omega)
    summary=dict(samples=len(clean),wall_seconds=rows[-1]['time']-rows[0]['time'],simulation_seconds=float(t[-1]),
                 speed_kmh_range=[float(speed.min()*3.6),float(speed.max()*3.6)],effective_input_range=[float(u.min()),float(u.max())],moving_samples=int(moving.sum()),
                 input_to_geometric_curvature=fit(u,k),status='diagnostic_only_not_calibrated',
                 limitations=['Effective input is not the original command; command-to-wheel delay cannot be identified here.',
                              'Recorded steering/speed combinations are not uniformly covered; results must not be extrapolated outside the sampled conditions.',
                              'Geometric rolling model neglects tire slip and tandem-axle scrub.'])
    if moving.sum()<20:return summary
    index=np.where(moving)[0];cut=index[int(len(index)*.7)];train=moving&(np.arange(len(t))<cut)&(t>=1.)
    test=moving&(np.arange(len(t))>=cut)&(t>=1.)
    candidates=[]
    for delay in np.arange(0,1.001,.02):
        predicted=np.interp(t-delay,t,k)*speed
        result=fit(predicted[train],omega[train])
        candidates.append((result['rmse'],float(delay),result,predicted))
    _,delay,result,predicted=min(candidates,key=lambda x:x[0])
    residual=result['gain']*predicted[test]+result['offset']-omega[test]
    summary['geometric_curvature_to_yaw']=dict(delay_candidate_seconds=delay,training=result,validation_samples=int(test.sum()),
        validation_rmse_rad_s=float(np.sqrt(np.mean(residual**2))),
        validation_baseline_rmse_rad_s=float(np.sqrt(np.mean((predicted[test]-omega[test])**2))),
        delay_grid_rmse=[dict(seconds=d,rmse=r['rmse']) for _,d,r,_ in candidates])
    observed=omega[moving]/speed[moving]
    summary['curvature_comparison']=dict(rmse=float(np.sqrt(np.mean((k[moving]-observed)**2))),
        correlation=float(np.corrcoef(k[moving],observed)[0,1]),geometric_range=[float(k[moving].min()),float(k[moving].max())],observed_range=[float(observed.min()),float(observed.max())])
    summary['speed_bins']=[]
    for low,high in ((7.2,20),(20,40),(40,60),(60,80),(80,120)):
        mask=moving&(speed*3.6>=low)&(speed*3.6<high)
        item=dict(kmh=[low,high],samples=int(mask.sum()))
        if mask.sum()>=10:
            item['curvature_fit']=fit(k[mask],omega[mask]/speed[mask])
            item['effective_input_range']=[float(u[mask].min()),float(u[mask].max())]
        summary['speed_bins'].append(item)
    return summary

def main():
    path=ROOT/'log/telemetry/vehicle-identification.jsonl'
    report=analyze([json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()])
    target=path.with_name('vehicle-identification-analysis.json');target.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='geometric_curvature_to_yaw'},ensure_ascii=True))
    if 'geometric_curvature_to_yaw' in report:print(json.dumps({k:v for k,v in report['geometric_curvature_to_yaw'].items() if k!='delay_grid_rmse'}))

if __name__=='__main__':main()
