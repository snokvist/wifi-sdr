# as root on the Radxa: 3 x 80 known packets through SoapySDR, 5745.05 MHz, strength 80. TRANSMITS 3 s; owner's OK (2026-12-26: MT7921 sending in SoapySDR)
cd ~/mt7921-tx; [ -e /dev/mt7921_sdr ] && exit 1; trap 'cd ~/mt7921-tx; timeout 60 bash air/tools/sdr-down.sh | tail -1' EXIT
export LD_LIBRARY_PATH=$PWD/soapy2 SOAPY_SDR_PLUGIN_PATH=$PWD/soapy2 PYTHONPATH=$PWD/soapy2:~/mt7921-sdr/py:$PWD
python3 -c "
import mix7,numpy as np
o=[]
for s in range(3):
    b=np.zeros(4100000//10*10//10*1,np.complex64)[:410000]
    for k in range(80): x=mix7.make(0,k,0.); b[k*50000//10*1:][:len(x)] if 0 else None
    t=np.zeros(2500000,np.complex64)
    for k in range(40): x=mix7.make(0,k,0.); t[k*50000:k*50000+len(x)]=x
    o.append(t)
np.concatenate(o).view(np.float32).tofile('/dev/shm/p.cf32')
a=np.abs(np.concatenate(o)); print('peak',a.max(),'rms in packets',np.sqrt((a[a>0]**2).mean()))"
SDR_TX=1 SDR_TX_MT7921=1 SDR_TX_MT7921_POWER=80 bash air/tools/sdr-up.sh || exit 1
cat > /dev/shm/s.py <<'P'
import sys,time,json,numpy as np,SoapySDR; from SoapySDR import *
x=np.fromfile('/dev/shm/p.cf32',np.complex64); d=SoapySDR.Device('driver=wsdr,pid=0x7961'); d.setSampleRate(SOAPY_SDR_TX,0,2.5e6); d.setFrequency(SOAPY_SDR_TX,0,5745.05e6); d.setGain(SOAPY_SDR_TX,0,9.5); st=d.setupStream(SOAPY_SDR_TX,SOAPY_SDR_CF32,[0],{'tx_convert':'1'}); d.activateStream(st); t0=time.time(); k=0; bad=0
while k<len(x):
    r=d.writeStream(st,[x[k:k+65536]],min(65536,len(x)-k),timeoutUs=2000000)
    if r.ret<=0: bad=r.ret; break
    k+=r.ret
r=d.deactivateStream(st); d.closeStream(st); print('written',k,'of',len(x),'bad',bad,'end',r); json.dump([dict(div=2,t0=t0+i,t1=t0+i+.85) for i in range(3)],open('~/mt7921-tx/soapy2/many.json','w'))
P
timeout 30 python3 /dev/shm/s.py 2>&1 | cut -c1-200; rm -f /dev/shm/s.py /dev/shm/p.cf32; dmesg | grep 'sdr: tx stream' | tail -2 | cut -c1-170; chown USER: soapy2/many.json
