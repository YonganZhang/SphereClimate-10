"""Aggregate the 12 saved WAR-C shards using the frozen nine-model equations."""
import csv
import json
import numpy as np
from check_data import here,dest,ref,ref_file,mask,train,test,regions,BOXES,lat,lon,export,std_dir,digest,save

def gain(w,s):
    return float(100*(1-float(s)/float(w)))

def aggregate(months,sd):
    mae=months.mean(0)
    feat=mae/sd
    score=feat.mean(-1)
    return dict(global_nmae=float(score.mean()),global_mae=dict(zip(ref['variables'],map(float,mae.mean(0)))),
                feature_nmae=dict(zip(ref['variables'],map(float,feat.mean(0)))),
                monthly_nmae=(months/sd).mean((1,2)).tolist(),
                extreme_regions={k:float(score[sel.ravel()[test]].mean()) for k,sel in regions.items()}),mae,score

def reference_check(sd):
    # Read existing error shards only. No model inference.
    key='SphereClimate-10'
    months=np.empty((12,len(test),5),dtype='f')
    for m in range(12):
        for r in range(4):
            with np.load(std_dir/f'score_{m+1:02d}_{r}.npz',allow_pickle=False) as a:
                np.testing.assert_array_equal(a['cells'],test[r::4])
                months[m,r::4]=a['mae'].reshape(-1,3,5)[:,0]
    calc,mae,score=aggregate(months,sd)
    with np.load(export/'global_2020_9models_nmae_fp32.npz') as a:
        np.testing.assert_array_equal(a['mae_all'][-1][:,~mask].T,mae)
        np.testing.assert_allclose(a['nmae_all'][-1][~mask],score,atol=2e-7,rtol=2e-6)
    saved={k:ref[k][key] for k in ['global_nmae','global_mae','monthly_nmae']}
    saved['extreme_regions']={k:v[key] for k,v in ref['extreme_regions'].items()}
    saved['feature_nmae']=calc['feature_nmae']
    for k,v in saved.items():
        a=calc[k]
        if isinstance(v,dict):a,v=[a[q] for q in v],list(v.values())
        np.testing.assert_allclose(a,v,atol=2e-7,rtol=2e-6)
    return saved

def main():
    fit=json.loads((here/'fit.json').read_text())
    audit=json.loads((here/'audit.json').read_text())
    assert digest(ref_file)==audit['reference_sha256']
    assert digest(here/'warc_frozen.pt')==fit['checkpoint_sha256']
    for p,h in fit['code'].items():assert digest(here/p)==h
    sd=np.array(ref['train_std'],dtype='f')
    sphere=reference_check(sd)
    print('SphereClimate-10 reference checked against 48 stored shards',flush=True)
    months=np.empty((12,len(test),5),dtype='f')
    elapsed=[]
    for m in range(12):
        with np.load(here/f'month_{m+1:02d}.npz',allow_pickle=False) as a:
            assert int(a['month'])==m+1 and str(a['checkpoint'])==fit['checkpoint_sha256']
            np.testing.assert_array_equal(a['cells'],test)
            data=a['mae']
            assert data.shape==(58320,5) and data.dtype==np.float32 and np.isfinite(data).all() and (data>=0).all()
            months[m]=data
            elapsed.append(float(a['seconds']))
    warc,mae,score=aggregate(months,sd)
    np.testing.assert_allclose(warc['global_nmae'],(months.astype('f8')/sd).mean(),rtol=2e-6)
    dest.mkdir(parents=True,exist_ok=True)
    grid=np.full((180,360),np.nan,dtype='f')
    grid[~mask]=score
    path=dest/'warc_grid.npz'
    np.savez_compressed(path,lat=lat,lon=lon,train_mask=mask,blind_indices=test,train_std=sd,variables=ref['variables'],mae_month_cell_variable=months,nmae=grid)
    rows=[]
    def row(category,name,n,h,w,s,wm=None,sm=None):
        rows.append(dict(scope=category,key=name,blind_cells=n,target_hours_per_cell=h,unit=ref['units'].get(name,''),warc_mae=wm,sphereclimate10_mae=sm,warc_nmae=w,sphereclimate10_nmae=s,relative_reduction_pct=gain(w,s)))
    row('global','macro',len(test),420,warc['global_nmae'],sphere['global_nmae'])
    for v in ref['variables']:
        row('variable',v,len(test),420,warc['feature_nmae'][v],sphere['feature_nmae'][v],warc['global_mae'][v],sphere['global_mae'][v])
    for m in range(12):
        row('month',f'2020-{m+1:02}',len(test),35,warc['monthly_nmae'][m],sphere['monthly_nmae'][m])
    for k in BOXES:
        row('region',k,audit['regions_n'][k],420,warc['extreme_regions'][k],sphere['extreme_regions'][k])
    assert len(rows)==22
    out=dict(model='WAR-C (single-cell adaptation)',upstream='https://github.com/CHE-L-V/WeatherAttRes-ConvLSTM',doi='10.1038/s41597-026-08745-4',
             scope='Frozen 2020 ARCO-ERA5 odd-hour to even-hour reconstruction. No FuXi input or upstream pretrained weights. One cell per example, so no spatial neighbor information. Not a reproduction of the 6-hour forecasting task.',
             architecture='Official 3-layer ConvLSTM with 32/64/64 channels, attention, residuals and 3D readout. On a 1 x 1 field only the center of each 3 x 3 kernel is active. Input: 5 channels plus validity at 14 chronological anchors. Five-channel output at index 7 (right bracketing anchor), residuals include full-window means. FP32 fused CPU implementation checked against literal forward and gradients.',
             training='Same seeded windows and optimizer as the 5 added neural comparators. Seed 42, 8 epochs x 524288 windows, batch 1024, AdamW cosine 0.001 to 0.00001. Train-only scaling. Frozen before blind scoring. No parameter-count matching.',
             protocol={k:ref[k] for k in ['training_cells','blind_cells','target_hours_per_cell','target_parity','dates','source_hours','variables','units','train_mean','train_std','standard_source_url','window_normalization','nmae_definition']},
             boxes_west_east_south_north=BOXES,blind_cell_hours=len(test)*420,**warc,sphereclimate10=sphere,
             sphereclimate10_reduction_pct=rows[0]['relative_reduction_pct'],gain_definition='100 * (1 - SphereClimate-10 NMAE / WAR-C NMAE)',comparison=rows,
             audit=audit,fit=fit,training_seconds=sum(q['seconds'] for q in fit['curve']),scoring_seconds=sum(elapsed),grid_sha256=digest(path),aggregation_sha256=digest(here/'publish.py'))
    with (dest/'summary.tmp.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    (dest/'summary.tmp.csv').replace(dest/'summary.csv')
    save(dest/'summary.json',out)
    for item in rows:print(item['key'],item['warc_nmae'],item['sphereclimate10_nmae'],item['relative_reduction_pct'])
if __name__=='__main__':main()
