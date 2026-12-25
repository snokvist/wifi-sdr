# wifi-sdr evidence: sending with the MT7922 and receiving with RTL8812BUs at the same time, in one program through SoapySDR. Nothing on air (as dry.py).
#   sudo SOAPY_SDR_PLUGIN_PATH=build-soapy python3 duplex.py SECONDS BUS...
import sys, threading, time
import numpy as np, SoapySDR
from SoapySDR import SOAPY_SDR_CF32, SOAPY_SDR_CS16, SOAPY_SDR_RX as RX, SOAPY_SDR_TX as TX
SECS = float(sys.argv[1]); BUSES = sys.argv[2:]; stop = False; res = {}
if open('/sys/module/mt7921e/parameters/sdr_tx').read().strip() != 'N': sys.exit('would transmit')
open('/sys/kernel/debug/mt7921_sdr/tx_dry', 'w').write('Y')
def rx(bus):
    d = SoapySDR.Device(f'driver=wsdr,pid=0xb812,bus={bus},port=1'); d.setSampleRate(RX, 0, 20e6); d.setFrequency(RX, 0, 2437e6); d.setGain(RX, 0, 20.); s = d.setupStream(RX, SOAPY_SDR_CS16, [0]); d.activateStream(s); b = np.empty((65536, 2), np.int16); n = bad = 0; t0 = None; e = 0.
    while not stop:
        r = d.readStream(s, [b], 65536, timeoutUs=500000)
        if r.ret > 0:
            if t0 is None: t0 = time.time()
            elif time.time() > t0 + 1: n += r.ret; t1 = time.time(); e = max(e, float(np.abs(b[:r.ret:64]).max()))
        elif t0 and time.time() > t0 + 1: bad += 1
    res[bus] = n / (t1 - t0 - 1) / 1e6, bad, e; d.deactivateStream(s); d.closeStream(s)
T = [threading.Thread(target=rx, args=(b,)) for b in BUSES]; [t.start() for t in T]; time.sleep(6)
d = SoapySDR.Device('driver=wsdr,pid=0x0616'); d.setSampleRate(TX, 0, 2.5e6); d.setFrequency(TX, 0, 5805e6); s = d.setupStream(TX, SOAPY_SDR_CF32, [0], {'tx_convert': '1'}); d.activateStream(s)
x = (np.random.default_rng(1).normal(size=(1 << 15, 2)) * .15).astype(np.float32); n = 0; err = []
while n < SECS * 2.5e6:
    r = d.writeStream(s, [x], len(x), 0, timeoutUs=1000000)
    if r.ret > 0: n += r.ret
    else: err.append(r.ret)
q = d.deactivateStream(s); d.closeStream(s); stop = True; [t.join() for t in T]; open('/sys/kernel/debug/mt7921_sdr/tx_dry', 'w').write('N')
print(f'sent (dry) {n / 2.5e6:.1f} s, errors {err}, end {q}')
for b, (m, bad, e) in res.items(): print(f'receiver on bus {b}: {m:.2f} MS/s, {bad} overflows or errors, highest sample {e:.0f}')
ok = not err and q == 0 and len(res) == len(BUSES) and all(abs(m - 20) < .2 and not bad for m, bad, _ in res.values()); print('all pass' if ok else 'FAIL'); sys.exit(not ok)
