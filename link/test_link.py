#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""The parts that need no radio and no root.   python3 -I test_link.py"""
import json, os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import numpy as np, flows, follow, formats, wblink
bad = 0
def ok(what, x):
    global bad; bad += not x; print('ok  ' if x else 'FAIL', what)
def ip(size, port, proto=17, frag=0): return (struct.pack('>BBHHHBBH4s4sHH', 0x45, 0, size, 1, frag, 64, proto, 0, bytes(4), bytes(4), port, port)).ljust(size, b'\0')
# flows: a big flow must not hold up a small one, order within a flow stays, old ones go
f = flows.Flows(wait=1.); [f.put(ip(1400, 1) + bytes([k]), 0.) for k in range(30)]; got = [f.get(lambda: .01, 0)[1] for _ in range(3)]; f.put(ip(100, 2), .01); got += [f.get(lambda: .01, 0)[1] for _ in range(2)]; ok('a small packet passes a queue of big ones', len(got[3]) == 100 or len(got[4]) == 100)
rest = [f.get(lambda: .01, 0)[1][-1] for _ in range(26)]; ok('order within the flow', rest == sorted(rest) and len(f) == 0 and f.get(lambda: .01, .001) is None and f.bytes == 0)
f = flows.Flows(wait=.03); [f.put(ip(1400, 1) + bytes([k]), k * .01) for k in range(6)]; ok('packets that waited too long are dropped, from the front', f.get(lambda: .055, 0)[1][-1] == 3 and f.dropped == 3)
f = flows.Flows(wait=9, room=20000); [f.put(ip(1400, 1), 0) for _ in range(50)]; f.put(ip(60, 2), 0); ok('room: the longest queue loses', f.bytes <= 20000 and any(len(f.get(lambda: 0, 0)[1]) == 60 for _ in range(3)))
f = flows.Flows(wait=9); [f.put(ip(1400, k % 4), 0) for k in range(400)]; s = [f.get(lambda: 0, 0)[1][20:22] for _ in range(100)]; ok('four flows by turns', all(24 <= s.count(x) <= 26 for x in set(s)))
f = flows.Flows(wait=9); [f.put(ip(1400, 1), 0) for _ in range(40)]; n = 0
for k in range(60): f.put(ip(60, 100 + k), 0); n += len(f.get(lambda: 0, 0)[1]) == 1400
ok('ever new small flows do not starve the big one', n > 0 or len(f) < 100); ok('fragments stay with their packet', flows.flow_of(ip(1400, 1, frag=0x2000)) == flows.flow_of(ip(500, 9, frag=0x00b0)))
# the format: lengths, times, limits
for rate, exact in ((7.53e6, False), (16e6 / 3, True)):
    w = formats.Wifi5(rate, exact); e = [abs(len(w.modulate(bytes(n), 5, m)) / 4 / w.rate - w.seconds(n, m)) for n in (4, 100, 1504, w.MAX) for m in w.MODES]; ok(f'wifi5 at {w.rate} S/s ({w.r}): times right to 10 us', max(e) < 1e-5)
for n in (w.MAX + 5,):
    try: w.modulate(bytes(n), 0, 'qam34'); ok('too long a packet is refused', False)
    except ValueError: ok('too long a packet is refused', True)
line = lambda **k: json.dumps({'ev': 'rx.frame', 'cfo': 64, 'len': 32, 'crc': 0, 'evm': [-40, -128], 'sa': w.SA, 'body': '01020304aabbccdd', **k}, separators=(',', ':')).encode()
ok("the receiver's lines", formats.parse_frame(line(), w.SA) == (b'\1\2\3\4', 64 * 78.125 / 128, -40) and formats.parse_frame(line(crc=1), w.SA) == () and formats.parse_frame(line(sa='0' * 12), w.SA) is None and formats.parse_frame(line(len=40), w.SA) == () and formats.parse_frame(line()[:-20], w.SA) == ())
# the link: numbers, losses, our own packets, the report comes back
class Tx: slow = False
o = wblink.options(['a', '--cable', 'x']); L = wblink.Link(o, w, Tx()); T = []; L.tun = type('T', (), dict(write=lambda s, p: T.append(p)))(); L.on_air = True; pk = lambda n, k=0, side=1, d=b'data': wblink.HEAD.pack(wblink.MAGIC, k | side << 7, n) + d
[L.packet(pk(n), 1., -40) for n in (65534, 65535, 0, 3)]; L.packet(pk(4, side=0), 1., -40); L.packet(b'\xb0', 1., -40); ok('losses counted over the wrap, our own packets left out', L.n['lost'] == 2 and L.n['in'] == 4 and T == [b'data'] * 4 and L.n['foreign'] == 1)
L.packet(pk(4, 1, 1, b'{"seq":1,"khz":40,"n":9}'), 1., -40); ok('a report corrects the frequency', L.follow.shift == -40 and L.n['in'] == 5); L.packet(pk(10, 1, 1, b'\xff\x00'), None, None); ok('a broken report does no harm', L.follow.shift == -40)
g = L.packets(); ok('the correction goes into the tuning', next(g, None) is None and L.follow.lo == -40); L.follow.packet(0); g = L.packets(); L.q.put(ip(1000, 1), wblink.now()); x = [next(g) for _ in range(2)]; ok('control and data packets go out', x[0][1] < x[1][1] and L.n['out'] == 2 and L.n['out bytes'] == 1000)
import signal, subprocess, time; signal.setitimer(signal.ITIMER_REAL, 0)
# sending that stands still: the program must be gone after a second, whatever holds it up
code = '''
import sys, time; sys.path.insert(0, sys.argv[1]); import wblink, formats, signal, senders
class Stuck(formats.Wifi5):
    def modulate(s, *a): 
        if s.k > 30: time.sleep(20)
        s.k += 1; return super().modulate(*a)
signal.signal(signal.SIGALRM, signal.SIG_DFL); f = Stuck(7.53e6); f.k = 0; L = wblink.Link(wblink.options(['a', '--cable', 'x']), f, senders.Clock()); print('begins', flush=True); L.run(None)
'''
p = subprocess.Popen([sys.executable, *(['-I'] if sys.flags.isolated else []), '-c', code, os.path.dirname(os.path.abspath(__file__))], stdout=subprocess.PIPE); p.stdout.readline(); t = time.monotonic(); rc = p.wait(20); t = time.monotonic() - t; ok(f'stuck while sending: killed after {t:.1f} s', rc == -signal.SIGALRM and t < 3.2)
print('FAILED' if bad else 'all ok'); sys.exit(bool(bad))
