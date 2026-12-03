# decimate a bistatic-tone recording to 1 kS/s around the tone: saves zA, zB, wall time per output sample
import sys; sys.path.insert(0, sys.argv[1])
import numpy as np
from wsdr_rec import Recording
r=Recording(sys.argv[2]); fs=r.fs; D=int(fs/1000); n=r.n//D*D
N=1<<16; f=np.fft.fftfreq(N,1/fs); tt=[]; ff=[]
for c in range(0,n-N,int(0.25*fs)):
    a,_=r.iq(c,N); S=np.abs(np.fft.fft(a.astype(np.complex128)*np.hanning(N)))
    S[np.abs(f)<5e3]=0; k=np.argmax(S)
    d=(np.log(S[k+1])-np.log(S[k-1]))/(2*(2*np.log(S[k])-np.log(S[k-1])-np.log(S[k+1])))
    tt.append((c+N/2)/fs); ff.append(f[k]+d*fs/N)
tt=np.array(tt); ff=np.array(ff)
pf=np.polyfit(tt,ff,4); print(f"tone {ff[0]/1e3:+.2f} -> {ff[-1]/1e3:+.2f} kHz, fit residual {np.std(ff-np.polyval(pf,tt)):.1f} Hz")
php=np.polyint(pf)*2*np.pi; zA=[]; zB=[]; CH=D*5000
for c in range(0,n,CH):
    a,b=r.iq(c,min(CH,n-c)); m=len(a)//D*D; t=(c+np.arange(m))/fs; lo=np.exp(-1j*np.polyval(php,t))
    zA.append((a[:m]*lo).reshape(-1,D).mean(1)); zB.append((b[:m]*lo).reshape(-1,D).mean(1))
zA=np.concatenate(zA); zB=np.concatenate(zB)
idx=np.arange(len(zA))*D+D//2; wall=r.wall_ns(idx)/1e9
np.savez(sys.argv[3], zA=zA, zB=zB, wall=wall, tone_t=tt, tone_f=ff)
print(len(zA), "samples at 1 kS/s; wall", wall[0], wall[-1])
