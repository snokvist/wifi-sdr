#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""One end of a two-way radio link that looks like a network interface: an MT7922 or MT7921 sends any I/Q on one channel, a second adapter receives on another. Linux, as root.

    wblink.py a  --usb 2-1 --rxdemo .../rxdemo [--on-air] [--seconds 60]        the one end    (10.77.0.1, sends at 5825 MHz, hears 5745)
    wblink.py b  ...                                                            the other one  (10.77.0.2, the other way round)

It sends NOTHING on the air without --on-air. --cable HOST: the packets go through the network instead of the radio (with --card still through a card with its transmitter off; with
--drift KHZ the other end seems to be that far off, so that the frequency is followed and the card tuned as on the air; with --hear the receiver runs too).
The signal format is exchangeable: formats.py. Ends after --seconds, when the other end has been silent for --silence s (15 s more at the start), or with Ctrl-C; the transmitter goes off when this program
ends for whatever reason, and it is killed if its sending stands still for a second."""
import argparse, collections, fcntl, json, os, signal, socket, struct, subprocess, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import flows, follow, formats, senders
HEAD = struct.Struct('<BBH'); MAGIC = 0xB0; DATA, CTRL = 0, 1; now = time.monotonic; KEEP = .04          # head: magic + version, kind | end << 7, number


class Tun:
    def __init__(s, name, ip, peer, mtu):
        s.fd = os.open('/dev/net/tun', os.O_RDWR); fcntl.ioctl(s.fd, 0x400454ca, struct.pack('16sH22x', name.encode(), 0x1001))          # TUNSETIFF, IFF_TUN | IFF_NO_PI
        with open(f'/proc/sys/net/ipv6/conf/{name}/disable_ipv6', 'w') as f: f.write('1')          # (no router solicitations and the like over the radio)
        for c in (f'addr add {ip} peer {peer} dev {name}', f'link set {name} mtu {mtu} up'): subprocess.run(['ip', *c.split()], check=True)

    def read(s): return os.read(s.fd, 65536)

    def write(s, p):
        try: os.write(s.fd, p)
        except OSError: pass          # (not an IP packet, or the interface was taken down)


class Link:
    def __init__(s, o, fmt, sender, send_cable=None):
        o.mode = o.mode or (fmt.CAREFUL if getattr(sender, 'exact', False) else fmt.MODES[-1]); s.o, s.fmt, s.tx, s.cable = o, fmt, sender, send_cable; s.q = flows.Flows(wait=o.wait / 1e3); s.hear, s.follow = follow.Listener(), follow.Follower(0., o.lo * o.tx_mhz / 1e3); s.k = threading.Lock(); s.stop = threading.Event(); s.why = 'stopped'
        s.number = 0; s.n = collections.Counter(); s.last = None; s.heard = None; s.report = b''; s.waits = []; s.tun = s.receiver = None; s.said = b''; s.measured = False; s.tracks = o.on_air or o.drift is not None; s.t0 = now(); s.side = 'ab'.index(o.end)

    def limits(s, t):
        """the ends nobody asks for. Asked for by whoever sends, before every packet: no other thread has to be alive for them"""
        if t - s.t0 > s.o.seconds: s.end('the time is over')
        if t - (s.heard or s.t0 + 15) > s.o.silence: s.end('nothing heard from the other end')          # (15 s more for it to begin)
        if why := s.receiver and s.receiver.dead(): s.end(why)
        return s.stop.is_set()

    def end(s, why):
        if not s.stop.is_set(): s.why = why; s.stop.set()

    # ---- what comes in
    def packet(s, data, khz, quality):
        if len(data) < HEAD.size: return
        magic, kind, number = HEAD.unpack_from(data)
        if magic != MAGIC or kind >> 7 == s.side: s.n['foreign'] += 1; return          # (our own packets, off a wall)
        t = now()
        with s.k:
            if s.last is not None: d = (number - s.last) & 0xffff; s.n['lost'] += d - 1 if 0 < d < 5000 else 0          # (else the other end began anew)
            s.last = number; s.heard = t; s.n['in'] += 1
            if khz is not None: s.measured = True; s.hear.packet(khz / follow.UNIT, quality)
            if kind & 127 == CTRL:
                if (r := data[HEAD.size:]) != s.said: s.said = r; s.follow.report(r, t)          # (each is sent again and again; an old one says nothing about now)
                return
        s.n['in bytes'] += len(data) - HEAD.size
        if s.tun: s.tun.write(data[HEAD.size:])

    # ---- what goes out
    def outside(s):
        while not s.stop.is_set():
            p = s.tun.read(); s.q.put(p, now())

    def packets(s):
        """for the sender's stream: the next packet each time it has room; ends for a new tuning, a new start or the end"""
        sent = 0.
        while not s.limits(t := now()):
            signal.setitimer(signal.ITIMER_REAL, 1.)          # SIGALRM ends this program (its default) if we don't get here for a second
            with s.k:
                if s.tracks and s.follow.retune(): s.n['tuned'] += 1; return
                if s.tracks and s.follow.renew(t): s.n['begun anew'] += 1; return
                r = s.hear.report(t); s.report = r or s.report
            if r or t - sent >= KEEP: kind, data, mode = CTRL, s.report, s.fmt.MODES[0]
            else:
                x = s.q.get(now, max(.001, KEEP - (t - sent)))
                if x is None: continue
                kind, data, mode = DATA, x[1], s.o.mode; s.waits.append(now() - x[0]); s.n['out bytes'] += len(data)
            with s.k:
                if s.tracks and s.measured: t = now(); s.follow.packet(t); s.follow.tick(t)          # (nobody there yet, or a format that measures no frequency: nothing to look for)
                khz = s.follow.shift
            data = HEAD.pack(MAGIC, kind | s.side << 7, s.number) + data; iq = s.fmt.modulate(data, s.number, mode, khz); s.number = s.number + 1 & 0xffff; s.n['out'] += 1; sent = now()
            yield iq, s.fmt.seconds(len(data), mode)
            if s.cable: s.cable(data, khz + s.follow.lo)

    def watch(s):
        """a line a second; and if this can't go on, nothing does"""
        try: s._watch()
        except Exception as e: s.end(f'the log: {e!r}')

    def _watch(s):
        was = collections.Counter(); at = now(); f = open(s.o.log, 'w', buffering=1) if s.o.log else None
        while not s.stop.wait(.1):
            t = now()
            if t - at >= 1:
                with s.k: n = s.n.copy(); w, s.waits = sorted(s.waits), []; F = s.follow; x = dict(t=round(t - s.t0, 1), **{k: n[k] - was[k] for k in sorted(n) if n[k] != was[k]}, dropped=s.q.dropped - was['dropped'], shift=round(F.shift, 1), lo=round(F.lo, 1), heard=json.loads(s.report or '{}'))
                if w: x['wait ms'] = [round(1e3 * w[int(q * (len(w) - 1))], 1) for q in (.5, .99)]
                if hasattr(s.receiver, 'levels'): x.update(s.receiver.levels())
                was = n; was['dropped'] = s.q.dropped; at = t
                if f: f.write(json.dumps(x) + '\n')
                if s.o.verbose: print(json.dumps(x), flush=True)

    def run(s):
        T = [threading.Thread(target=s.watch, daemon=True)] + ([threading.Thread(target=s.outside, daemon=True)] if s.tun else []); [t.start() for t in T]; again = 0; results = []
        try:
            while not s.limits(now()):
                b = now(); r = s.tx.stream(s.packets(), s.follow.lo); results.append(r); again = 0 if now() - b > 5 else again + (r['end'] != 1)
                if r.get('errno') or r['end'] not in (1, 4, 6, 7): s.end(f'the card stopped: {r}')
                elif r['end'] != 1 and again > 5: s.end(f'the card stops again and again: {r}')
        finally: signal.setitimer(signal.ITIMER_REAL, 0); s.end('an error')
        return results


