#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Gain changes in a running stream (MT7921_SDR_GAIN, GAIN_AT): is every sample there, does each piece have the level its gain gives after a
new start, and are the limits GAIN_AT tells right? Receives only, about 5 s a setting.

usage: gain_live.py [MHZ] [--changes 40] [--quick]        (needs numpy; SDR mode up, nothing else holding the device; a quiet channel)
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


def middle(p, rate):
    """The median microsecond"""
    return np.median(p[:len(p) // rate * rate].reshape(-1, rate).mean(1)) + 1e-9


def evaluate(raw, changes, refs, chains, rate, lost):
    """changes: (gain step, from, until, seconds the call took). Returns whether all is well; prints what was found"""
    p = power(raw, chains); word = 4 * chains; ok = True; worst = 0; off = 0; near = []; before = []; last = [None] * chains
    ends = [c[1] for c in changes[1:]] + [len(raw)]
    if not changes or any(not c[2] for c in changes):
        print('  FAIL: a change was not made in the running stream'); return False
    for (g, a, b, _), end, prev in zip(changes, ends, [0] + [c[2] for c in changes]):
        if not prev <= a <= b <= end: print(f'  FAIL: limits out of order: {prev} {a} {b} {end}'); return False
        for c in range(chains):
            x = p[c][-(-b // word):end // word]; l = level(x); worst = max(worst, abs(l - refs[g][c]))
            n = 20 * rate; r = middle(x, rate) if len(x) >= 4 * n else None
            if r: near.append(x[:n].reshape(20, -1).mean(1) / r); off += abs(10 * np.log10(x[:5 * rate].mean() / r)) > 1.5
            y = p[c][max(prev // word, a // word - 5 * rate):a // word]
            if len(y) == 5 * rate and last[c]: before.append(y.mean() / last[c]); off += abs(10 * np.log10(before[-1])) > 1.5
            last[c] = r
    after = 10 * np.log10(np.median(near, 0)) if near else np.zeros(20); bef = 10 * np.log10(np.median(before)) if before else 0
    gap = [(c[2] - c[1]) / word / rate for c in changes]; took = [c[3] * 1e3 for c in changes]
    print(f'  {len(changes)} changes, a call takes {np.median(took):.2f} ms (at most {max(took):.2f}); old or new gain, not known which: {np.median(gap):.0f} us (at most {max(gap):.0f})')
    print(f'  level against the same gain after a new start: at most {worst:.1f} dB apart; 5 us before the change {bef:+.1f} dB, each us after it (median): ' + ' '.join(f'{v:+.1f}' for v in after))
    print(f'  5 us before or after a change off by more than 1.5 dB: {off} (a packet in the air can do that); lost: {lost}')
    for bad, why in ((worst > 1.2, 'level'), (off > max(1, len(changes) // 20), 'limits wrong now and then'), (abs(bef) > 1, 'the old gain ends too early'), (np.abs(after).max() > 1, 'not settled at `until`'), (any(lost.values()), 'samples lost')):
        if bad: ok = False; print(f'  FAIL: {why}')
    return ok


def run(fd, mhz, rate, chain, n):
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
    for s in STEPS:                                     # by way of the AGC and with the stream stopped, so as it was before
        gain(0); gain(1, s); fcntl.ioctl(fd, START, struct.pack('<II', rate, mhz)); take(0.05); refs.append([level(x) for x in power(take(0.1), chains)]); stop()
    print('  levels after a new start:', ' '.join(f'{s[0]}/{s[1]}/{s[2]}: ' + ','.join(f'{x:.1f}' for x in r) for s, r in zip(STEPS, refs)))
    fcntl.ioctl(fd, START, struct.pack('<II', rate, mhz)); now = len(STEPS) - 1; data = []; done = False
    def reader():
        while not done: data.append(os.read(fd, 1 << 20))
    th = threading.Thread(target=reader, daemon=True); th.start(); time.sleep(0.05); changes = []; t0 = time.monotonic()
    for _ in range(n):
        now = (now + int(rng.integers(1, len(STEPS)))) % len(STEPS); t = time.monotonic(); gain(1, STEPS[now]); t = time.monotonic() - t
        changes.append((now, *where(), t)); time.sleep(0.02)
    done = True; th.join(2); lost = info(); stop()
    return evaluate(b''.join(data), changes, refs, chains, rate, lost)


def self_test():
    rng = np.random.default_rng(3); rate = 40; res = []
    for name, chains, late, wrong, want in (('good', 1, 0, 0, True), ('two chains', 2, 0, 0, True), ('settles 5 us late', 1, 5, 0, False), ('one level 3 dB off', 1, 0, 3, False),
                                            ('two of 12 changes settle 5 us late', 1, -5, 0, False), ('chain 1 at one level 3 dB off', 2, 0, -3, False)):
        amp = [400 / 1.5 ** k for k in range(len(STEPS))]; n = 12; piece = 10000; x = []; changes = []; g = len(STEPS) - 1; at = 0
        noise = lambda k, a: np.round(rng.normal(size=(k * chains, 2)) * a).astype(int)
        x.append(noise(piece, amp[g])); at += piece
        for k in range(n):
            g = (g + 1 + k % 3) % len(STEPS); a = amp[g] * 10 ** (abs(wrong) * (k == 5) / 20); lag = late if late >= 0 else -late * (k in (3, 8))
            x += [noise(300, amp[(g + 2) % 6]), noise(lag * rate, amp[(g + 2) % 6]), noise(piece, a)]; changes.append((g, at * 4 * chains, (at + 300) * 4 * chains, 1e-3)); at += 300 + lag * rate + piece
            if wrong < 0: x[-1][::2] = noise(piece, amp[g])[::2]          # chain 0 right
        w = np.concatenate(x); raw = ((w[:, 0].astype(np.uint32) & 0x3fff) << 16 | w[:, 1].astype(np.uint32) & 0x3fff).astype('<u4').tobytes()
        refs = [[level(power(((v := noise(piece, a))[:, 0].astype(np.uint32) & 0x3fff).astype('<u4') << 16 | v[:, 1].astype(np.uint32) & 0x3fff, chains)[c]) for c in range(chains)] for a in amp]
        print(name); res.append(evaluate(raw, changes, refs, chains, rate, {}) == want)
    print('self-test ok' if all(res) else f'self-test FAILED {res}'); return all(res)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('mhz', nargs='?', type=int, default=5825); ap.add_argument('--changes', type=int, default=40); ap.add_argument('--quick', action='store_true'); ap.add_argument('--self-test', action='store_true')
    a = ap.parse_args()
    if a.self_test: sys.exit(not self_test())
    fd = os.open(DEV, os.O_RDONLY); good = True
    for rate, chain in ((40, 0),) if a.quick else ((40, 0), (40, 1), (40, 2), (80, 0)):
        print(f'{a.mhz} MHz, {rate} MS/s, ' + ('both chains' if chain == 2 else f'chain {chain}'), flush=True); good &= run(fd, a.mhz, rate, chain, a.changes)
    os.close(fd); print('all well' if good else 'FAILED'); sys.exit(not good)
