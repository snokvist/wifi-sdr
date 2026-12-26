#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the DPLAY command of firmware/sdr_fw.S, and STREAM with its gain changes, on the PC before it goes to the card: the assembled code, instruction by
instruction, against a model of the host's feeder. Any load or store outside the memory DPLAY may use is an error (one such
load hung the card until a cold boot, 2026-12-18), and so is a sample that is lost, repeated or stale.
  tools/fw_emu.py [--chip mt7961] [--cross PREFIX]        exit 0: all cases pass
Cycle costs are rough (1 per instruction, a store on a bus waits for the one before): this checks logic, the timing only roughly."""
import argparse, multiprocessing, os, random, re, subprocess, sys, tempfile
from pathlib import Path
ap = argparse.ArgumentParser(); here = Path(__file__).resolve().parent.parent
ap.add_argument('--cross', default=str(here / '.toolchain/nds32/bin/nds32le-elf-')); ap.add_argument('--chip', choices=('mt7922', 'mt7961'), default='mt7922'); a = ap.parse_args()
src = here / 'firmware/sdr_fw.S'
text = re.sub(r'\.ifdef MT7961\n(.*?)\.else\n(.*?)\.endif\n', lambda m: m[1 if a.chip == 'mt7961' else 2], src.read_text(), flags=re.S)
equ = {k: int(v, 0) for k, v in re.findall(r'^\.equ (\w+), (0x[0-9a-fA-F]+|\d+)\b', text, re.M)}
with tempfile.TemporaryDirectory() as d:
    run = lambda *c: subprocess.run([a.cross + c[0], *map(str, c[1:])], check=True, capture_output=True, text=True).stdout
    run('as', '-EL', '-march=v3', '-mreduced-regs', '-mno-all-relax', '--defsym', a.chip.upper() + '=1', '-o', d + '/p.o', src)
    run('ld', '--no-relax', '-Ttext', '0x91b000', '-e', '_start', '-o', d + '/p.elf', d + '/p.o')
    dis = run('objdump', '-d', '--no-show-raw-insn', d + '/p.elf')
sym = {n: int(x, 16) for x, n in re.findall(r'^([0-9a-f]+) <(\w+)>:', dis, re.M)}
M32 = 0xffffffff; sg = lambda v: v - (1 << 32) if v & 0x80000000 else v
prog = {}; order = []
for x, op, args in re.findall(r'^[ \t]*([0-9a-f]+):[ \t]+(\S+)[ \t]*(.*)$', dis, re.M):
    args = re.sub(r'<.*?>', '', args).strip(); t = []
    for p in (re.findall(r'\[[^\]]*\]|[^,\s]+', args)):
        if p[0] == '[':
            q = re.match(r'\[\$(\w+)(?:\s*\+\s*#(-?(?:0x)?[0-9a-f]+))?\]', p); t += [q[1], int(q[2] or '0', 0)] if q else [p]
        elif p[0] == '$': t.append(p[1:])
        elif p[0] == '#': t.append(int(p[1:], 0))
        else:
            try: t.append(int(p, 16))
            except ValueError: t.append(p)
    prog[int(x, 16)] = (op, t); order.append(int(x, 16))
nxt = dict(zip(order, order[1:]))
code = [x for x in order if x >= sym['dplay']][:-1]      # DPLAY and its end are last in the program
assert all(nxt[x] - x in (2, 4) for x in code), 'the disassembly has a gap: an instruction was not parsed'
assert sum(prog[x][0] in ('jr', 'ret', 'jral', 'jr5', 'ret5', 'jral5') for x in code) == 2, 'a jump through a register that is not in the source: the assembler makes them for far branches, with $r15'
OPS = equ['MAILBOX'] + equ['MB_OPS']; MB, DAC, R0, WORDS = equ['MAILBOX'], equ['MAILBOX'] + equ['MB_DAC'], equ['RING_D'], (equ['RING_D_END'] - equ['RING_D']) // 4
DC, TIMER, REGS = equ['TONE_DC'], equ['TIMER'], {equ[k] for k in ('TONE_DC', 'TONE_CTL', 'TONE_EN0', 'TONE_EN1', 'RST_CTRL')} | {equ['TX_ARM'], equ['TX_ARM'] + 8}
TAG = 0x4000; PULSE = [(equ['RST_CTRL'], 0x38048), (equ['RST_CTRL'], 0)]
ARM = equ['TX_ARM'], equ['TX_ARM_ON']
class Bad(Exception): pass
def play(src, count, rate, maxus=100000, loop=False, feed=None, stop_at=None, rearm=0, endless=False, cyc0=1000, off=None, cost=22, stall=None, arm=0, still=False):
    """stall: (sample, cycles) the processor stands still after that sample. feed: words the host delivers (default all). stop_at: cycle at which the host stops.
    endless: as the driver's transmit stream (maxus: how late it may be). cyc0: the cycle counter at the start. Returns end, played, output."""
    arms = []; issued = []; busy = 0; mem = {DAC: rearm, DAC + 84: arm, DAC + 8: M32 & -1024, DAC + 12: M32 & -2, DAC + 16: round(128e6 * 256 / rate), DAC + 20: count, DAC + 24: maxus,
           DAC + 44: 0 if loop else TAG, DAC + 48: 0, DAC + 40: 0, DAC + 28: 4096 * endless, DAC + 52: 16 * round(128e6 * 256 / rate) * endless, MB + equ['MB_DONE']: 7}
    off = off or PULSE
    for i, (x, v) in enumerate((*off, (0, 0))): mem.update({OPS + 20 * i: x, OPS + 20 * i + 4: M32, OPS + 20 * i + 8: v})
    done = []; when = []; mine = {x for x, _ in off}
    for i in range(WORDS): mem[R0 + 4 * i] = random.getrandbits(32) & ~TAG | (TAG if random.random() < 0.5 else 0)   # a former run's words
    r = {f'r{i}': random.getrandbits(32) for i in (*range(11), 15)}; r.update(fp=MB, lp=0, gp=0, sp=0)
    avail = len(src) if feed is None else feed; wr = 0; out = []; cyc = cyc0; stopped = False; pc = sym['dplay']; steps = 0; period = mem[DAC + 16] / 256
    def host():
        nonlocal wr, stopped
        if stop_at is not None and cyc >= stop_at and not stopped:
            stopped = True
            if loop:
                for i in range(2048): mem[R0 + 4 * i] = TAG | 0x0ffe0c00
        while not stopped and wr < avail:
            k = min(2048, avail - wr); pad = (k + 31) // 32 * 32
            if wr - mem[DAC + 48] + pad > WORDS: break
            t = TAG if wr // WORDS % 2 else 0
            for i in range(pad): mem[R0 + 4 * ((wr + i) % WORDS)] = (src[wr + i] if i < k else 0) & ~TAG | t
            wr += k
    def load(ad):
        if ad == TIMER: return int(cyc) // 128
        if not (ad & 3) and (MB <= ad < MB + 0x400 or 0x02043100 <= ad < 0x02043160 or R0 <= ad < R0 + 4 * WORDS or mem[DAC + 40] and ad in mine): return mem.get(ad, 0)
        raise Bad(f'load from {ad:08x} at {pc:x}')
    def store(ad, v):
        nonlocal cyc, busy
        if mem[DAC + 40] and ad in mine: done.append((ad, v)); when.append(cyc); mem[ad] = v; return      # the host's list, after the end
        if ad >= 0x03000000 or MB <= ad < MB + 0x400:                    # a store on a bus waits for the last one there, the program doesn't
            cyc = max(cyc, busy); busy = cyc + (6 if ad < 0x03000000 else cost)
        if ad == DC:
            out.append(v); issued.append(cyc)
            if stall and len(out) == stall[0]: cyc += stall[1]
        if equ['TX_ARM'] <= ad <= equ['TX_ARM'] + 8: arms.append((ad - equ['TX_ARM'], v))
        if not (ad & 3) and (ad in REGS or MB <= ad < MB + 0x400 or 0x02043100 <= ad < 0x02043160): mem[ad] = v; return
        raise Bad(f'store to {ad:08x} at {pc:x}')
    host()
    while pc != sym['wait_cmd']:
        steps += 1; cyc += 1
        if steps > 200 * count + 200000 and not loop or steps > 60000000: raise Bad('does not end')
        if steps % 4096 == 0: host()
        op, t = prog[pc]; to = nxt.get(pc)                  # (none after the program's last jump)
        if op in ('movi', 'movi55'): r[t[0]] = t[1] & M32
        elif op == 'mov55': r[t[0]] = r[t[1]]
        elif op == 'sethi': r[t[0]] = t[1] << 12 & M32
        elif op == 'ori': r[t[0]] = r[t[1]] | t[2]
        elif op == 'andi': r[t[0]] = r[t[1]] & t[2]
        elif op == 'bitc': r[t[0]] = r[t[1]] & ~r[t[2]] & M32
        elif op == 'bitci': r[t[0]] = r[t[1]] & ~t[2] & M32
        elif op == 'addi': r[t[0]] = r[t[1]] + t[2] & M32
        elif op == 'add': r[t[0]] = r[t[1]] + r[t[2]] & M32
        elif op == 'sub': r[t[0]] = r[t[1]] - r[t[2]] & M32
        elif op == 'or': r[t[0]] = r[t[1]] | r[t[2]]
        elif op == 'xor': r[t[0]] = r[t[1]] ^ r[t[2]]
        elif op == 'slli': r[t[0]] = r[t[1]] << t[2] & M32
        elif op == 'slt': r[t[0]] = int(r[t[1]] < r[t[2]])
        elif op == 'slti': r[t[0]] = int(r[t[1]] < (t[2] & M32))
        elif op == 'lwi': r[t[0]] = load(r[t[1]] + t[2] & M32)
        elif op == 'lwi.bi': r[t[0]] = load(r[t[1]]); r[t[1]] = r[t[1]] + t[3] & M32
        elif op == 'swi': store(r[t[1]] + t[2] & M32, r[t[0]])
        elif op == 'mfsr': r[t[0]] = {'pfmc0': 1234 if still else int(cyc) & M32, 'msc_cfg': 4}[t[1].lower()]
        elif op in ('mtsr', 'isb', 'dsb'): pass
        elif op == 'j': to = t[0]
        elif op in ('jr', 'ret'):
            to = r[t[0]]; row = [x for x in (sym['dp_store0'], sym['dp_store1']) if x - 4 * equ['DP_NOPS'] <= to <= x]
            row0 = sym['op_store']; row0 = row0 - 28 <= to <= row0 and all(prog[x][0] == 'nop' for x in range(to, sym['op_store'], 4))          # the arm word's row
            if to & 3 or not row0 and (not row or r['fp'] != row[0]): raise Bad(f'jump to {to:x}, not into the row of nops')
        elif op in ('nop', 'nop16'): pass
        elif op == 'srli': r[t[0]] = r[t[1]] >> t[2]
        elif op == 'sub_slli': r[t[0]] = r[t[1]] - (r[t[2]] << t[3]) & M32
        elif op == 'subri': r[t[0]] = t[2] - r[t[1]] & M32
        elif op == 'min': r[t[0]] = min(r[t[1]], r[t[2]], key=sg)
        elif op == 'slts': r[t[0]] = int(sg(r[t[1]]) < sg(r[t[2]]))
        elif op == 'sltsi': r[t[0]] = int(sg(r[t[1]]) < t[2])
        elif op == 'bgtz': to = t[1] if sg(r[t[0]]) > 0 else to
        elif op == 'blez': to = t[1] if sg(r[t[0]]) <= 0 else to
        elif op == 'beqz': to = t[1] if r[t[0]] == 0 else to
        elif op == 'bnez': to = t[1] if r[t[0]] else to
        elif op == 'bltz': to = t[1] if r[t[0]] & 0x80000000 else to
        elif op in ('beq', 'bne'): to = t[2] if (r[t[0]] == r[t[1]]) == (op == 'beq') else to
        else: raise Bad(f'instruction {op} at {pc:x} not modelled')
        if op in ('bgtz', 'beqz', 'j') and pc - 32 < to < pc and sg(r['r1']) > 256 * 64: cyc += (sg(r['r1']) >> 8) - 60          # don't spin through long waits
        pc = to
    if mem[MB + equ['MB_DONE']] != 8: raise Bad('MB_DONE not raised once')
    if done != list(off): raise Bad(f'the list that switches TX off: {len(done)} of {len(off)} writes, or others')
    if min(when[-1] - when[-2], cyc - when[-1]) < 8000: raise Bad('RST_CTRL pulse too short')
    if out[-1] != 0x0ffe0c00: raise Bad('the null was not written last')
    n = (len(out) - 1) // 4096 // rearm if rearm else 0                # whole groups of blocks; the last may be cut short
    if arms[:] != [(0, 0x01010101), (8, 0x01010101), (0, 0x111f1f01), (8, 0x111f1f00)] * (len(arms) // 4) or abs(len(arms) // 4 - n) > 1: raise Bad(f'{len(arms)} re-arm writes, {n} re-arms expected')
    global spread, last, place
    place = int(issued[min(100, len(issued) - 1)]) % 8, *[int(w) % 8 for x, w in zip(done, when) if x == ARM]
    d = [x - (issued[0] + k * period) for k, x in enumerate(issued[:-1])]; m = sorted(d)[len(d) // 2] if d else 0; spread = (min(d, default=0) - m, max(d, default=0) - m); last = mem[DAC + 60], mem[DAC + 64] / 256
    return mem[DAC + 40], mem[DAC + 32], out[:-1], mem[DAC + 76], cyc
# STREAM, from the command to its end: the gain words that come while it runs
CSD = 0x83000000; GOFF = (0xc4, 0x108, 0x150, 0xd0); GMASK = (0x00f7f703, 0x3f000000, 0x8070f000, 0x0f000000)
def gain_word(n, lna, lpf, dig): return 0x47000000 | (n & 15) << 20 | (dig & 63) << 8 | lpf << 4 | lna
def gain_writes(regs, lna, lpf, dig):
    """What the driver's sdr_gain_force() writes, with the digital gain inverted and then as wanted"""
    w = []
    for d in (~dig, dig):
        v = (3 | lna << 8 | lpf << 12 | lna << 16 | lpf << 20, (d & 63) << 24, 0x80000000 | lna << 20, 0)
        for c in (0, 1):
            for k in (1, 2, 3, 0):
                x = CSD + (c << 16) + GOFF[k]; regs[x] = regs[x] & ~GMASK[k] | v[k]; w.append((x, regs[x]))
    return w
def stream(mwords, words, limit=0, guard=750, cost=60, dma_us=22, pause=None):
    """mwords: ring words a us. words: (us, value) the host puts into STOPREG. cost: cycles of a PHY load. pause: (us, us) the processor stands still.
    Returns the packets (seq, gaps, epoch, gain at, gain word, ring address, us of the kick), the PHY stores with the unit each came at, and the results."""
    SV, TX0, GRANT, CR0, CR9 = (equ[k] for k in ('SVARS', 'DMA_TX0', 'ICAP_GRANT', 'ICAP_CR0', 'ICAP_CR9')); STOP = equ['STOPREG']
    rng = random.Random(5); regs = {CSD + (c << 16) + o: rng.getrandbits(32) for c in (0, 1) for o in GOFF}
    mem = {MB + equ['MB_LIMIT']: limit, MB + equ['MB_GUARD']: guard, MB + equ['MB_NONCE']: 77, MB + equ['MB_HOOKS']: 0, MB + equ['MB_DONE']: 7, GRANT: 0, CR0: 0x401,
           equ['DMA_GLO_CFG']: 0x40000070, equ['DMA_ERR']: 0, TX0 + 12: 0}
    for i in range(24): mem[SV + 4 * i] = rng.getrandbits(32)          # left over from before
    r = {f'r{i}': rng.getrandbits(32) for i in (*range(11), 15)}; r.update(fp=MB, lp=0, gp=0, sp=0)
    cyc = 1000; busy = 0; t0 = None; cpu = 0; finish = 0; packets = []; writes = []; pc = sym['stream']; steps = 0; words = sorted(words); was = 0
    unit = lambda: int((cyc - t0) / 128 * mwords)
    ring = {'DMA_TX0', 'DMA_GLO_CFG', 'DMA_RST_IDX', 'DMA_INT_MASK'}; dma = {equ[k] for k in ring} | {TX0 + 4, TX0 + 8}
    def load(ad):
        nonlocal cyc
        if ad & 3: raise Bad(f'load from {ad:08x} at {pc:x}')
        if ad == TIMER: return int(cyc) // 128
        if ad == CR9: return unit() & 0xffff if t0 is not None else 0x4321
        if ad == STOP: return max((w for w in words if w[0] * 128 <= cyc - 1000), default=(0, 0))[1]
        if ad == TX0 + 12: return (cpu - (cyc < finish)) % equ['DCOUNT']
        if ad in regs: cyc += cost; return regs[ad]
        if ad in (GRANT, CR0, equ['DMA_ERR']) or ad in dma or equ['DRING'] <= ad < equ['DRING'] + 0x200 or SV <= ad < SV + 96 or MB <= ad < MB + 0x400 and not mem[GRANT] >> 24 & 15: return mem.get(ad, 0)
        raise Bad(f'load from {ad:08x} at {pc:x}' + ' (SYSRAM is gone)' * (MB <= ad < MB + 0x400))
    def store(ad, v):
        nonlocal cyc, busy, t0, cpu, finish
        if ad & 3: raise Bad(f'store to {ad:08x} at {pc:x}')
        if ad in regs: cyc = max(cyc, busy); busy = cyc + 22; regs[ad] = v; writes.append((ad, v, mem[SV + 44] * 2048 + unit())); return      # (SVARS +44: the epoch's first packet)
        if ad == CR0 and v == 0x24f3: t0 = cyc
        if ad == TX0 + 8 and t0 is not None:
            d = equ['DRING'] + 16 * cpu; h = mem[d]; cpu = v; finish = cyc + dma_us * 128
            packets.append((mem[h + 36], mem[h + 8], mem[h + 12], mem[h + 16], mem[h + 20], mem[d + 8], (cyc - 1000) / 128, mem[h + 40]))
        if ad in (GRANT, CR0) or ad in dma or equ['DRING'] <= ad < equ['DRING'] + 0x200 or SV <= ad < SV + 96 or MB <= ad < MB + 0x400 and not mem[GRANT] >> 24 & 15: mem[ad] = v; return
        raise Bad(f'store to {ad:08x} at {pc:x}' + ' (SYSRAM is gone)' * (MB <= ad < MB + 0x400))
    while pc != sym['wait_cmd']:
        steps += 1; cyc += 1
        if pause and not was and cyc - 1000 >= pause[0] * 128: was = 1; cyc += pause[1] * 128
        if steps > 3000000: raise Bad('does not end')
        op, t = prog[pc]; to = nxt.get(pc)
        if op in ('movi', 'movi55'): r[t[0]] = t[1] & M32
        elif op == 'mov55': r[t[0]] = r[t[1]]
        elif op == 'sethi': r[t[0]] = t[1] << 12 & M32
        elif op == 'ori': r[t[0]] = r[t[1]] | t[2]
        elif op == 'xori': r[t[0]] = r[t[1]] ^ t[2]
        elif op == 'andi': r[t[0]] = r[t[1]] & t[2]
        elif op == 'and': r[t[0]] = r[t[1]] & r[t[2]]
        elif op == 'or': r[t[0]] = r[t[1]] | r[t[2]]
        elif op == 'bitc': r[t[0]] = r[t[1]] & ~r[t[2]] & M32
        elif op == 'bitci': r[t[0]] = r[t[1]] & ~t[2] & M32
        elif op == 'bclr': r[t[0]] = r[t[1]] & ~(1 << t[2]) & M32
        elif op == 'addi': r[t[0]] = r[t[1]] + t[2] & M32
        elif op == 'add': r[t[0]] = r[t[1]] + r[t[2]] & M32
        elif op == 'sub': r[t[0]] = r[t[1]] - r[t[2]] & M32
        elif op == 'slli': r[t[0]] = r[t[1]] << t[2] & M32
        elif op == 'srli': r[t[0]] = r[t[1]] >> t[2]
        elif op == 'slt': r[t[0]] = int(r[t[1]] < r[t[2]])
        elif op in ('zeh', 'zeh33'): r[t[0]] = r[t[1]] & 0xffff
        elif op == 'lwi': r[t[0]] = load(r[t[1]] + t[2] & M32)
        elif op == 'swi': store(r[t[1]] + t[2] & M32, r[t[0]])
        elif op == 'swi.bi': store(r[t[1]], r[t[0]]); r[t[1]] = r[t[1]] + t[3] & M32
        elif op == 'dsb': pass
        elif op == 'j': to = t[0]
        elif op == 'beqz': to = t[1] if r[t[0]] == 0 else to
        elif op == 'bnez': to = t[1] if r[t[0]] else to
        elif op in ('beq', 'bne'): to = t[2] if (r[t[0]] == r[t[1]]) == (op == 'beq') else to
        else: raise Bad(f'instruction {op} at {pc:x} not modelled')
        pc = to
    if mem[MB + equ['MB_DONE']] != 8 or mem[GRANT] >> 24 & 15: raise Bad('MB_DONE not raised once, or the grant is still held')
    return packets, writes, [mem[MB + equ['MB_RESULT'] + 4 * i] for i in range(8)], regs
STOPW = equ['STOPMAGIC']; SCASES = []
def scase(name, *a, gaps=0, **kw): SCASES.append((name, a, gaps, kw))
def scheck(i):
    name, (mwords, gains, stop), gaps, kw = SCASES[i]
    try:
        p, w, res, regs = stream(mwords, [*gains, (stop, STOPW)], **kw); err = []
        rng = random.Random(5); model = {CSD + (c << 16) + o: rng.getrandbits(32) for c in (0, 1) for o in GOFF}; want = []; used = 0; blocks = []
        for us, g in sorted(gains):
            if g >> 24 == 0x47 and g != used: used = g; blocks.append((us, g)); want += gain_writes(model, g & 7, g >> 4 & 15, g >> 8 & 63)
        if [x[:2] for x in w] != want: err.append(f'{len(w)} PHY stores, {len(want)} expected, or others')
        if [x[0] for x in p] != list(range(len(p))) or any(x[7] != 77 for x in p) or res[0] != len(p): err.append('sequence')
        if any(x[5] != equ['RING_MCU'] + (x[0] - x[2]) % 32 * 8192 for x in p): err.append('ring address')
        if res[1] != gaps or res[4] != 1: err.append(f'{res[1]} gaps, end {res[4]}')
        longest = at = 0
        for k, (us, g) in enumerate(blocks):
            last = w[16 * k + 15][2] if len(w) >= 16 * k + 16 else 0; first = next((x for x in p[at:] if x[4] == g), None)      # (a word can come again, but not at once)
            if not first: err.append('no packet tells the change'); continue
            longest = max(longest, first[6] - us); at = first[0]
            if not (last <= first[3] <= last + 2 * mwords and first[3] >= first[0] * 2048): err.append(f'the change ends at unit {last}, told is {first[3]}, in packet {first[0]}')
            nx = blocks[k + 1][1] if k + 1 < len(blocks) else None
            if any(x[4] != g or x[3] != first[3] for x in p[first[0]:next((y[0] for y in p[at:] if y[4] == nx), len(p))]): err.append('told differently later')
        if any(x[4] or x[3] for x in p[:next((x[0] for x in p if blocks and x[4] == blocks[0][1]), len(p))]): err.append('a change is told before the first one')
        took = max((w[16 * k + 15][2] - w[16 * k][2] for k in range(len(w) // 16)), default=0) / mwords
        return not err, f'{"FAIL" if err else "ok  "} stream, {name}: {len(p)} packets, {len(blocks)} gains, {took:.0f} us of writes, told after at most {longest:.0f} us, longest between polls {res[3]} us' + ''.join('; ' + e for e in err)
    except Bad as e: return False, f'FAIL stream, {name}: {e}'
random.seed(4); G = lambda n, us: (us, gain_word(n, *random.choice([(a, b, c) for a in range(6) for b in range(10) for c in (-32, -1, 0, 7, 31)])))
scase('40 MS/s, no gain word', 40, [], 5000)
scase('40 MS/s, 60 gains', 40, [G(n, 300 + 250 * n) for n in range(60)], 16000)
scase('two chains at 40 MS/s, 60 gains', 80, [G(n, 300 + 250 * n) for n in range(60)], 16000, guard=375, dma_us=22)
scase('two chains, a slow PHY bus', 80, [G(n, 300 + 250 * n) for n in range(30)], 9000, guard=375, dma_us=22, cost=200)
scase('the same gain again, with another number', 40, [(500, gain_word(1, 4, 8, 0)), (1000, gain_word(2, 4, 8, 0)), (1500, gain_word(3, 4, 8, 0))], 3000)
scase('words that are none', 40, [(500, 1), (700, 0x46100000), (900, 0x48ffffff), (1100, M32), (1300, STOPW ^ 1)], 3000)
scase('a gain, then nothing, then the gain again', 40, [(500, gain_word(1, 2, 3, 5)), (900, 0), (1300, gain_word(2, 1, 1, -3))], 3000)
scase('a long pause: one gap, gains before and after', 40, [(500, gain_word(1, 2, 3, 5)), (4000, gain_word(2, 1, 1, -3))], 6000, gaps=1, pause=(2000, 1200))
CASES = []; spread = last = (0, 0)
def case(*c, **kw): CASES.append((c, kw))
def check(i):
    (name, want, *args), kw = CASES[i]; kw = dict(kw); near = kw.pop('near', None); random.seed(i); s = args[0]; loop = kw.get('loop')
    try:
        end, n, out, tot, cyc = play(*args, **kw); exp = [s[i % len(s)] for i in range(len(out))]
        same = out == exp if not (loop and kw.get('stop_at')) else out[:kw['stop_at'] // 40] == exp[:kw['stop_at'] // 40]
        ok = want(end, n) and n == len(out) and same and tot == sum(out) & M32 and (near is None or last[0] == 0 and -near <= spread[0] and spread[1] <= near); msg = f'end {end}, played {n}, words {"OK" if same else "WRONG"}, sum {"OK" if tot == sum(out) & M32 else "WRONG"}'
    except Bad as e: ok, msg = False, str(e)
    return ok, (f'{"ok  " if ok else "FAIL"} {name}: {msg}; issued {spread[0]:+.1f}..{spread[1]:+.1f} cycles around the middle, {last[0]} late')
random.seed(1); W = lambda n: [random.getrandbits(32) & 0x0fff0fff for _ in range(n)]
for n in (1, 7, 8, 15, 16, 17, 4095, 4096, 4097, 4103, 4111, 4112, 4113, 8200, WORDS - 1, WORDS, WORDS + 1, WORDS + 16, 2 * WORDS, 2 * WORDS + 1, 61440, 100003):
    case(f'{n} samples', lambda e, p, n=n: e == 1 and p == n, W(n), n, 5e6)
case('feed stops at 40960 of 100000', lambda e, p: e == 4 and 40960 - 4096 - 16 <= p <= 40960, W(100000), 100000, 5e6, feed=40960)
case('feed stops after two whole laps', lambda e, p: e == 4 and 2 * WORDS - 4096 - 16 <= p <= 2 * WORDS, W(100000), 100000, 5e6, feed=2 * WORDS)
case('re-arm every 4 blocks', lambda e, p: e == 1 and p == 100003, W(100003), 100003, 5e6, rearm=4)
case('re-arm every block, one ring repeated', lambda e, p: e == 1 and p == 60000, W(WORDS), 60000, 5e6, loop=True, rearm=1)
case('time limit 5 ms', lambda e, p: e == 3 and p < 35000, W(100000), 100000, 5e6, maxus=5000)
# 3 MS/s: the model is slower than the card
for name, kw in (('', {}), (', cycle counter wraps', dict(cyc0=(1 << 32) - 3000000)), (', re-arm every 4 blocks', dict(rearm=4))):
    case('endless, 120000 samples, at most 2 ms late' + name, lambda e, p: e == 4 and 120000 - 4096 - 16 <= p <= 120000, W(120000), 1 << 20, 3e6, maxus=2000, endless=True, **kw)
case('endless, too fast: ends once 1 ms late', lambda e, p: e == 3 and p < 60000, W(120000), 1 << 20, 8e6, maxus=1000, endless=True)
OFF = [(0x83000000 + 4 * i, random.getrandbits(32)) for i in range(17)] + [(DC, 0x123)] + PULSE
case('the host\'s list after the last sample', lambda e, p: e == 1 and p == 9000, W(9000), 9000, 5e6, off=OFF)
case('the same after an empty ring, endless', lambda e, p: e == 4 and 60000 - 4096 - 16 <= p <= 60000, W(60000), 1 << 20, 3e6, maxus=2000, endless=True, off=OFF)
case('the cycle counter stands still: ends at once, nothing sent', lambda e, p: e == 5 and p == 0, W(9000), 9000, 5e6, still=True)
case('one ring repeated', lambda e, p: e == 1 and p == 60000, W(WORDS), 60000, 5e6, loop=True)
case('one ring repeated, host stops it', lambda e, p: e == 4 and p < 80000, W(WORDS), 200000, 5e6, loop=True, stop_at=400000)
case('stores far slower than the rate, a long finite play: ends by itself, 33 ms late', lambda e, p: e == 3 and 290000 < p < 330000, W(WORDS), 900000, 16e6, loop=True, cost=21.6, maxus=900000 // 16 + 100000)
for n in (4096 + 5, 4096 + 31, WORDS + 20): case(f'{n} samples at 7.5 MS/s', lambda e, p, n=n: e == 1 and p == n, W(n), n, 7.5e6, cost=15.2)
# the timing, with the 320 MHz bus's 15.2 cycles a store and no transfers beside it: how exact, and does it keep up?
for rate in (1e6, 2.9e6, 3.2e6, 3.3e6, 5e6, 6.5e6, 7.1e6, 7.5e6, 8e6):
    case(f'{rate / 1e6} MS/s, 60000 samples', lambda e, p: e == 1 and p == 60000, W(60000), 60000, rate, cost=15.2, near=12)
P = 128e6 * 256        # the driver's shortest and longest period
case('the highest rate, 7.53 MS/s', lambda e, p: e == 1 and p == 60000, W(60000), 60000, P / 4352, cost=15.2, near=12)
case('the lowest rate, 50 kS/s', lambda e, p: e == 1 and p == 9000, W(9000), 9000, P / 655360, cost=15.2, maxus=400000, near=12)
# the processor stands still in the middle of a block: up to 65 ms the jump has to stay in the row (longer isn't caught)
for ms, e0 in ((1, 1), (30, 1), (40, 3), (60, 3)): case(f'7.53 MS/s, {ms} ms lost inside a block', lambda e, p, e0=e0: e == e0, W(60000), 60000, P / 4352, cost=15.2, maxus=200000, stall=(6000, ms * 128000))
with multiprocessing.get_context('fork').Pool(min(6, os.cpu_count())) as pool:
    bad = 0
    for ok, line in pool.imap(scheck, range(len(SCASES)), 1): bad += not ok; print(line, flush=True)
    for ok, line in pool.imap(check, range(len(CASES)), 1): bad += not ok; print(line, flush=True)
# 5 goes with the driver's tx_arm = 1, measured on air: if it changes, the samples' own cycle has moved and tx_arm must be measured again
# the arm word, at the cycle the host asks for against the samples, whenever it comes (the processor stands still for 0 to 7 cycles before)
for per in (24, 32, 40, 48, 64, 128):
    S = set()
    for a in range(8):
        p = set()
        for k in range(8): play([1] * 300, 300, 128e6 / per, cyc0=1000 + 3 * k, off=[ARM] + PULSE, stall=(299, k), arm=a); p.add((place[1] - place[0]) % 8)
        S.add(tuple(sorted((x - a) % 8 for x in p)))
    ok = S == {(5,)}; bad += not ok; print('ok  ' if ok else 'FAIL', f'{per} cycles a sample, arm word at 8 cycles, 8 arrivals each: its cycle after the samples\', less the one asked for: {sorted(S)}')
print('FAILED' if bad else 'all pass'); sys.exit(bad > 0)
