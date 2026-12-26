#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""The parts that need no radio and no root.   python3 -I test_link.py"""
import json, os, signal, struct, subprocess, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import numpy as np, flows, follow, formats, senders, wblink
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
f = flows.Flows(wait=9, room=1 << 24); [f.put(ip(1400, 1), 0) for _ in range(400)]; n = 0
for k in range(300): f.put(ip(60, 100 + k), 0); n += len(f.get(lambda: 0, 0)[1]) == 1400
ok(f'ever new small flows do not starve the big one: {n} of 300 packets are its', n >= 5 and len(f.q) <= 64); f = flows.Flows(wait=9, room=1 << 24); [f.put(ip(1400, 1), 0) for _ in range(400)]; n = 0
for k in range(300): f.put(ip(60, 2 + k % 2), 0); n += len(f.get(lambda: 0, 0)[1]) == 1400
ok(f'nor do two that come and go: {n} of 300 packets are its', n >= 8); ok('fragments stay with their packet', flows.flow_of(ip(1400, 1, frag=0x2000)) == flows.flow_of(ip(500, 9, frag=0x00b0)))
# the format: lengths, times, limits
for rate, exact in ((7.53e6, False), (16e6 / 3, True)):
    w = formats.Wifi5(rate, exact); e = [abs(len(w.modulate(bytes(n), 5, m)) / 4 / w.rate - w.seconds(n, m)) for n in (4, 100, 1504, w.MAX) for m in w.MODES]; ok(f'wifi5 at {w.rate} S/s ({w.r}): times right to 10 us', max(e) < 1e-5)
for n in (w.MAX + 5,):
    try: w.modulate(bytes(n), 0, 'qam34'); ok('too long a packet is refused', False)
    except ValueError: ok('too long a packet is refused', True)
