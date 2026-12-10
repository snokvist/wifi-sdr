#!/usr/bin/env python3
"""Compose a --vid-bin field for wsdr_txprobe fwvid (txvid8822b.S run list + byte buffers in DMEM, then IMEM).
Lines are lists of segments; a segment is ('c', n, step) (const run) or ('p', bytes) (pixel run).
Identical pixel segments share one copy. Run word: [31:23] n, [22] pixel, [15:0] step | [21:0] address."""
import struct, numpy as np

RUNS = 0x1440
DMEM_END = 0xc000   # DMEM holds data below 0xC000 only (fb.verify read-back, 2026-12-10)
IMEM0, IMEM_END = 0x1000, 0x7000

class Field:
    def __init__(self):
        self.lines = []
    def add(self, segs):
        self.lines.append(segs)
    def build(self, path):
        nruns = sum(len(l) for l in self.lines)
        fb0 = (RUNS + 4 * nruns + 0x3f) & ~0x3f
        dbuf, ibuf, index, runs = bytearray(), bytearray(), {}, []
        for segs in self.lines:
            for s in segs:
                if s[0] == 'c':
                    n, st = s[1], int(s[2])
                    assert 1 <= n < 512 and -128 < st < 128
                    runs.append((n << 23) | (st & 0xffff))
                else:
                    b = bytes(np.asarray(s[1], np.int8).tobytes())
                    assert 1 <= len(b) < 512
                    if b not in index:
                        if fb0 + len(dbuf) + len(b) <= DMEM_END:
                            index[b] = 0x200000 + fb0 + len(dbuf); dbuf += b
                        else:
                            assert IMEM0 + len(ibuf) + len(b) <= IMEM_END, 'out of memory'
                            index[b] = IMEM0 + len(ibuf); ibuf += b
                    runs.append((len(b) << 23) | (1 << 22) | index[b])
        with open(path, 'wb') as f:
            f.write(struct.pack('<6I', 0x42444956, len(runs), len(self.lines), fb0, len(dbuf), len(ibuf)))
            f.write(struct.pack(f'<{len(runs)}I', *runs))
            f.write(dbuf); f.write(ibuf)
        return dict(runs=len(runs), lines=len(self.lines), dmem=len(dbuf), imem=len(ibuf),
                    samples=sum(s[1] if s[0] == 'c' else len(s[1]) for l in self.lines for s in l))
