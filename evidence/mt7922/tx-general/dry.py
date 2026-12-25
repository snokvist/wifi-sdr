# wifi-sdr evidence: the TX channel's rates, level, carrier correction and conversion, with nothing on air. SDR mode up WITHOUT SDR_TX, debugfs tx_dry=Y.
# tap.c (LD_PRELOAD) copies what is written to the card. The expected samples come from txshape_test.
#   sudo TAP=DIR/tap LD_PRELOAD=tap.so SOAPY_SDR_PLUGIN_PATH=build-soapy python3 dry.py BUILD fast|normal
import os, subprocess, sys, time
import numpy as np, SoapySDR
from SoapySDR import SOAPY_SDR_CF32, SOAPY_SDR_CS16, SOAPY_SDR_END_BURST, SOAPY_SDR_TX as TX
B, MODE = sys.argv[1:3]; TOP = 7.53e6 if MODE == 'fast' else 5.5e6; TAP = os.environ['TAP']; bad = 0
if open('/sys/module/mt7921e/parameters/sdr_tx').read().strip() != 'N': sys.exit('would transmit')
open('/sys/kernel/debug/mt7921_sdr/tx_dry', 'w').write('Y')
def check(ok, what): global bad; bad += not ok; print('ok  ' if ok else 'FAIL', what, flush=True)
def tap():
    d = np.fromfile(TAP + '.iq', '<i2') if os.path.exists(TAP + '.iq') else np.zeros(0, '<i2'); l = open(TAP + '.log').read().split('\n')[:-1] if os.path.exists(TAP + '.log') else []
    for e in ('.iq', '.log'): open(TAP + e, 'w').close()
    return d, l
def shape(x, rate, level): p = subprocess.run([B + '/txshape_test', repr(rate), repr(TOP), repr(level)], input=x.astype('<f4').tobytes(), capture_output=True, env={}); return np.frombuffer(p.stdout, '<i2'), float(p.stderr)
rng = np.random.default_rng(5)
def noise(n): return np.clip(rng.normal(size=(int(n), 2)) * .2, -1, 1).astype(np.float32)
dev = SoapySDR.Device('driver=wsdr,pid=0x0616'); tap()
def send(x, rate, gain=0, fmt=SOAPY_SDR_CF32, args={}, packets=None, pause=0.):
    dev.setSampleRate(TX, 0, rate); dev.setGain(TX, 0, gain); st = dev.setupStream(TX, fmt, [0], args); dev.activateStream(st); mtu = dev.getStreamMTU(st); k = 0; r0 = []
    for m in packets or [len(x)]:
        end = k + m
        while k < end:
            n = min(mtu, end - k); r = dev.writeStream(st, [x[k:k + n].copy()], n, SOAPY_SDR_END_BURST if k + n == end and packets else 0, timeoutUs=2000000)
            if r.ret <= 0: r0.append(r.ret); break
            k += r.ret
        if pause: time.sleep(pause)
    d = dev.deactivateStream(st); dev.closeStream(st); got, log = tap(); return got, log, r0, d