def options(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); A = ap.add_argument
    A('end', choices='ab'); A('--on-air', action='store_true', help='TRANSMIT'); A('--seconds', type=float, default=60); A('--silence', type=float, default=5, help='end after so many s without the other end'); A('--format', default='wifi5', choices=formats.FORMATS)
    A('--mode', help='modulation of the data (default: the fastest; from an MT7921 the format\'s CAREFUL one)'); A('--tx-mhz', type=int); A('--rx-mhz', type=int); A('--gain', type=int, help='strength 0 to 80, 0.12 dB each; default: MT7922 0, MT7921 80'); A('--lo', type=float, default=0, help='ppm this card needs, from the last run')
    A('--usb', default='2-1', help="the receiver's bus-port"); A('--rxdemo', default='rxdemo'); A('--cable', metavar='HOST', help='the packets through the network, not the radio'); A('--port', type=int, default=5290); A('--card', action='store_true', help='with --cable: a card as well, transmitter off')
    A('--lose', type=float, default=0, help='with --cable: lose this share'); A('--drift', type=float, help='with --cable: kHz the other end seems to be off'); A('--hear', action='store_true', help='with --cable: run the receiver as well'); A('--name', default='wblink0'); A('--mtu', type=int, default=1500); A('--wait', type=float, default=30, help='drop what has waited so many ms'); A('--log'); A('--verbose', action='store_true')
    o = ap.parse_args(argv); a = o.end == 'a'; o.tx_mhz = o.tx_mhz or (5825 if a else 5745); o.rx_mhz = o.rx_mhz or (5745 if a else 5825); F = formats.FORMATS[o.format]
    if o.on_air and (o.cable or o.lose or o.drift is not None or o.hear or o.card): ap.error('--on-air or --cable and its options, not both')
    if not abs(o.lo) <= 15 or o.tx_mhz == o.rx_mhz: ap.error('lo: 15 ppm at most; and two channels')
    if not (o.on_air or o.cable): ap.error('--on-air to transmit, or --cable HOST')
    if o.mode not in (None, *F.MODES) or not 576 <= o.mtu <= F.MAX - HEAD.size or not 0 < o.seconds <= 3600: ap.error(f'mode {F.MODES}, mtu 576 to {F.MAX - HEAD.size}, seconds up to 3600')
    return o


