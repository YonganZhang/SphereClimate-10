"""Independent checks of input parity, seeded training, and exported numbers."""
import csv,json
import numpy as np
import torch
from check_data import (here,dest,train,test,mask,ref,cube,regions,sha,digest,CENTERS)
from run import Partition
from spheremet10.runs_era5_2020.experiment import Features

def parity():
    # All 420 windows per selected training cell, including both segment boundaries.
    ix=train[[0,115,3256,6479]]
    block=cube[ix].copy()
    d=Partition(ix)
    mu,sd=(torch.tensor(ref[k],dtype=torch.float32) for k in ('train_mean','train_std'))
    idx=torch.arange(420*len(ix))
    c,m,t=idx//420,idx//35%12,idx%35
    x,_,ok,y=d.batch(c,m,t,mu,sd)
    assert ok[:,6:8].all()
    expected=np.arange(-6,8)*2+np.array(CENTERS)[:,None]-1
    assert np.all(expected%2==1)
    np.testing.assert_array_equal(ok,np.tile((expected>=0)&(expected<72),(12*len(ix),1)))
    base=Features(block,np.zeros(len(ix),dtype='f'),np.array([0],dtype='f'),np.zeros(len(ix),dtype='f'),'cpu')
    _,obs,valid,target=base.batch(c,m,t*2+2,0)
    assert torch.equal(ok,valid) and torch.equal(y,target)
    assert torch.equal(torch.where(ok[...,None],(obs-mu)/sd,0.),x[...,:5])
    assert torch.equal(x[...,5],ok.float())
    d.targets.fill_(float('nan'))
    xx,_,_,yy=d.batch(c,m,t,mu,sd)
    assert torch.equal(xx,x) and torch.isnan(yy).all()
    print('PASS: all target-hour windows, masks, original observation channels and NaN target isolation',flush=True)
def verify():
    obj=json.loads((dest/'summary.json').read_text())
    assert digest(dest/'warc_grid.npz')==obj['grid_sha256']
    gen=torch.Generator().manual_seed(42)
    for e in obj['fit']['curve']:
        order=torch.randperm(len(train)*420,generator=gen)[:524288]
        assert sha(order.numpy().tobytes())==e['window_sha256']
        assert np.unique(order.numpy()).size==524288
        assert mask.ravel()[train[order.numpy()//420]].all()
    with np.load(dest/'warc_grid.npz') as z:
        np.testing.assert_array_equal(z['blind_indices'],test)
        np.testing.assert_array_equal(z['train_mask'],mask)
        a=z['mae_month_cell_variable'].astype('f8')
        assert a.shape==(12,58320,5) and np.isfinite(a).all() and (a>=0).all()
        norm=a/np.array(ref['train_std'])
        grid=norm.mean((0,2))
        np.testing.assert_allclose(grid,z['nmae'][~mask],rtol=1e-6)
        assert np.isnan(z['nmae'][mask]).all()
    with (dest/'summary.csv').open() as f: rows=list(csv.DictReader(f))
    assert len(rows)==22
    expected=[norm.mean(),*norm.mean((0,1)),*norm.mean((1,2)),*[grid[r[~mask]].mean() for r in regions.values()]]
    differences=[]
    for row,other,v in zip(rows,obj['comparison'],expected):
        assert row['key']==other['key']
        w=float(row['warc_nmae'])
        assert w==other['warc_nmae']
        s=float(row['sphereclimate10_nmae'])
        assert s==other['sphereclimate10_nmae']
        np.testing.assert_allclose(float(row['relative_reduction_pct']),100*(w-s)/w,atol=1e-10)
        differences.append(abs(w/v-1))
    np.testing.assert_allclose([float(r['warc_mae']) for r in rows[1:6]],a.mean((0,1)),rtol=2e-5)
    assert max(differences)<2e-5
    print('PASS: eight seeded permutations, 22 metrics, independent FP64 maximum relative discrepancy',max(differences),flush=True)
if __name__=='__main__':
    import sys
    parity()
    if '--inputs-only' not in sys.argv:verify()
