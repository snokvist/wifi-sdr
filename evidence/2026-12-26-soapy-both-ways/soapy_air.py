# soapy_air.py dry|air SIDE OUT: SoapySDR alone, one program: the card sends numbered packets for 12 s while an RTL8812BU records 17 s of the other end. "air" TRANSMITS (owner's OK each time): a = MT7922 at 5825 MHz, gain 0 (lowest); b = MT7921 at 5745 MHz, strength 80
import json, os, random, signal, struct, sys, threading, time; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.dont_write_bytecode = True
import numpy as np, wifi_np as W
MODES = ('qpsk12', 'qam12', 'qam34'); N, SPACE, FS = 200, 50000, 5e6          # 200 packets of 1500 bytes, one each 10 ms, then again
def body(side, k): return struct.pack('<I', k) + random.Random(f'{side}{k}').randbytes(1496)
def block(side):
    x = np.zeros(N * SPACE, np.complex64)
    for k in range(N): f = W.frame(body(side, k), k, 1 + k % 127, mcs=MODES[k % 3]); x[k * SPACE + 1000:][:len(f)] = f
    return x
if __name__ == '__main__':
    import SoapySDR; from SoapySDR import *
    mode, side, out = sys.argv[1:]; air = mode == 'air'; signal.signal(signal.SIGALRM, signal.SIG_DFL); P = '/sys/module/mt7921e/parameters/'
    if (open(P + 'sdr_tx').read().strip() == 'Y') != air: sys.exit('the driver does not fit ' + mode)
    open('/sys/kernel/debug/mt7921_sdr/tx_dry', 'w').write('N' if air else 'Y'); pid, tmhz, rmhz, gain = dict(a=('0x0616', 5825, 5745, 0), b=('0x7961', 5745, 5825, 9.5))[side]
    X = block(side); print(side, 'peak', round(float(np.abs(X).max()), 3), flush=True); tx = SoapySDR.Device('driver=wsdr,pid=' + pid); rx = SoapySDR.Device('driver=wsdr,pid=0xb812'); print('sends:', tx.getHardwareKey(), ' receives:', rx.getHardwareKey(), rx.getGainRange(SOAPY_SDR_RX, 0), flush=True)
    rec = np.zeros(2 * int(17.5 * FS), np.int16); marks = []; got = dict(n=0, over=0, other=0, jump_us=0.); go = threading.Event(); stop = threading.Event()
    def hear():
        rx.setSampleRate(SOAPY_SDR_RX, 0, FS); rx.setFrequency(SOAPY_SDR_RX, 0, rmhz * 1e6); rx.setGain(SOAPY_SDR_RX, 0, 20); s = rx.setupStream(SOAPY_SDR_RX, SOAPY_SDR_CS16, [0]); rx.activateStream(s); b = np.empty(65536, np.int16); n = 0; last = None; G = [20, 32, 44]; g = 0; marks.append((0, 20))
        while not stop.is_set() and n + 32768 < len(rec) // 2:
            r = rx.readStream(s, [b], 32768, timeoutUs=500000)
            if r.ret > 0:
                rec[2 * n:2 * (n + r.ret)] = b[:2 * r.ret]; e = r.timeNs / 1e9; got['jump_us'] = max(got['jump_us'], abs(e - last) * 1e6) if last else 0.; last = e + r.ret / FS; n += r.ret; go.set()
                if g < 2 and n > (6.5, 10.5)[g] * FS: g += 1; rx.setGain(SOAPY_SDR_RX, 0, G[g]); marks.append((n, G[g]))
            elif r.ret == SOAPY_SDR_OVERFLOW: got['over'] += 1
            else: got['other'] += 1
        got['n'] = n; rx.deactivateStream(s); rx.closeStream(s)
    print('READY', flush=True); t0 = time.monotonic()
    while not os.path.exists(out + '.go'):
        if time.monotonic() - t0 > 60: sys.exit('nobody said go')
        time.sleep(.02)
    signal.setitimer(signal.ITIMER_REAL, 40); th = threading.Thread(target=hear, daemon=True); th.start()
    if not go.wait(8): sys.exit('no samples')
    time.sleep(2); tx.setSampleRate(SOAPY_SDR_TX, 0, FS); tx.setFrequency(SOAPY_SDR_TX, 0, tmhz * 1e6); tx.setGain(SOAPY_SDR_TX, 0, gain); s = tx.setupStream(SOAPY_SDR_TX, SOAPY_SDR_CF32, [0], {'tx_convert': '1'}); tx.activateStream(s); k = under = err = 0; total = 6 * len(X); t1 = time.monotonic()
    while k < total and not err:
        i = k % len(X); r = tx.writeStream(s, [X[i:i + 65536]], min(65536, len(X) - i), 0, timeoutUs=2000000)
        if r.ret > 0: k += r.ret
        elif r.ret == SOAPY_SDR_UNDERFLOW: under += 1
        else: err = r.ret
    end = tx.deactivateStream(s); el = time.monotonic() - t1; tx.closeStream(s); time.sleep(1.5); stop.set(); th.join(5); rec[:2 * got['n']].tofile(out + '.cs16'); os.chmod(out + '.cs16', 0o644)
    print('RESULT', json.dumps(dict(side=side, sent=k, of=total, secs=round(el, 2), underflows=under, error=err, end=end, received=got, gains=marks)), flush=True); os._exit(0 if k == total and not (under or err or end or got['over'] or got['other']) else 1)
