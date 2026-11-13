import numpy as np
from scipy import integrate, stats
sig = lambda x: 1/(1+np.exp(-x))
logit = lambda p: np.log(p/(1-p))

def L0_closed(k,p0):
    if p0<=k: return p0/(1-p0)*(1-k)**2
    return k*(1-k) - k*k*np.log(p0/k) + (1-k*k)*np.log((1-k)/(1-p0))
def C1_closed(k,p0):
    if p0<=k: return (1-k)**2*(1+logit(k)-logit(p0)) + np.log(1/k) - (1-k)
    return np.log(1/p0) - k*k*(1-p0)/p0
def L0_num(k,p0):
    x0=logit(p0); xs=logit(k)
    f=lambda x: max(sig(x)-k,0)*(sig(x)+k)*min(1,np.exp(-(x-x0)))
    pts=sorted([x0,xs])
    return integrate.quad(f,xs,60,points=[p for p in pts if p>xs],limit=400)[0]
def C1_num(k,p0):
    x0=logit(p0); xs=logit(k)
    f=lambda x: ((1-k)**2 - max(sig(x)-k,0)*(2-k-sig(x)))*min(1,np.exp(x-x0))
    return integrate.quad(f,-80,80,points=sorted([x0,xs]),limit=800)[0]
for k in [0.05,0.2,0.5,0.8,0.95]:
    for p0 in [0.001,0.01,0.1,0.3,0.5,0.9]:
        a,b=L0_closed(k,p0),L0_num(k,p0); c,d=C1_closed(k,p0),C1_num(k,p0)
        print(f"k={k:4} p0={p0:5}  L0 {a:.6f} {b:.6f}  C1 {c:.6f} {d:.6f}  err {abs(a-b):.1e} {abs(c-d):.1e}")
# sign model
def C_sign(k):
    return (1-k)**2*(0.25*np.log((1+k)/(1-k)) + k/(2*(1+k))) + np.log(2/(1+k)) - k*(1-k)/(1+k)
def C_sign_num(k):
    h=lambda x: (1-k)**2 - max(abs(np.tanh(x/2))-k,0)**2
    g=lambda x: 0.25*min(1,np.exp(x))
    xs=np.log((1+k)/(1-k))
    return integrate.quad(lambda x:h(x)*g(x),-80,80,points=[-xs,0,xs],limit=800)[0]
for k in [0,0.1,0.5,0.9,0.99]:
    print("sign",k,C_sign(k),C_sign_num(k), "Tlost", C_sign(k)/(1-k)**2 if k<1 else None)