def judge(name, res, want, rate, gaps=0):
    got, log, r0, d = res; stop = [l for l in log if l.startswith('stop')]; start = [l for l in log if l.startswith('start')]
    w = stop[-1].split() if stop else ['?'] * 12
    check(not r0 and d == 0 and len(stop) == 1 and w[2] == str(len(want) // 2) and w[4] == '1' and w[6] == str(gaps), f'{name}: {stop} {r0} {d}')
    check(len(got) == len(want) and np.array_equal(got, want), f'{name}: every sample as expected, {len(got) // 2} of {len(want) // 2}'); check(start == [f'start {round(rate)} -> 0'], f'{name}: {start}')
cv = {'tx_convert': '1'}
x = noise(2.5e6 * 3); want, r = shape(x, 2.5e6, 1.0); judge('2.5 MS/s converted, CF32', send(x, 2.5e6, args=cv), want, r)
x = noise(1e6); want, r = shape(x, 1e6, 10 ** -.5); judge('1 MS/s converted, -10 dB', send(x, 1e6, gain=-10, args=cv), want, r)
i = np.round(noise(5e6) * 32767).astype('<i2'); want, r = shape(i / np.float32(32767), 5e6, 1.0); judge('5 MS/s converted, CS16', send(i, 5e6, fmt=SOAPY_SDR_CS16, args=cv), want, r)
top = 7.5e6 if MODE == 'fast' else 5e6; i = np.round(noise(top * 2) * 32767).astype('<i2'); judge(f'{top / 1e6} MS/s as it is, CS16', send(i, top, fmt=SOAPY_SDR_CS16), i.ravel(), top)
i = i[:1000000]; want = np.rint(i.ravel().astype(np.float32) / np.float32(32767) * np.float32(10 ** (-6 / 20)) * np.float32(32767)); res = send(i, top, gain=-6, fmt=SOAPY_SDR_CS16); check(len(res[0]) == len(want) and abs(res[0] - want).max() <= 1, 'as it is, -6 dB: within one step of rounding'); check('gain 0 -> 0' in res[1], str(res[1]))
P = [int(v) for v in rng.integers(300, 30000, 60)]; x = noise(sum(P)); e = np.cumsum([0] + P); want = np.concatenate([shape(x[a:b], 2.5e6, 1.0)[0] for a, b in zip(e[:-1], e[1:])])
res = send(x, 2.5e6, args=cv, packets=P, pause=.03); judge('60 packets converted, with pauses', res, want, shape(x[:300], 2.5e6, 1.0)[1], gaps=59)
dev.setDCOffset(TX, 0, 0); a = send(noise(1e5), 5e6)[1]; dev.setDCOffset(TX, 0, complex(.01, -.02)); b = send(noise(1e5), 5e6)[1]; dev.setDCOffset(TX, 0, 0); c = send(noise(1e5), 5e6)[1]
nul = lambda l: [v for v in l if v.startswith('null')]; check(not nul(a) and nul(b) == ['null 328 -655 -> 0'] and nul(c) == ['null 0 0 -> 0'], f'carrier correction: 0 leaves it alone, {nul(b)}, then {nul(c)}')
dev.setFrequency(TX, 0, 2437e6); g = dev.getDCOffset(TX, 0); a = send(noise(1e5), 5e6)[1]; dev.setFrequency(TX, 0, 5805e6); check(not nul(a) and g == 0, 'carrier correction: the other band is left alone')
def raw(x, n, flags, us): return dev.writeStream(st, [x], n, flags, timeoutUs=us).ret
dev.setSampleRate(TX, 0, 2.5e6); dev.setGain(TX, 0, 0); st = dev.setupStream(TX, SOAPY_SDR_CF32, [0], cv); dev.activateStream(st); big = noise(dev.getStreamMTU(st)); one = noise(1000); r = []; sent = []   # buffer full, no patience
for k in range(12):
    q = raw(big, len(big), SOAPY_SDR_END_BURST, 0); r.append(q); sent += [big] * (q > 0); q = raw(one, 1000, SOAPY_SDR_END_BURST, 0); r.append(q); sent += [one] * (q > 0)
before = os.path.getsize(TAP + '.iq') // 4; want = np.concatenate([shape(v, 2.5e6, 1.0)[0] for v in sent]); check(-1 in r and min(r) == -1 and before == len(want) // 2, f'no time to wait: {sum(v > 0 for v in r)} taken, {r.count(-1)} timeouts, and what was taken is with the driver ({before} of {len(want) // 2})')
d = dev.deactivateStream(st); got, log = tap(); check(d == 0 and np.array_equal(got, want), 'no time to wait: every sample as expected')
dev.activateStream(st); a = raw(one, 1000, SOAPY_SDR_END_BURST, 1000000); time.sleep(10.6); b = raw(one, 1000, SOAPY_SDR_END_BURST, 1000000); d = dev.deactivateStream(st); got, log = tap(); want = np.tile(shape(one, 2.5e6, 1.0)[0], 2)
check((a, b, d) == (1000, 1000, 0) and np.array_equal(got, want) and ' end 6 ' in str(log), f'10.6 s of nothing: starts again by itself, {(a, b, d)}')
dev.activateStream(st); a = raw(one, 1000, 0, 1000000); time.sleep(10.6); b = raw(one, 0, SOAPY_SDR_END_BURST, 1000000); time.sleep(.1); got, log = tap(); d = dev.deactivateStream(st); check((a, b, d) == (1000, 0, 0) and str(log).count('start ') == 1, f'an empty END_BURST after that: the transmitter stays off, {(a, b, d)}'); dev.closeStream(st)
def refused(f):
    try: f(); return False
    except Exception: return True
check(refused(lambda: dev.setSampleRate(TX, 0, 7.6e6 if MODE == 'fast' else 6e6)) and refused(lambda: dev.setDCOffset(TX, 0, .2)), 'too fast, or too large a correction: refused')
check(dev.getGainRange(TX, 0).minimum() == -30 and abs(dev.getSampleRateRange(TX, 0)[0].maximum() - (7.53e6 if MODE == 'fast' else 5.85e6)) < 1, f'ranges: {dev.getGainRange(TX, 0)} {dev.getSampleRateRange(TX, 0)[0]}')
print('FAIL' if bad else 'all pass'); open('/sys/kernel/debug/mt7921_sdr/tx_dry', 'w').write('N'); sys.exit(bool(bad))
