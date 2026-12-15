"""Single model, fixed-budget, disjoint station-independent ERA5 benchmark."""
import os, time, json, fcntl
import numpy as np
import torch
from check_data import here, digest, save, ref, ref_file, train, test, cube, cache, gitroot, fair, sha
from warc import build,fast,validate,literal
from spheremet10.runs_era5_2020_9models_fair.experiment import Batches

class Partition:
    batch=Batches.batch
    def __init__(self,indices):
        self.offsets=torch.arange(-6,8)
        self.known=torch.from_numpy(np.ascontiguousarray(cube[indices,:,1::2]))
        self.targets=torch.from_numpy(np.ascontiguousarray(cube[indices,:,2:71:2]))
        assert self.known.shape==(len(indices),12,36,5)
        assert self.targets.shape==(len(indices),12,35,5)

def main():
    start=time.monotonic()
    torch.set_num_threads(int(os.getenv('WARC_THREADS','7')))
    torch.set_float32_matmul_precision('highest')
    torch.manual_seed(42)
    audit=json.loads((here/'audit.json').read_text())
    assert digest(ref_file)==audit['reference_sha256']
    assert digest(cache/'cube.npy')==audit['cube_sha256']
    assert digest(gitroot/'models/convlstm.py')==audit['model_file_sha256']
    assert digest(fair/'experiment.py')==audit['benchmark_code_sha256']['experiment.py']
    code={p:digest(here/p) for p in ('check_data.py','warc.py','run.py')}
    mu,sd=(torch.tensor(ref[k],dtype=torch.float32) for k in ('train_mean','train_std'))
    ck=here/'warc_frozen.pt'
    receipt=here/'fit.json'
    model=build()
    epochs=ref['fit']['epochs']
    windows=ref['fit']['standard_fit']['train_windows_per_epoch']
    assert epochs==8 and windows==524288 and len(train)==6480 and len(test)==58320
    if not receipt.exists():
        data=Partition(train)
        opt=torch.optim.AdamW([{'params':[p for p in model.parameters() if p.ndim>1],'weight_decay':.01},
                               {'params':[p for p in model.parameters() if p.ndim<=1],'weight_decay':0.}],lr=.001)
        scheduler=torch.optim.lr_scheduler.CosineAnnealingLR(opt,T_max=epochs,eta_min=1e-5)
        gen=torch.Generator().manual_seed(42)
        curve=[]
        progress=here/'progress.pt'
        if progress.exists():
            state=torch.load(progress,weights_only=True)
            assert state['code']==code
            model.load_state_dict(state['model'])
            opt.load_state_dict(state['optim'])
            scheduler.load_state_dict(state['scheduler'])
            gen.set_state(state['gen'])
            curve=state['curve']
        ids=torch.arange(35)
        x,_,v,y=data.batch(ids,ids%12,ids,mu,sd)
        assert v[:,6:8].all()
        assert torch.equal(y,torch.tensor(cube[train[:35],np.arange(35)%12,np.arange(35)*2+2]))
        assert torch.equal(x[:,6,:5],(torch.tensor(cube[train[:35],np.arange(35)%12,np.arange(35)*2+1])-mu)/sd)
        assert torch.equal(x[:,7,:5],(torch.tensor(cube[train[:35],np.arange(35)%12,np.arange(35)*2+3])-mu)/sd)
        validation=validate(model,x)
        print('preflight',validation,'threads',torch.get_num_threads(),flush=True)
        for e in range(len(curve),epochs):
            begin=time.monotonic()
            order=torch.randperm(len(train)*420,generator=gen)[:windows]
            losses=[]
            for i,b in enumerate(order.split(1024)):
                # The original four DDP ranks receive b[rank::4], 256 examples each.
                xx,_,_,yy=data.batch(b//420,b//35%12,b%35,mu,sd)
                pred=fast(model,xx)
                loss=(pred-(yy-mu)/sd).abs().mean()
                opt.zero_grad(set_to_none=True)
                loss.backward()
                opt.step()
                losses.append(loss.detach())
                if i==31 and e==0:print('32 steps',time.monotonic()-begin,flush=True)
            avg=torch.stack(losses).mean().item()
            assert np.isfinite(avg)
            curve.append(dict(epoch=e+1,mean_l1=avg,lr=scheduler.get_last_lr()[0],window_sha256=sha(order.numpy().tobytes()),seconds=time.monotonic()-begin))
            print(curve[-1],flush=True)
            scheduler.step()
            torch.save(dict(code=code,model=model.state_dict(),optim=opt.state_dict(),scheduler=scheduler.state_dict(),gen=gen.get_state(),curve=curve),here/'progress.tmp')
            (here/'progress.tmp').replace(progress)
        model.eval()
        with torch.inference_mode():
            a=literal(model,x)
            b=fast(model,x)
            torch.testing.assert_close(a,b,atol=3e-6,rtol=2e-5)
            validation['frozen_max_abs']=float((a-b).abs().max())
        torch.save(model.state_dict(),here/'warc.tmp')
        (here/'warc.tmp').replace(ck)
        n=sum(p.numel() for p in model.parameters())
        save(receipt,dict(code=code,checkpoint_sha256=digest(ck),parameters=n,active_parameters=n-sum(c.conv.weight.numel()*8//9 for c in model.cell_list),curve=curve,parity_check=validation,torch=torch.__version__,numpy=np.__version__,threads=torch.get_num_threads()))
        del data
    fit=json.loads(receipt.read_text())
    assert code==fit['code'] and digest(ck)==fit['checkpoint_sha256'] and len(fit['curve'])==8
    model.load_state_dict(torch.load(ck,weights_only=True))
    model.eval()
    model.requires_grad_(False)
    print('FROZEN',fit['checkpoint_sha256'],flush=True)
    with torch.inference_mode():
        data=Partition(test)
        for m in range(12):
            path=here/f'month_{m+1:02d}.npz'
            if path.exists():
                with np.load(path) as z: assert str(z['checkpoint'])==fit['checkpoint_sha256']
                continue
            t0=time.monotonic()
            result=[]
            for group in torch.arange(len(test)).split(32):
                cell=group.repeat_interleave(35)
                t=torch.arange(35).repeat(len(group))
                xx,_,_,yy=data.batch(cell,torch.full_like(t,m),t,mu,sd)
                err=(fast(model,xx)*sd+mu-yy).abs()
                assert err.dtype==torch.float32
                result.append(err.reshape(len(group),35,5).mean(1))
            mae=torch.cat(result).numpy()
            assert mae.shape==(58320,5) and np.isfinite(mae).all()
            tmp=path.with_suffix('.tmp')
            with tmp.open('wb') as out:
                np.savez(out,mae=mae,cells=test,checkpoint=fit['checkpoint_sha256'],seconds=time.monotonic()-t0,month=m+1)
            tmp.replace(path)
            print('scored',m+1,time.monotonic()-t0,flush=True)
    print('finished_seconds',time.monotonic()-start,flush=True)

if __name__=='__main__':
    lock=(here/'run.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
    main()
