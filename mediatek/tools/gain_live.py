#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Gain changes in a running stream (MT7921_SDR_GAIN, GAIN_AT): is every sample there, does each piece have the level its gain gives after a
new start, and are the limits GAIN_AT tells right? Receives only, about 5 s a setting.

usage: gain_live.py [MHZ] [--changes 40] [--quick] [--nothing] [--save DIR]    (needs numpy; SDR mode up, nothing else holding the device; without MHZ:
                                                                    the quietest of a few channels)
       --nothing: for comparison the same loop, but it only asks the driver for its counters and leaves the gain alone
       gain_live.py --self-test                           (no card)
"""
import argparse, fcntl, os, struct, sys, threading, time
import numpy as np

START, STOP, INFO, GAIN, CHAIN, GAIN_AT = 0x40085301, 0x5302, 0x80385303, 0x40105304, 0x40045306, 0x8010530e
DEV = '/dev/mt7921_sdr'
# LNA, LPF, digital: 3 dB or more apart on one chain (both chains are taken before the digital gain, so two are equal there)
STEPS = [(4, 8, 0), (3, 8, 16), (4, 3, 16), (4, 8, -5), (2, 8, 27), (3, 2, 8)]


def power(raw, chains):
    """|x|^2 of the words, a row for each chain"""
    w = np.frombuffer(raw, '<u4'); w = w[:len(w) // chains * chains]
    i = (((w >> 16) & 0x3fff) ^ 0x2000).astype(np.float32) - 0x2000
    q = ((w & 0x3fff) ^ 0x2000).astype(np.float32) - 0x2000
    return (i * i + q * q).reshape(-1, chains).T


def level(p):
    """dB of the quiet part: the lower half of the means over 64 samples, so that a packet in the air doesn't count"""
    m = np.sort(p[:len(p) // 64 * 64].reshape(-1, 64).mean(1))
    return 10 * np.log10(m[:max(1, len(m) // 2)].mean() + 1e-9)


SETTLE = 5         # us after `until` that the receiver may take to settle


def middle(p, rate):
    """The median microsecond"""
    return np.median(p[:len(p) // rate * rate].reshape(-1, rate).mean(1)) + 1e-9


LAGS = [1, 4, 10, 20, 40, 80, 160, 320, 640, 1280]        # in 5 us, after `until`


def evaluate(raw, changes, refs, chains, rate, lost):
    """changes: (gain step, from, until, seconds the call took). refs: rounds x steps x chains, dB. Returns whether all is well; prints what was found"""
    refs = np.array(refs); low, high = refs.min(0), refs.max(0); live = {}
    p = power(raw, chains); word = 4 * chains; ok = True; worst = 0; off = tried = 0; lags = [[[0, 0] for _ in LAGS[1:]] for _ in range(chains)]; near = []; before = []; far = []
    db = lambda x, r: abs(10 * np.log10(x.mean(-1) / r)) > 1.5
    ends = [c[1] for c in changes[1:]] + [len(raw)]
    if not changes or any(not c[2] for c in changes):
        print('  FAIL: a change was not made in the running stream'); return False
    for (g, a, b, _), end, prev in zip(changes, ends, [0] + [c[2] for c in changes]):
        if not prev <= a <= b <= end: print(f'  FAIL: limits out of order: {prev} {a} {b} {end}'); return False
        for c in range(chains):
            x = p[c][-(-b // word):end // word]; l = level(x); worst = max(worst, low[g][c] - l, l - high[g][c]); live.setdefault((g, c), []).append(l)
            n = 20 * rate; ms = 1000 * rate         # against the millisecond beside it: what others send lasts about as long
            if len(x) >= n + 10 * rate:
                r = middle(x[n:n + ms], rate); near.append(x[:n].reshape(20, -1).mean(1) / r); tried += 3; off += db(x[SETTLE * rate:(SETTLE + 15) * rate].reshape(3, -1), r).sum()
                y = x[n:n + ms]; far += [*db(y[:len(y) // (5 * rate) * 5 * rate].reshape(-1, 5 * rate), r)]
            q = x[:len(x) // (5 * rate) * 5 * rate].reshape(-1, 5 * rate).mean(1); q = np.abs(10 * np.log10((q + 1e-9) / (np.median(q) + 1e-9))) > 1.5
            for k, (lo, hi) in enumerate(zip(LAGS, LAGS[1:])): lags[c][k][0] += q[lo:hi].sum(); lags[c][k][1] += len(q[lo:hi])
            y = p[c][max(-(-prev // word) + n, a // word - ms):a // word]
            if prev and len(y) >= 15 * rate:
                r = middle(y[:-5 * rate], rate); before.append(y[-5 * rate:].mean() / r)
    after = 10 * np.log10(np.median(near, 0)) if near else np.zeros(20); bef = 10 * np.log10(np.median(before)) if before else 0
    share = np.mean(far) if far else 0; most = share * tried + 3 * (share * (1 - share) * tried) ** .5 + 1
    enough = len(changes) >= 10          # for medians of single microseconds
    after = after - np.median(after[SETTLE:])    # against what follows at once: others in the air are louder now and then
    settled = max((k + 1 for k in range(20) if abs(after[k]) > 0.7), default=0)
    gap = [(c[2] - c[1]) / word / rate for c in changes]; took = [c[3] * 1e3 for c in changes]
    print(f'  {len(changes)} changes, a call takes {np.median(took):.2f} ms (at most {max(took):.2f}); old or new gain, not known which: {np.median(gap):.0f} us (at most {max(gap):.0f})')
    print('  step, chain: after new starts / in the running stream, dB: ' + '; '.join(f'{"/".join(map(str, STEPS[g]))}, {c}: {low[g][c]:.1f} to {high[g][c]:.1f} / {min(v):.1f} to {max(v):.1f}' for (g, c), v in sorted(live.items())))
    print(f'  outside what new starts gave by at most {worst:.1f} dB; 5 us before `from` {bef:+.1f} dB (the card has not been told of the change then: others in the air, or this PC), each us after it (median): ' + ' '.join(f'{v:+.1f}' for v in after) + (f'; settled after {settled} us' if enough else ''))
    print(f'  5 us windows from {SETTLE} to {SETTLE + 15} us after a change, off by more than 1.5 dB: {off} of {tried}; anywhere else {100 * share:.0f} % (packets in the air); lost: {lost}')
    for c in range(chains): print(f'  5 us windows more than 1.5 dB off their piece, column {c}, by time after a change: ' + ', '.join(f'{5 * lo} to {5 * hi} us {100 * a / max(1, b):.0f} %' for (a, b), lo, hi in zip(lags[c], LAGS, LAGS[1:])))
    for bad, why in ((worst > 1.5, 'level'), (off > most, 'limits wrong now and then'), (enough and settled > SETTLE, 'settles too late'), (any(lost.values()), 'samples lost')):
        if bad: ok = False; print(f'  FAIL: {why}')
    return ok


def run(fd, mhz, rate, chain, n, save, nothing):
    chains = 2 if chain == 2 else 1; rng = np.random.default_rng(1)
    gain = lambda manual, s=(0, 0, 0): fcntl.ioctl(fd, GAIN, struct.pack('<IIIi', manual, *s))
    where = lambda: struct.unpack('<QQ', fcntl.ioctl(fd, GAIN_AT, bytes(16)))
    info = lambda: dict(zip(('drops', 'seq_gaps', 'dev_gaps', 'bad_len'), struct.unpack('<QQQ7I4x', fcntl.ioctl(fd, INFO, bytes(56)))[2:6]))
    fcntl.ioctl(fd, CHAIN, struct.pack('<I', chain))
    def take(secs):
        out = []; t = time.monotonic()
        while time.monotonic() - t < secs: out.append(os.read(fd, 1 << 20))
        return b''.join(out)
    def stop():
        fcntl.ioctl(fd, STOP)
        while os.read(fd, 4 << 20): pass
    refs = []
    def new_starts():                                   # by way of the AGC and with the stream stopped, so as it was before
        refs.append([])
        for k, s in enumerate(STEPS):
            gain(0); gain(1, s); fcntl.ioctl(fd, START, struct.pack('<II', rate, mhz)); take(0.05); raw = take(0.06); refs[-1].append([level(x) for x in power(raw, chains)]); stop()
            if save: open(f'{save}/{rate}-{chain}-n{n}-start{len(refs)}-{k}.raw', 'wb').write(raw[:4 << 20])
    new_starts(); new_starts()
    fcntl.ioctl(fd, START, struct.pack('<II', rate, mhz)); now = len(STEPS) - 1; data = []; done = False
    def reader():
        while not done: data.append(os.read(fd, 1 << 20))
    th = threading.Thread(target=reader, daemon=True); th.start(); time.sleep(0.05); changes = []; t0 = time.monotonic()
    if nothing: gain(1, STEPS[0]); now = 0; time.sleep(0.05)
    for _ in range(n):
        if nothing: t = time.monotonic(); at = struct.unpack('<Q', fcntl.ioctl(fd, INFO, bytes(56))[8:16])[0]; changes.append((now, at, at, time.monotonic() - t)); time.sleep(0.02); continue
        now = (now + int(rng.integers(1, len(STEPS)))) % len(STEPS); t = time.monotonic(); gain(1, STEPS[now]); t = time.monotonic() - t
        changes.append((now, *where(), t)); time.sleep(0.02)
    done = True; th.join(2); lost = info(); stop(); gain(1, STEPS[-1]); new_starts(); raw = b''.join(data)
    if save:
        for k, (g, _, b, _) in enumerate(changes): open(f'{save}/{rate}-{chain}-n{n}-live{k}-{g}.raw', 'wb').write(raw[b:b + (1 << 21)])
    return evaluate(raw, changes, refs, chains, rate, lost)


def self_test():
    rng = np.random.default_rng(3); rate = 40; res = []
    for name, chains, late, wrong, want in (('good', 1, 0, 0, True), ('two chains', 2, 0, 0, True), ('settles 8 us late', 1, 8, 0, False), ('settles 3 us late', 1, 3, 0, True), ('one level 3 dB off', 1, 0, 3, False),
                                            ('two of 12 changes settle 12 us late', 1, -12, 0, False), ('chain 1 at one level 3 dB off', 2, 0, -3, False)):
        amp = [400 / 1.5 ** k for k in range(len(STEPS))]; n = 12; piece = 10000; x = []; changes = []; g = len(STEPS) - 1; at = 0
        noise = lambda k, a: np.round(rng.normal(size=(k * chains, 2)) * a).astype(int)
        x.append(noise(piece, amp[g])); at += piece
        for k in range(n):
            g = (g + 1 + k % 3) % len(STEPS); a = amp[g] * 10 ** (abs(wrong) * (k == 5) / 20); lag = late if late >= 0 else -late * (k in (3, 8))
            x += [noise(300, amp[(g + 2) % 6]), noise(lag * rate, amp[(g + 2) % 6]), noise(piece, a)]; changes.append((g, at * 4 * chains, (at + 300) * 4 * chains, 1e-3)); at += 300 + lag * rate + piece
            if wrong < 0: x[-1][::2] = noise(piece, amp[g])[::2]          # chain 0 right
        w = np.concatenate(x); raw = ((w[:, 0].astype(np.uint32) & 0x3fff) << 16 | w[:, 1].astype(np.uint32) & 0x3fff).astype('<u4').tobytes()
        refs = [[level(power(((v := noise(piece, a))[:, 0].astype(np.uint32) & 0x3fff).astype('<u4') << 16 | v[:, 1].astype(np.uint32) & 0x3fff, chains)[c]) for c in range(chains)] for a in amp]
        print(name); res.append(evaluate(raw, changes, [refs], chains, rate, {}) == want)
    print('self-test ok' if all(res) else f'self-test FAILED {res}'); return all(res)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('mhz', nargs='?', type=int); ap.add_argument('--changes', type=int, default=40); ap.add_argument('--quick', action='store_true'); ap.add_argument('--save'); ap.add_argument('--nothing', action='store_true'); ap.add_argument('--self-test', action='store_true')
    a = ap.parse_args()
    if a.self_test: sys.exit(not self_test())
    fd = os.open(DEV, os.O_RDONLY); good = True
    if not a.mhz:                                       # the loudest quarter of a millisecond in 0.1 s, at one gain
        fcntl.ioctl(fd, CHAIN, struct.pack('<I', 0)); fcntl.ioctl(fd, GAIN, struct.pack('<IIIi', 1, 4, 8, 0)); loud = {}
        for f in (5260, 5300, 5340, 5500, 5540, 5580, 5620, 5660, 5700, 5745, 5785, 5825, 5865, 5905):
            fcntl.ioctl(fd, START, struct.pack('<II', 40, f)); t = time.monotonic(); raw = b''
            while time.monotonic() - t < 0.13: raw += os.read(fd, 1 << 20)
            fcntl.ioctl(fd, STOP)
            while os.read(fd, 4 << 20): pass
            p = power(raw[1 << 20:], 1)[0]; m = 10 * np.log10(p[:len(p) // 10000 * 10000].reshape(-1, 10000).mean(1) + 1e-9); loud[f] = m.max(), np.median(m)
        a.mhz = min(loud, key=loud.get); print('MHz: loudest / median dB: ' + ', '.join(f'{f}: {x:.0f}/{y:.0f}' for f, (x, y) in loud.items()))
    for rate, chain in ((40, 0),) if a.quick else ((40, 0), (40, 1), (40, 2), (80, 0)):
        print(f'{a.mhz} MHz, {rate} MS/s, ' + ('both chains' if chain == 2 else f'chain {chain}'), flush=True); good &= run(fd, a.mhz, rate, chain, a.changes, a.save, a.nothing)
    os.close(fd); print('all well' if good else 'FAILED'); sys.exit(not good)
