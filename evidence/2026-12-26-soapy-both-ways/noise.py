# noise.py FILE OFFSET_MS: what limits the packets' quality: noise in the pauses with the leftover carrier taken away, before and while the others send, by receive gain; and the error of a packet over its carriers is in quality.py
import sys,numpy as np
v=np.memmap(sys.argv[1],'<i2','r'); off=float(sys.argv[2]); N=len(v)//2; g=lambda a,n:(lambda w:w[::2]+1j*w[1::2])(v[2*a:2*(a+n)].astype(np.float32)/32768); db=lambda p:10*np.log10(p)
def noise(z):
    n=len(z); F=abs(np.fft.fft(z*np.hanning(n)))**2; f=np.fft.fftfreq(n,1/5e6); k=int(np.argmax(np.where(abs(f)<150e3,F,0))); inb=(abs(f)<2.05e6)&(abs(f-f[k])>12e3); return db(np.sum(F[inb])/n/np.sum(np.hanning(n)**2)*np.sum(abs(f)<2.05e6)/np.sum(inb)), db(np.sum(F[abs(f-f[k])<1e3])/n/np.sum(np.hanning(n)**2))
print('before anybody sends: %.1f dBFS in 4.1 MHz'%noise(g(int(.4*5e6),16384))[0])
R=[]
for i in range(int(off*5000),N-50000,50000):
    p=g(i+50,6000); q=g(i-6000-200,6000); a,b=noise(q); R.append((i/5e6,db(np.mean(abs(p)**2)),a,b))
R=np.array(R)
for a,b,n in ((2.6,6.4,20),(7.4,10.3,32),(11.6,13.6,44)): w=R[(R[:,0]>a)&(R[:,0]<b)]; m=np.median(w,0); print(f'gain {n}: packets {m[1]:.1f}, carrier in the pauses {m[3]:.1f}, everything else in the pauses {m[2]:.1f} dBFS: packets are {m[1]-m[2]:.1f} dB above it')