def main():
    o = options(); sys.setswitchinterval(.0005); signal.signal(signal.SIGALRM, signal.SIG_DFL); signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGALRM}); tx = senders.Clock()
    if o.on_air or o.card: tx = senders.Card(o.tx_mhz, 0, o.on_air); tx.gain = o.gain if o.gain is not None else 80 if tx.slow else 0
    fmt = formats.FORMATS[o.format](tx.rate, tx.exact); tx.fmt_rate = fmt.rate; receiver = send = None
    if o.cable:
        import random
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); u.bind(('', o.port)); to = (socket.gethostbyname(o.cable), o.port)
        def send(d, at):
            try: random.random() >= o.lose and u.sendto(struct.pack('<f', at) + d, to)
            except OSError: pass          # (the other end isn't there yet)
    L = Link(o, fmt, tx, send)
    for g in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP): signal.signal(g, lambda *_: L.end('asked to'))
    L.tun = Tun(o.name, *(('10.77.0.1', '10.77.0.2') if o.end == 'a' else ('10.77.0.2', '10.77.0.1')), o.mtu)
    if o.cable:
        def hear():
            while True:
                try: d, who = u.recvfrom(4096)
                except OSError: continue
                if who[0] != to[0] or len(d) < 4: continue
                khz = None if o.drift is None else struct.unpack('<f', d[:4])[0] + o.drift
                if khz is None or abs(khz) < 78: L.packet(d[4:], khz, None if khz is None else -40)
        threading.Thread(target=hear, daemon=True).start()
    if o.on_air or o.hear: L.receiver = receiver = fmt.receiver(o); receiver.start(L.packet)
    L.t0 = now()
    print(f'wblink {o.end}: {o.name} up, {"ON AIR" if o.on_air else "cable"}, {o.format} {o.mode}, {fmt.rate / 1e6:.3f} MS/s', flush=True)
    try: res = L.run()
    finally: receiver and receiver.stop()
    F = L.follow; print(json.dumps(dict(end=L.why, seconds=round(now() - L.t0, 1), **L.n, dropped=L.q.dropped, damaged=receiver.bad if receiver else 0, lo_ppm=None if F.cold is None else round(F.cold / o.tx_mhz * 1e3, 2), streams=res[-5:])), flush=True)
    os._exit(0 if L.why in ('the time is over', 'asked to') else 1)          # (a thread may still wait in read())


if __name__ == '__main__': main()
