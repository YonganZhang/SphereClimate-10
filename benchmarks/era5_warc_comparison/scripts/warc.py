"""WAR-C with one grid cell per sample and a five-field midpoint readout."""
import sys,torch
from torch import nn
from torch.nn import functional as F
from check_data import gitroot
sys.path.insert(0,str(gitroot))
from models.convlstm import ConvLSTM
from config import MODEL_CONFIG

def build():
    config=dict(MODEL_CONFIG,input_dim=6,output_steps=7)
    model=ConvLSTM(**config)
    model.output_conv[-1]=nn.Conv3d(16,5,1)
    return model

def centered(x):
    valid=x[...,5:].bool()
    vals=x[...,:5]
    mu=torch.where(valid,vals,0.).sum(1,keepdim=True)/valid.sum(1,keepdim=True).clamp_min(1)
    return torch.cat((torch.where(valid,vals-mu,0.),valid.to(vals)),-1),mu[:,0]

def literal(model,x):
    z,mu=centered(x)
    return model(z[:,:,:,None,None])[:,0,:,0,0]+mu

def project(layer,x):
    return F.linear(x,layer.weight.flatten(1),layer.bias)

def fast(model,x):
    # Exact single-pixel specialization. PyTorch LSTM order i,f,g,o vs upstream i,f,o,g.
    z,mu=centered(x)
    z=z.transpose(0,1).contiguous()
    for k,cell in enumerate(model.cell_list):
        n=cell.hidden_dim
        def reorder(p):
            i,f,o,g=p.chunk(4,0)
            return torch.cat((i,f,g,o))
        w=reorder(cell.conv.weight[:,:,1,1])
        b=reorder(cell.conv.bias)
        state=z.new_zeros((1,z.shape[1],n))
        weights=[w[:,:-n].contiguous(),w[:,-n:].contiguous(),b,torch.zeros_like(b)]
        h=torch._VF.lstm(z,(state,state.clone()),weights,True,1,0.,model.training,False,False)[0]
        if k==2:h=h[7:8]
        out=h*project(model.attention_convs[k],h).sigmoid()
        if k:out=out+project(model.residual_convs[k-1],z.mean(0)).unsqueeze(0)
        z=out
    y=z[0]
    for mod in model.output_conv:
        y=project(mod,y) if isinstance(mod,nn.Conv3d) else mod(y)
    return y+mu

def validate(model,x):
    model.train()
    x=x[:16]
    a=literal(model,x)
    b=fast(model,x)
    torch.testing.assert_close(a,b,rtol=1e-5,atol=2e-6)
    ga=torch.autograd.grad(a.sum(),model.parameters())
    gb=torch.autograd.grad(b.sum(),model.parameters())
    for i,j in zip(ga,gb):torch.testing.assert_close(i,j,rtol=2e-4,atol=2e-5)
    return dict(output_max_abs=float((a-b).detach().abs().max()),gradient_max_abs=max(float((i-j).abs().max()) for i,j in zip(ga,gb)))
if __name__=='__main__':
    import time
    torch.set_num_threads(4)
    m=build()
    x=torch.randn(1024,14,6)
    x[...,5]=(x[...,5]>-1).float()
    print(validate(m,x),flush=True)
    for t in (4,7,2):
        torch.set_num_threads(t)
        for training in [True,False]:
            m.train(training)
            with torch.set_grad_enabled(training):
                for j in range(12):
                    if j==2:start=time.monotonic()
                    y=fast(m,x)
                    if training:y.mean().backward()
                print(t,training,(time.monotonic()-start)/10,flush=True)