line = lambda **k: json.dumps({'ev': 'rx.frame', 'cfo': 64, 'len': 32, 'crc': 0, 'rssi': [59, 53], 'evm': [-40, -128], 'sa': w.SA, 'body': '01020304aabbccdd', **k}, separators=(',', ':')).encode()
ok("the receiver's lines", formats.parse_frame(line(), w.SA) == (b'\1\2\3\4', 64 * 78.125 / 128, -40) and formats.parse_frame(line(crc=1), w.SA) == () and formats.parse_frame(line(sa='0' * 12), w.SA) is None and formats.parse_frame(line(len=40), w.SA) == () and formats.parse_frame(line()[:-20], w.SA) == ())
# the link: numbers, losses, our own packets, the report comes back
class Tx: slow = False
o = wblink.options(['a', '--cable', 'x']); L = wblink.Link(o, w, Tx()); T = []; L.tun = type('T', (), dict(write=lambda s, p: T.append(p)))(); L.tracks = True; pk = lambda n, k=0, side=1, d=b'data': wblink.HEAD.pack(wblink.MAGIC, k | side << 7, n) + d
[L.packet(pk(n), 1., -40) for n in (65534, 65535, 0, 3)]; L.packet(pk(4, side=0), 1., -40); L.packet(b'\xb0', 1., -40); ok('losses counted over the wrap, our own packets left out', L.n['lost'] == 2 and L.n['in'] == 4 and T == [b'data'] * 4 and L.n['foreign'] == 1)
L.packet(pk(4, 1, 1, b'{"seq":1,"khz":40,"n":9}'), 1., -40); ok('a report corrects the frequency', L.follow.shift == -40 and L.n['in'] == 5); L.packet(pk(10, 1, 1, b'\xff\x00'), None, None); ok('a broken report does no harm', L.follow.shift == -40)
[L.packet(pk(11 + k, 1, 1, b), None, None) for k, b in enumerate((b'{"seq":1e999,"khz":1,"n":9}', b'{"seq":2,"khz":1,"n":1e999}', b'[]', b'9' * 5000))]; ok('nor numbers without end', L.follow.shift == -40)
g = L.packets(); ok('the correction goes into the tuning', next(g, None) is None and L.follow.lo == -40); L.follow.packet(0); g = L.packets(); L.q.put(ip(1000, 1), wblink.now()); x = [next(g) for _ in range(2)]; ok('control and data packets go out', x[0][1] < x[1][1] and L.n['out'] == 2 and L.n['out bytes'] == 1000)
signal.setitimer(signal.ITIMER_REAL, 0)
# sending that stands still: the program must be gone after a second, whatever holds it up
code = '''
import sys, time; sys.path.insert(0, sys.argv[1]); import wblink, formats, signal, senders
class Stuck(formats.Wifi5):
    def modulate(s, *a): 
        if s.k > 30: time.sleep(20)
        s.k += 1; return super().modulate(*a)
signal.signal(signal.SIGALRM, signal.SIG_DFL); f = Stuck(7.53e6); f.k = 0; L = wblink.Link(wblink.options(['a', '--cable', 'x']), f, senders.Clock()); print('begins', flush=True); L.run()
'''
p = subprocess.Popen([sys.executable, *(['-I'] if sys.flags.isolated else []), '-c', code, os.path.dirname(os.path.abspath(__file__))], stdout=subprocess.PIPE); p.stdout.readline(); t = time.monotonic(); rc = p.wait(20); t = time.monotonic() - t; ok(f'stuck while sending: killed after {t:.1f} s', rc == -signal.SIGALRM and t < 3.2)
# the limits, asked for by the sending thread alone
def link(*a, end='a', **k): L = wblink.Link(wblink.options([end, *(a or ('--cable', 'x'))]), k.get('fmt', w), k.get('tx', senders.Clock()), k.get('cable')); return L
class Dead: dead = lambda s: 'gone'
L = link('--cable', 'x', '--seconds', '9'); t0 = L.t0; ok('time limit', not L.limits(t0 + 8.9) and L.limits(t0 + 9.1) and L.why == 'the time is over'); L = link('--cable', 'x', '--silence', '3'); ok('nobody there', not L.limits(L.t0 + 17.9) and L.limits(L.t0 + 18.1)); L = link('--cable', 'x', '--silence', '3'); L.heard = L.t0 + 5
ok('silence', not L.limits(L.t0 + 7.9) and L.limits(L.t0 + 8.1) and 'nothing heard' in L.why); L = link(); L.receiver = Dead(); ok('a dead receiver', L.limits(L.t0) and L.why == 'gone')
for what, a in (('the log can not be written', ('--log', '/nowhere/x')), ('no log', ())): t0 = time.monotonic(); L = link('--cable', 'x', '--seconds', '1', *a); L.run(); ok(f'{what}: ends after {time.monotonic() - t0:.1f} s ({L.why})', time.monotonic() - t0 < 1.6)
L = link('--cable', 'x', '--seconds', '1'); L._watch = lambda: time.sleep(9); t0 = time.monotonic(); L.run(); ok('the log stands still: ends all the same', time.monotonic() - t0 < 1.6); signal.setitimer(signal.ITIMER_REAL, 0)
def refused(*a):
    try: sys.stderr = open(os.devnull, 'w'); wblink.options(a); return False
    except SystemExit: return True
    finally: sys.stderr = sys.__stderr__
A, B = (wblink.options([x, '--cable', 'x']) for x in 'ab'); ok('options: nothing on the air unasked for, two channels, limits', refused('a') and refused('a', '--on-air', '--cable', 'x') and refused('a', '--on-air', '--card') and refused('a', '--cable', 'x', '--lo', '30') and refused('a', '--cable', 'x', '--tx-mhz', '5745') and refused('a', '--cable', 'x', '--seconds', '9999') and not A.on_air and (A.tx_mhz, A.rx_mhz) == (B.rx_mhz, B.tx_mhz))
slow = type('T', (), dict(exact=True))(); ok('the card decides about the modulation, unless told', [link('--cable', 'x', *m, end=e, tx=x).o.mode for e, x, m in (('a', senders.Clock(), ()), ('b', senders.Clock(), ()), ('a', slow, ()), ('b', slow, ()), ('b', slow, ('--mode', 'qam34')))] == ['qam34', 'qam34', 'qam12', 'qam12', 'qam34'] and refused('b', '--cable', 'x', '--mode', 'x') and all(F.CAREFUL in F.MODES for F in formats.FORMATS.values()))
# both ends against each other, each hearing the other's drift: reports, tuning, the sturdiest mode for them
class Spy(formats.Wifi5):
    def modulate(s, d, n, m, khz=0.): s.seen.append((d[1] & 127, m, khz)); return b''
