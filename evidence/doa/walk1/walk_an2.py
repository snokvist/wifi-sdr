import sys, datetime; import numpy as np
z=np.load(sys.argv[1]); zA,zB,wall=z['zA'],z['zB'],z['wall']; fs=1000.0
T0=datetime.datetime.strptime(sys.argv[2],"%Y-%m-%d %H:%M:%S").timestamp()
segs=[("before (desk)",-19,0),("sitting still",0,40),("walking",40,80),("out of room",80,120)]
lA=20*np.log10(np.abs(zA)); lB=20*np.log10(np.abs(zB)); ph=np.unwrap(np.angle(zA*np.conj(zB)))
def bandpow(x,lo,hi):  # rms of x within [lo,hi) Hz (x real, detrended)
    x=x-np.polyval(np.polyfit(np.arange(len(x)),x,1),np.arange(len(x))); w=np.hanning(len(x))
    X=np.fft.rfft(x*w)/np.sqrt((w**2).sum()); f=np.fft.rfftfreq(len(x),1/fs); m=(f>=lo)&(f<hi)
    return np.sqrt(2*(np.abs(X[m])**2).sum()/len(x)), f, np.abs(X)**2
print("segment          | swing (p95-p5): |A| dB, |B| dB, A/B phase deg | 5-50 Hz rms: |A| dB, |B| dB, phase deg | breathing band 0.15-0.6 Hz peak")
for lab,s,e in segs:
    m=(wall>=T0+s+1)&(wall<T0+e-1)
    sw=lambda x: np.percentile(x,95)-np.percentile(x,5)
    ra,_,_=bandpow(lA[m],5,50); rb,_,_=bandpow(lB[m],5,50); rp,_,_=bandpow(np.degrees(ph[m]),5,50)
    out=[]
    for nm,x in (("|B|",lB[m]),("phase",np.degrees(ph[m]))):
        _,f,P=bandpow(x,0,1); mb=(f>=0.15)&(f<0.6); k=np.flatnonzero(mb)[np.argmax(P[mb])]
        ref=np.median(P[(f>=0.05)&(f<1.5)]); out.append(f"{nm} {f[k]:.2f} Hz {10*np.log10(P[k]/ref):.0f} dB over median")
    print(f"{lab:15s} | {sw(lA[m]):5.1f} {sw(lB[m]):5.1f} {sw(np.degrees(ph[m])):6.1f} | {ra:.3f} {rb:.3f} {rp:.2f} | {'; '.join(out)}")
print("per 2 s from 10:52:00: 5-50 Hz rms of |B| (dB x1000) / phase (deg x100)")
row=[]
for s in np.arange(-18,120,2):
    m=(wall>=T0+s)&(wall<T0+s+2)
    if m.sum()<1500: continue
    rb,_,_=bandpow(lB[m],5,50); rp,_,_=bandpow(np.degrees(ph[m]),5,50); row.append(f"{s:+4.0f}:{1000*rb:4.0f}/{100*rp:4.0f}")
for i in range(0,len(row),7): print("  "+"  ".join(row[i:i+7]))
