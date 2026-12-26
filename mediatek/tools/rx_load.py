#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""What receiving costs, and how late samples come, with an interrupt for every packet (sdr_poll_us 0) and with a look at the ring every so many
us: both by turns in one running stream (both chains at 40 MS/s, 320 MB/s). Receives only. As root, for the module parameter.

usage: rx_load.py [MHZ] [--us 0,100,0,200,0,50,0] [--secs 3]
       rx_load.py [MHZ] --around SECONDS      begins, ends, begins anew, retunes and changes the gain with the clock on: do the samples go on, all of them?
load: per cent of one core, all that isn't idle on the whole computer (so best with nothing else running), and of it the receive thread and this reader.
      From the kernel's tick, which may leave out time inside interrupt handlers (it does without CONFIG_IRQ_TIME_ACCOUNTING): then interrupts cost more than it says.
late: when a read() came back, against the samples' own clock and the earliest one in the interrupt turns: what the way to a program adds, us.
"""
import argparse, fcntl, glob, os, random, select, struct, sys, time
import numpy as np
START, STOP, INFO, GAIN, TUNE, CHAIN = 0x40085301, 0x5302, 0x80385303, 0x40105304, 0x40085305, 0x40045306
PARAM = '/sys/module/mt7921e/parameters/sdr_poll_us'; BPS = 320e6; HZ = os.sysconf('SC_CLK_TCK')


def lateness(turns):
    """turns: (us, times, bytes so far). The samples' clock against the computer's from the earliest reads of the interrupt turns; lateness a turn"""
    t = np.concatenate([x[1] for x in turns if x[0] == 0]); b = np.concatenate([x[2] for x in turns if x[0] == 0]) / BPS; d = t - b; t0 = t[0]
    k = np.floor((t - t0) / 0.25).astype(int); i = np.array([np.flatnonzero(k == v)[np.argmin(d[k == v])] for v in np.unique(k)])
    slope, base = np.polyfit(t[i] - t0, d[i], 1) if len(i) > 2 else (0, d.min()); base += np.min(d - slope * (t - t0) - base)
    return [1e6 * (x[1] - x[2] / BPS - slope * (x[1] - t0) - base) for x in turns]


def self_test():
    rng = np.random.default_rng(1); turns = []; t = 100.0
    for us in (0, 100, 0):
        n = 40000; at = np.arange(1, n + 1) * 8192 / BPS + (t - 100); b = np.round(at * BPS); c = at * (1 + 2e-5) + 100 + 30e-6 + rng.exponential(5e-6, n) + (rng.uniform(0, us * 1e-6, n) if us else 0); turns.append((us, c, b)); t += n * 8192 / BPS
    m = [np.median(x) for x in lateness(turns)]; ok = m[0] < 8 and m[2] < 8 and 45 < m[1] < 62; print('medians', [round(float(x), 1) for x in m], 'self-test ok' if ok else 'self-test FAILED'); return ok


def around(mhz, secs):
    """streams of random kinds, in each every step once in random order, then the end and the next one right away"""
    rng = random.Random(1); fd = os.open('/dev/mt7921_sdr', os.O_RDONLY); buf = bytearray(1 << 20); was = open(PARAM).read(); done = {}; bad = []; worst = 0.; end = time.monotonic() + secs; streams = 0
    info = lambda: struct.unpack('<QQQ7I4x', fcntl.ioctl(fd, INFO, bytes(56)))[2:6]
    gain = lambda on, dig: fcntl.ioctl(fd, GAIN, struct.pack('<IIIi', on, 4, 3, dig))
    def go_on(what, bps, s=0.15):
        """do samples keep coming, at the full rate, none lost?"""
        nonlocal worst
        n = 0; t0 = last = None; stop = time.monotonic() + 1
        while time.monotonic() < stop:
            if not select.select([fd], [], [], 0.25)[0]: bad.append(f'{what}: nothing for 250 ms'); return
            k = os.readv(fd, [buf]); now = time.monotonic()
            if t0 is None:
                if k < len(buf): t0 = last = now; stop = now + s          # (all that had piled up is read)
                continue
            n += k; worst = max(worst, now - last); last = now
        if t0 is None: bad.append(f'{what}: the reader does not keep up'); return
        got = n / max(last - t0, 1e-9) / bps; done[what] = done.get(what, 0) + 1
        if not 0.95 < got < 1.05: bad.append(f'{what}: {got:.2f} of the rate')
        if any(info()): bad.append(f'{what}: lost {info()}')
    try:
        while time.monotonic() < end and not bad:
            rate, chain = rng.choice([(40, 0), (40, 1), (80, 0), (80, 1), (40, 2)]); bps = rate * 4e6 * (2 if chain == 2 else 1); streams += 1; open(PARAM, 'w').write('100')
            fcntl.ioctl(fd, CHAIN, struct.pack('<I', chain)); gain(1, 0); fcntl.ioctl(fd, START, struct.pack('<II', rate, mhz)); go_on('START', bps)
            steps = {'retune': lambda: fcntl.ioctl(fd, TUNE, struct.pack('<Q', (mhz + rng.choice([-20, 0, 20])) * 1000000)), 'gain, goes on': lambda: gain(1, rng.choice([-5, 5, 16])), 'gain, begins anew': lambda: (gain(0, 0), gain(1, 0)),
                     'same chain, begins anew': lambda: fcntl.ioctl(fd, CHAIN, struct.pack('<I', chain)), 'to interrupts': lambda: open(PARAM, 'w').write('0'), 'to 50 us': lambda: open(PARAM, 'w').write('50'), 'to 500 us': lambda: open(PARAM, 'w').write('500'), 'to 100 us': lambda: open(PARAM, 'w').write('100')}
            for what in rng.sample(sorted(steps), len(steps)): steps[what](); go_on(what, bps)
            fcntl.ioctl(fd, STOP); done['STOP'] = done.get('STOP', 0) + 1
    finally:
        open(PARAM, 'w').write(was); fcntl.ioctl(fd, STOP); os.close(fd)
    print(f'{streams} streams; ' + ', '.join(f'{k} {v}' for k, v in sorted(done.items())) + f'; longest wait for samples {1e3 * worst:.1f} ms'); [print('  FAIL', b) for b in bad[:9]]; print('all went on' if not bad else 'FAILED'); return not bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('mhz', nargs='?', type=int, default=5500); ap.add_argument('--us', default='0,100,0,200,0,50,0'); ap.add_argument('--secs', type=float, default=3); ap.add_argument('--around', type=float); ap.add_argument('--self-test', action='store_true'); a = ap.parse_args()
    if a.self_test: sys.exit(not self_test())
    if a.around: sys.exit(not around(a.mhz, a.around))
    napi = [p for p in glob.glob('/proc/[0-9]*/comm') if open(p).read().startswith('napi/phy')]
    ticks = lambda p: sum(map(int, open(p.replace('comm', 'stat')).read().rsplit(')', 1)[1].split()[11:13]))
    def load():
        v = list(map(int, open('/proc/stat').readline().split()[1:9])); return time.monotonic(), sum(v) - v[3] - v[4], sum(map(ticks, napi)), time.process_time()
    fd = os.open('/dev/mt7921_sdr', os.O_RDONLY); was = open(PARAM).read(); buf = bytearray(1 << 20); turns = []; rows = []; total = 0
    info = lambda: struct.unpack('<QQQ7I4x', fcntl.ioctl(fd, INFO, bytes(56)))[2:5]
    fcntl.ioctl(fd, CHAIN, struct.pack('<I', 2)); fcntl.ioctl(fd, GAIN, struct.pack('<IIIi', 1, 4, 0, 0))
    try:
        time.sleep(1); x = load(); time.sleep(2); y = load(); print(f'nothing received: {100 * (y[1] - x[1]) / HZ / (y[0] - x[0]):.0f} % of a core')
        open(PARAM, 'w').write('0'); fcntl.ioctl(fd, START, struct.pack('<II', 40, a.mhz)); lost = info()
        for us in map(int, a.us.split(',')):
            open(PARAM, 'w').write(str(us)); T = np.zeros(1 << 17); B = np.zeros(1 << 17); n = 0; end = time.monotonic() + 0.2
            while time.monotonic() < end: total += os.readv(fd, [buf])
            x = load(); end = x[0] + a.secs
            while n < len(T):
                total += os.readv(fd, [buf]); now = time.monotonic(); T[n] = now; B[n] = total; n += 1
                if now > end: break
            y = load(); s = y[0] - x[0]; now = info(); rows.append((us, 100 * (y[1] - x[1]) / HZ / s, 100 * (y[2] - x[2]) / HZ / s, 100 * (y[3] - x[3]) / s, n / s, tuple(p - q for p, q in zip(now, lost)))); lost = now; turns.append((us, T[:n], B[:n]))
    finally:
        open(PARAM, 'w').write(was); fcntl.ioctl(fd, STOP); os.close(fd)
    for (us, busy, nt, me, reads, l), q in zip(rows, lateness(turns)):
        print(f'{"interrupts " if not us else f"every {us:3d} us"}: load {busy:4.0f} % (receive thread {nt:3.0f}, reader {me:3.0f}); {reads:6.0f} reads/s; late {np.median(q):4.0f} us, 99 % {np.percentile(q, 99):5.0f}, at most {q.max():6.0f}; lost {l}')
    sys.exit(any(any(r[5]) for r in rows))


if __name__ == '__main__': main()