F = [Spy(7.53e6), Spy(7.53e6)]; drift = (33., -52.); E = []
for k in (0, 1): F[k].seen = []; E.append(link('--cable', 'x', '--drift', '0', '--seconds', '6', end='ab'[k], fmt=F[k], cable=lambda d, at, k=k: abs(at + drift[k]) < 78 and E[1 - k].packet(d, at + drift[k], -40)))
import threading; signal.signal(signal.SIGALRM, signal.SIG_IGN); H = [threading.Thread(target=e.run) for e in E]; [h.start() for h in H]; [h.join() for h in H]; signal.setitimer(signal.ITIMER_REAL, 0); signal.signal(signal.SIGALRM, signal.SIG_DFL)
ok(f'two ends find each other: off by {[round(e.follow.lo + e.follow.shift + d, 1) for e, d in zip(E, drift)]} kHz, tuned {[e.n["tuned"] for e in E]} times', all(abs(e.follow.lo + e.follow.shift + d) < 3 and 1 <= e.n['tuned'] <= 3 and abs(e.follow.shift) < 8 for e, d in zip(E, drift))); ok('reports go in the sturdiest mode', all({m for c, m, _ in f.seen if c == 1} == {w.MODES[0]} for f in F))
L = link('--cable', 'x', '--drift', '0'); L.t0 = L.heard = wblink.now() - 40; L.o.silence = 99; L.follow.heard = None; L.heard = None; g = L.packets(); next(g); next(g); ok('alone: no search', L.follow.shift == 0 and L.follow.heard is None); signal.setitimer(signal.ITIMER_REAL, 0)
L = link('--cable', 'x', '--drift', '0', fmt=F[0]); L.follow.shift = 7.; F[0].seen = []; next(L.packets()); ok('the shift gets into the signal', F[0].seen[0][2] == 7); signal.setitimer(signal.ITIMER_REAL, 0)
R = b'{"seq":1,"khz":4,"n":9}'; L.packet(pk(1, 1, 1, R), 0., -40); L.follow.heard = -9.; L.packet(pk(2, 1, 1, R), 0., -40); same = L.follow.heard == -9.; L.packet(pk(3, 1, 1, R.replace(b'1', b'2')), 0., -40); ok('a report that is only repeated is not a new one', same and L.follow.heard > 0)
# the I/Q turns the right way
y = [(lambda v: v[::2] + 1j * v[1::2])(np.frombuffer(w.modulate(bytes(range(200)), 1, 'qpsk12', k), '<i2').astype(float)) for k in (0., 50.)]; z = y[1] * y[0].conj(); fs = np.arange(-100, 101.); ok('+50 kHz are +50 kHz', fs[np.argmax([abs(np.sum(z * np.exp(-2e3j * np.pi * f * np.arange(len(z)) / w.rate))) for f in fs])] == 50)
# the card, made up: it fits the driver's permission, and is closed whatever happens
d = tempfile.mkdtemp(); keep = senders.P, senders.DRY, senders.DEV, senders.fcntl.ioctl; senders.P, senders.DRY, senders.DEV = d + '/', d + '/dry', d + '/dev'; put = lambda n, v: open(d + '/' + n, 'w').write(v); [put(n, v) for n, v in (('sdr_tx_fast', 'Y'), ('sdr_tx', 'N'), ('dev', ''))]
def no(*a):
    try: senders.Card(*a); return False
    except RuntimeError: return True
