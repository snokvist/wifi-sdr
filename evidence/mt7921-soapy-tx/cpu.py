# receive only: CPU of each thread while a client reads at RATE; python3 cpu.py RATE CHANNELS
import sys,os,time,threading,numpy as np,SoapySDR; from SoapySDR import *
rate=float(sys.argv[1]); ch=[int(c) for c in sys.argv[2].split(',')]; SoapySDR.setLogLevel(SOAPY_SDR_WARNING)
d=SoapySDR.Device('driver=wsdr,pid=0x7961'); d.setSampleRate(SOAPY_SDR_RX,0,rate); d.setFrequency(SOAPY_SDR_RX,0,5200e6); d.setGain(SOAPY_SDR_RX,0,20)
st=d.setupStream(SOAPY_SDR_RX,SOAPY_SDR_CF32,ch); d.activateStream(st); b=[np.empty(65536,np.complex64) for _ in ch]
def cpu():
    o={}
    for t in os.listdir('/proc/self/task'):
        f=open(f'/proc/self/task/{t}/stat').read().rsplit(')',1)[1].split(); o[t]=(int(f[11]),int(f[12]))
    return o
def idle(): f=[int(x) for x in open('/proc/stat').readline().split()[1:]]; return sum(f[:8])-f[3]-f[4],sum(f[:8])
n=over=0; t0=time.time(); c0=None
while time.time()-t0<5:
    r=d.readStream(st,b,65536,timeoutUs=500000)
    if c0 is None and time.time()-t0>1: c0,i0,t1,n=cpu(),idle(),time.time(),0
    if r.ret>0: n+=r.ret
    elif r.ret==SOAPY_SDR_OVERFLOW: over+=1
dt=time.time()-t1; c1,i1=cpu(),idle(); d.deactivateStream(st); d.closeStream(st)
th=sorted(((c1[t][0]-c0.get(t,(0,0))[0])/dt,(c1[t][1]-c0.get(t,(0,0))[1])/dt) for t in c1)[::-1]
print(f'{rate/1e6:g} MS/s, channels {sys.argv[2]}: {n/dt/1e6:.2f} MS/s came, {over} overflows; threads (own code + kernel, % of a core):',', '.join(f'{u:.0f}+{s:.0f}' for u,s in th if u+s>1),f'; whole machine {4*100*(i1[0]-i0[0])/(i1[1]-i0[1]):.0f} % of 400')
