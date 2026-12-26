# lead_bench.py [load] [qos] SPEC...: TRANSMITTER OFF. MT7921_SDR_TX_LEAD, with the driver probe.patch gives (it measures write() -> DAC itself). SPEC = rate(kS/s, 0: the link's):lead:kind:seconds
import fcntl, glob, os, random, struct, subprocess, sys, threading, time
P = '/sys/module/mt7921e/parameters/'; par = lambda n: open(P + n).read().strip()
if par('sdr_tx') != 'N' or par('sdr_tx_fast') != 'Y': sys.exit('needs SDR_TX_FAST=1 and no SDR_TX')
open('/sys/kernel/debug/mt7921_sdr/tx_dry', 'w').write('Y'); slow = any(open(d).read().strip() == '0x7961' for d in glob.glob('/sys/bus/pci/drivers/mt7921e/*/device')); load = 'load' in sys.argv; R = random.Random(3)
q = os.open('/dev/cpu_dma_latency', os.O_WRONLY) if 'qos' in sys.argv else None
if q is not None: os.write(q, struct.pack('<i', 20))
noise = [struct.unpack(f'<{2 * n}h', os.urandom(4 * n)) for n in (1999, 2003, 7600, 11401)]; X = [struct.pack(f'<{len(v)}h', *(a // 3 for a in v)) for v in noise]
KIND = dict(link=((.004, .02), [b''.join(X)[:4 * (11370 if slow else 10950)]]), small=((.004, .012), X[:2]), mix=((.0015, .006), X), busy=((.0002, .0022), X[2:]), long=((.004, .02), [b''.join(X)]), cont=None, contodd=None)
def cpu():
    for t in glob.glob('/proc/[0-9]*/comm'):
        try:
            if open(t).read().strip() == 'sdr_tx': f = open(t[:-4] + 'stat').read().rsplit(')', 1)[1].split(); return (int(f[11]) + int(f[12])) / os.sysconf('SC_CLK_TCK')
        except OSError: pass
    return 0
def run(spec):
    rate, lead, kind, secs = spec.split(':'); rate = float(rate) * 1e3 or (16e6 / 3 if slow else 7.5e6); lead, secs = int(lead), float(secs); w0 = time.time(); fd = os.open('/dev/mt7921_sdr', os.O_RDWR); n = k = 0; broke = ''; c = 0
    try:
        for i, f, v in ((0x40085305, '<Q', 5745000000), (0x4004530c, '<I', 4096), (0x4004530f, '<I', lead), (0x4004530a, '<I', int(rate))): fcntl.ioctl(fd, i, struct.pack(f, v))
        t0 = time.monotonic(); time.sleep(.01)
        while time.monotonic() - t0 < secs:
            if KIND[kind]: time.sleep(R.uniform(*KIND[kind][0])); x = R.choice(KIND[kind][1])
            else: x = X[2] if kind == 'cont' else X[3]
            while x: m = os.write(fd, x); n += m // 4; x = x[m:]
            k += 1
        c = cpu() / (time.monotonic() - t0)
    except BrokenPipeError: broke = f' BROKE OFF after {time.monotonic() - t0:.2f} s'
    a = bytearray(24)
    try: fcntl.ioctl(fd, 0x8018530b, a, True)
    except OSError as e: broke += f' errno {e.errno}'
    os.close(fd); s, end, gaps, late, low = struct.unpack('<QIIII', a); d = list(map(int, par('sdr_tx_delay').split())); h = d[4:]; seen = 0; p99 = 0
    for i, v in enumerate(h):
        seen += v
        if seen >= .99 * d[0]: p99 = (i + 1) / 8; break
    if os.path.exists(P + 'sdr_tx_hold'): print('   so far:', par('sdr_tx_hold'), flush=True)
    time.sleep(.05); log = subprocess.run(['journalctl', '-k', '-o', 'cat', '--since', f'@{w0:.3f}'], capture_output=True, text=True).stdout; bad = [w for w, t in (('PLAYED WRONG', 'did not play'), ('TORN', 'too late for the rest')) if t in log]
    fine = end == 1 and s == n and not bad and not broke and (gaps <= k - 1)
    print(f"{'ok  ' if fine else 'FAIL'} {'load' if load else 'idle'}{' qos' if q is not None else ''} {rate / 1e6:.2f} MS/s lead {lead:4} {kind:7} {k:6} writes, {d[0]:6} after silence ({d[1]} over it): mean {d[2] / max(d[0], 1) / 1e6:.2f}, 99 % under {p99:.2f}, most {d[3] / 1e6:.2f} ms; end {end}{broke}, {s - n:+d} samples, {gaps} gaps, late {late}, ring low {low}, thread {100 * c:.0f} % {' '.join(bad)}", flush=True)
L = [subprocess.Popen([sys.executable, '-I', '-c', 'while 1: pass']) for _ in range(os.cpu_count())] if load else []
try: [run(a) for a in sys.argv[1:] if ':' in a]
finally: [p.kill() for p in L]; [p.wait() for p in L]
print('BENCH-END', flush=True)