C1 = senders.Card(5825, 0, False); dry = open(d + '/dry').read(); ok('the driver must not be able to transmit in a dry run, and the other way round', no(5825, 0, True) and dry == 'Y' and not no(5825, 0, False) and (put('sdr_tx', 'Y'), no(5825, 0, False))[1])
calls = []; args = {}; senders.fcntl.ioctl = lambda fd, n, *a: (os.fstat(fd), calls.append(n), args.update({n: a})); C1.fmt_rate = 7500000; fds = lambda: len(os.listdir('/proc/self/fd')); n0 = fds()
def boom(): yield b'\0' * 400, .1; raise ValueError
try: C1.stream(boom(), 0.); caught = False
except ValueError: caught = True
ok('an error while sending closes the card', caught and fds() == n0); C1.gain = 7; C1.stream(iter([(b'\0' * 400, .1)]), 12.); ok('tuned to the channel plus the offset, with the strength asked for', args[senders.TUNE][0] == struct.pack('<Q', 5825012000) and args[senders.TX_GAIN][0] == struct.pack('<I', 7)); ok('tuning, strength, start, stop, closed', calls[-6:] == [senders.TUNE, senders.TX_GAIN, senders.TX_AHEAD, senders.TX_LEAD, senders.TX_START, senders.TX_STOP] and fds() == n0); senders.fcntl.ioctl = keep[3]; senders.P, senders.DRY, senders.DEV = keep[:3]
import glob; put('chip', '0x7961'); put('sdr_tx', 'Y'); put('dry', 'Y'); keep2 = glob.glob; glob.glob = lambda *a: [d + '/chip']; senders.P, senders.DRY = d + '/', d + '/dry'; ok('an MT7921 sends on its clean channels only', no(5825, 80, True) and open(d + '/dry').read() == 'Y' and not no(5745, 80, True)); glob.glob = keep2; senders.P, senders.DRY = keep[:2]
# what only the air needs
ok('on the air the frequency is followed', link('--on-air', '--usb', '2-1', '--rxdemo', 'x').tracks and not link().tracks); L = link('--cable', 'x', '--drift', '0'); L.number = 65535; g = L.packets(); next(g); next(g); ok('packet numbers start over', L.number == 1)
L = link('--cable', 'x', '--drift', '0'); [L.packet(pk(k, 1, 1, b'{"seq":%d,"khz":0,"n":13,"evm":-20}' % k), 0., -40) for k in range(1, 5)]; ok('heard poorly: the transmitter is begun anew, once', list(L.packets()) == [] and L.n['begun anew'] == 1 and next(L.packets()) and L.n['begun anew'] == 1)
L = link('--cable', 'x', '--drift', '0', '--silence', '99'); L.packet(pk(1), None, None); L.follow.heard = -99.; g = L.packets(); next(g); next(g); ok('no frequency measured: no search', L.follow.shift == 0 and L.follow.at is None); signal.setitimer(signal.ITIMER_REAL, 0)
def stops(ends):
    ends = iter(ends); L = link(); L.tx = type('T', (), dict(stream=lambda s, p, k: dict(end=next(ends, 1)) if (L.n.update(x=1), L.n['x'] < 15)[1] else (L.end('enough'), dict(end=1))[1]))(); L.run(); return L.why
ok('a card that stops again and again; new tunings are no such stops', stops([1] * 8 + [4]) == 'enough' and 'again and again' in stops([4] * 9) and 'the card stopped' in stops([3]))
# the receiver, played by a small program: messages between, a cut line, somebody else's packet, all byte values; then it dies
big = bytes(range(256)) * 5; fake = d + '/rxdemo'; long = json.dumps({'ev': 'rx.frame', 'cfo': 64, 'len': len(big) + 28, 'crc': 0, 'evm': [-40, -128], 'sa': w.SA, 'body': (big + b'abcd').hex()}, separators=(',', ':')); open(fake, 'w').write(f"""#!/bin/sh
echo "$DEVOURER_CHANNEL" > {d}/channel; echo 'x: entering RX loop' >&2
[ -n "$DEVOURER_ACK_RESPONDER" ] && exit 9
echo '{long}'; echo 'noise'; echo '{long[:900]}'; echo '{line(sa="0" * 12).decode()}'; echo '{{"ev":"rx.frame"}}'; echo '{line().decode()}'; sleep "$(cat {d}/wait)"
"""); os.chmod(fake, 0o755); put('wait', '1'); os.environ['DEVOURER_ACK_RESPONDER'] = '1'; o = wblink.options(['a', '--cable', 'x', '--rxdemo', fake]); R = w.receiver(o); G = []; R.start(lambda *a: G.append(a)); time.sleep(.4); alive = R.dead() is None; time.sleep(1.2)
ok('the receiver: right bytes only, its death is noticed', [g[0] for g in G] == [big, b'\1\2\3\4'] and R.bad == 2 and alive and R.dead() is not None); ok('levels for the log, once', R.levels() == {'level': [1, 59, 59]} and R.levels() == {}); ch = open(d + '/channel').read().strip(); put('wait', '60'); R = w.receiver(wblink.options(['b', '--cable', 'x', '--rxdemo', fake])); R.start(lambda *a: 1 / 0); time.sleep(.3); ok('an error behind it is noticed too', R.dead() is not None); t0 = time.monotonic(); R.stop(); ok('each end listens where the other one sends', (ch, open(d + '/channel').read().strip()) == ('149', '165')); ok('and it can be stopped', R.p.poll() is not None and time.monotonic() - t0 < 1)
import shutil; shutil.rmtree(d); print('FAILED' if bad else 'all ok'); sys.exit(bool(bad))
