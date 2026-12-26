# SPDX-License-Identifier: GPL-2.0-only
"""The packets that wait for the radio: a queue for each flow (64 at most, by a sum over what tells them apart; else ever new flows would starve the others), by turns, those with little to
send first (as Linux's fq_codel). A packet that has waited too long is dropped:
a full link then loses packets instead of making all of them late. Within a flow the order stays."""
import collections, threading, zlib


def flow_of(p):
    """what tells flows apart in an IPv4 or IPv6 packet: protocol, addresses, ports"""
    if len(p) >= 20 and p[0] >> 4 == 4:
        h = (p[0] & 15) * 4; whole = not (p[6] & 0x3f or p[7])          # a fragment has no ports, or can't be told by them
        return p[9:10] + p[12:20] + (p[h:h + 4] if whole and p[9] in (6, 17) else b'')
    if len(p) >= 40 and p[0] >> 4 == 6: return p[6:7] + p[8:40] + (p[40:44] if p[6] in (6, 17) else b'')
    return b''


class Flows:
    def __init__(s, wait=.03, room=1 << 18, quantum=1504):
        s.wait, s.room, s.quantum = wait, room, quantum; s.q = {}; s.new = collections.deque(); s.old = collections.deque(); s.bytes = 0; s.dropped = 0; s.c = threading.Condition()

    def __len__(s): return sum(len(f[1]) for f in s.q.values())

    def put(s, p, now, key=None):
        with s.c:
            k = zlib.crc32(flow_of(p)) % 64 if key is None else key; f = s.q.get(k)
            if f is None: f = s.q[k] = [s.quantum, collections.deque(), 0]; s.new.append(k)
            f[1].append((now, p)); s._count(f, len(p))
            while s.bytes > s.room: g = max(s.q.values(), key=lambda f: f[2]); s._count(g, -len(g[1].popleft()[1])); s.dropped += 1
            s.c.notify()

    def _count(s, f, n): f[2] += n; s.bytes += n

    def _take(s, now):
        while s.new or s.old:
            r = s.new or s.old; k = r[0]; f = s.q[k]
            if f[0] <= 0: f[0] += s.quantum; r.popleft(); s.old.append(k); continue
            while f[1] and now - f[1][0][0] > s.wait: s._count(f, -len(f[1].popleft()[1])); s.dropped += 1
            if not f[1]:
                r.popleft()
                if r is s.new and s.old: s.old.append(k)          # (else a flow of single packets would always be a new one, and the others starve)
                else: del s.q[k]
                continue
            t, p = f[1].popleft(); f[0] -= len(p); s._count(f, -len(p)); return t, p
        return None

    def get(s, clock, timeout):
        """(time it came, packet), or None after TIMEOUT s"""
        with s.c:
            r = s._take(clock())
            if r is None: s.c.wait(timeout); r = s._take(clock())
            return r
