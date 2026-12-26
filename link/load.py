#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Load for the link and what arrives of it.   load.py serve [IP]   |   load.py send IP [--mbit 4] [--secs 10] [--size 1400]   (UDP, port 5291; the times are one-way less the smallest one, ms)"""
import argparse, json, socket, struct, sys, time
H = struct.Struct('<4sIId')


def serve(ip):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 21); s.bind((ip, 5291)); runs = {}
    while True:
        d, who = s.recvfrom(4096); t = time.monotonic()
        if len(d) < H.size: continue
        kind, run, k, at = H.unpack_from(d)
        if kind == b'LOAD': runs.setdefault(run, []).append((k, t - at, t, len(d)))
        elif kind == b'DONE' and (r := runs.get(run)) is not None:
            m = min(x[1] for x in r); w = sorted(x[1] - m for x in r); q = lambda p: round(1e3 * w[int(p * (len(w) - 1))], 1); order = sum(a[0] > b[0] for a, b in zip(r, r[1:]))
            s.sendto(json.dumps(dict(run=run, got=len({x[0] for x in r}), twice=len(r) - len({x[0] for x in r}), out_of_order=order, mbit=round(sum(x[3] for x in r) * 8e-6 / max(r[-1][2] - r[0][2], 1e-3), 2), later_ms=dict(median=q(.5), p99=q(.99), most=q(1)))).encode(), who)


def send(o):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(.3); run = time.time_ns() & 0xffffffff; n = int(o.mbit * 1e6 * o.secs / 8 / o.size); t0 = time.monotonic() + .01
    for k in range(n):
        while (w := t0 + k * o.secs / n - time.monotonic()) > 0: time.sleep(w)
        s.sendto(H.pack(b'LOAD', run, k, time.monotonic()).ljust(o.size, b'\x5a'), (o.ip, 5291))
    time.sleep(.3)
    for _ in range(15):
        s.sendto(H.pack(b'DONE', run, 0, 0.), (o.ip, 5291))
        try: r = json.loads(s.recv(4096))
        except (TimeoutError, ConnectionRefusedError): continue
        if r['run'] == run: r['sent'] = n; r['lost %'] = round(100 * (1 - r['got'] / n), 2); del r['run']; return print(json.dumps(r), flush=True)
    sys.exit('no answer')


if __name__ == '__main__':
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); a.add_argument('what', choices=('serve', 'send')); a.add_argument('ip', nargs='?', default=''); a.add_argument('--mbit', type=float, default=4); a.add_argument('--secs', type=float, default=10); a.add_argument('--size', type=int, default=1400)
    o = a.parse_args(); serve(o.ip) if o.what == 'serve' else send(o)
