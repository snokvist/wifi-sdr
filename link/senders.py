# SPDX-License-Identifier: GPL-2.0-only
"""What sends the I/Q. A sender has rate, exact (see formats.py) and stream(packets, khz): PACKETS gives (I/Q, seconds on the air) until it ends; khz: beside the channel, for the
card's tuning. stream() returns when PACKETS ends or the card stops by itself, the transmitter off either way: a dict with 'end' (1: all sent)."""
import fcntl, os, struct, time
DEV, P, DRY = '/dev/mt7921_sdr', '/sys/module/mt7921e/parameters/', '/sys/kernel/debug/mt7921_sdr/tx_dry'
TUNE, TX_GAIN, TX_START, TX_STOP, TX_AHEAD, TX_LEAD, RES = 0x40085305, 0x40045309, 0x4004530a, 0x8018530b, 0x4004530c, 0x4004530f, '<Q4I'          # driver/mt7921_sdr_ioctl.h


class Card:
    """an MT7922 or MT7921 in SDR mode (mediatek/tools/sdr-up.sh with SDR_TX_FAST=1). ON_AIR has to fit the way the driver was loaded: without its sdr_tx it can't transmit at all"""
    def __init__(s, mhz, gain, on_air, ahead=4096, lead=None):
        par = lambda n: open(P + n).read().strip()
        if par('sdr_tx_fast') != 'Y': raise RuntimeError('load the driver with SDR_TX_FAST=1')
        if (par('sdr_tx') == 'Y') != on_air: raise RuntimeError('the driver ' + ('may not transmit: SDR_TX=1' if on_air else 'may transmit: load it without SDR_TX for a dry run'))
        import glob; s.slow = any(open(d).read().strip() == '0x7961' for d in glob.glob('/sys/bus/pci/drivers/mt7921e/*/device'))
        if s.slow and on_air and mhz not in (5180, 5200, 5220, 5240, 5745): raise RuntimeError('an MT7921 has been clean at 5180 to 5240 and 5745 MHz only: it is end b')
        with open(DRY, 'w') as f: f.write('N' if on_air else 'Y')
        s.mhz, s.gain, s.ahead = mhz, gain, ahead; s.rate, s.exact = (16e6 / 3, True) if s.slow else (7.53e6, False)          # (the MT7921 is clean where a sample lasts 24 cycles)
        s.lead = lead if lead is not None else 1536 if s.slow else 3072          # samples: a packet goes out this soon, over the silence that waits in the card. 0: behind it, 3 to 4 ms later

    def stream(s, packets, khz):
        fd = os.open(DEV, os.O_RDWR); r = {}          # closing it, by whatever way, switches the transmitter off
        try:
            for n, f, v in ((TUNE, '<Q', round(s.mhz * 1e6 + khz * 1e3)), (TX_GAIN, '<I', s.gain), (TX_AHEAD, '<I', s.ahead), (TX_LEAD, '<I', s.lead)): fcntl.ioctl(fd, n, struct.pack(f, v))
            fcntl.ioctl(fd, TX_START, struct.pack('<I', s.fmt_rate))
            try:
                for iq, _ in packets:
                    p = memoryview(iq)
                    while p: p = p[os.write(fd, p):]
            except BrokenPipeError: pass          # it ended by itself: TX_STOP tells why
            a = bytearray(struct.calcsize(RES))
            try: fcntl.ioctl(fd, TX_STOP, a, True)
            except OSError as e: r['errno'] = e.errno
            r.update(zip(('samples', 'end', 'gaps', 'late', 'ring_low'), struct.unpack(RES, a)))
        finally: os.close(fd)
        return r


class Clock:
    """no card: takes the packets as fast as the air would, and a little ahead as a card does (which adds 3 to 4 ms of its own that are not here)"""
    rate, exact, AHEAD = 7.53e6, False, .001

    def __init__(s): s.free = 0.

    def stream(s, packets, khz):
        n = 0
        for _, secs in packets:
            s.free = max(s.free, time.monotonic()) + secs; n += 1
            if (w := s.free - s.AHEAD - time.monotonic()) > 0: time.sleep(w)
        return dict(end=1, packets=n)
