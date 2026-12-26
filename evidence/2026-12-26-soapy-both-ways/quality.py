# quality.py SIDE FILE OFFSET_MS: signal quality (dB, against what was sent) of every packet in a recording, with and without the leftover carrier; one packet each 10 ms from OFFSET
import sys,os,collections; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__))); sys.dont_write_bytecode=True; import numpy as np, soapy_air as S, wifi_np as W
side,f,off=sys.argv[1],sys.argv[2],float(sys.argv[3]); v=np.memmap(f,'<i2','r'); N=len(v)//2; P=W.frame(S.body(side,0),0,1)[:320]; car=np.r_[1:27,38:64]; c=np.where(car>32,car-64,car); FR=[W.frame(S.body(side,k),k,1+k%127,mcs=S.MODES[k%3]) for k in range(S.N)]
grid=lambda x,n: np.fft.fft(x[:n*80].reshape(-1,80)[:,12:76],axis=1)[:,car]
def one(y,fr,khz):
    n=np.arange(len(y)); y=y*np.exp(-2j*np.pi*khz*1e3/5e6*n)
    g=y*np.conj(fr); s=g[:len(g)//64*64].reshape(-1,64).sum(1); d=np.angle((s[1:]*np.conj(s[:-1])).sum())/64; y=y*np.exp(-1j*d*n); ns=(len(fr)-320)//80; F,Y=grid(fr[320:],ns),grid(y[320:],ns)
    for _ in range(3): H=(Y*np.conj(F)).sum(0)/(abs(F)**2).sum(0); R=Y*np.conj(F*H); a=np.angle(R.sum(1)); R=R*np.exp(-1j*a[:,None]); sl=(c*R.imag).sum(1)/(c**2*R.real).sum(1); Y=Y*np.exp(-1j*(a[:,None]+sl[:,None]*c))
    E=Y-F*H; return 10*np.log10((abs(F*H)**2).sum()/(abs(E)**2).sum()*(ns*52-52-ns)/(ns*52))
R=[]; k0=None; num=0
for i in range(int(off*5000),N-25000,50000):
    w=v[2*(i-3000):2*(i+22500)].astype(np.float32)/32768; z=w[::2]+1j*w[1::2]; pre=z[:2200]          # the pause before the packet: the carrier
    F=np.fft.fft(pre*np.hanning(2200),1<<16); q=int(np.argmax(abs(F))); q=q-65536 if q>32768 else q; khz=q*5e6/65536/1e3
    x=z*np.exp(-2j*np.pi*khz*1e3/5e6*np.arange(len(z))); C=np.fft.ifft(np.fft.fft(x)*np.conj(np.fft.fft(P,len(x)))); j=int(np.argmax(abs(C))); m=abs(C[j])/np.sqrt(np.sum(abs(P)**2)*np.sum(abs(x[j:j+320])**2)); num+=1
    if m<.6 or j+21000>len(x): continue
    if k0 is None:
        b=[abs(np.sum(x[j+480:j+880]*np.conj(f[480:880]))) for f in FR]; k0=int(np.argmax(b))-num
    fr=FR[(k0+num)%S.N]; tail=x[j+len(fr)+300:j+len(fr)+1500]; a,b=x[:2200].mean(),tail.mean() if len(tail)>500 else x[:2200].mean(); y=x[j:j+len(fr)]; lvl=10*np.log10(np.mean(abs(y)**2)); R.append((i/5e6,(k0+num)%3,one(y,fr,0.),one(y-(a+(b-a)*np.arange(len(y))/len(y)),fr,0.),lvl,lvl-20*np.log10(abs(a)),khz))
R=np.array(R); print(f'{side} heard: {len(R)} packets found, from {R[0,0]:.2f} to {R[-1,0]:.2f} s; carrier {np.median(R[:,5]):.1f} dB below the packets, {R[0,6]:.1f} to {R[-1,6]:.1f} kHz')
for a,b,g in ((0,6.9,20),(6.9,10.9,32),(10.9,99,44)):
    w=R[(R[:,0]>=a)&(R[:,0]<b)]; 
    if len(w): print(f'  receive gain about {g}: {len(w)} packets, level {np.median(w[:,4]):.1f} dBFS, quality median {np.median(w[:,2]):.1f} dB, worst 5 % {np.percentile(w[:,2],5):.1f}; without the carrier {np.median(w[:,3]):.1f}, {np.percentile(w[:,3],5):.1f}')
