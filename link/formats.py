# SPDX-License-Identifier: GPL-2.0-only
"""The signal formats of the link: how bytes become I/Q and come back. A format is a class with

    NAME, MODES (the sturdiest first; reports go in it), MAX (bytes a packet), CAREFUL (what an MT7921 sends its data in unless told otherwise; an MT7922: the last of MODES)
    Format(rate, exact)                   rate: samples/s the sender's card can take at most, or with EXACT the only one it is clean at; .rate is what it gets
    .modulate(data, number, mode, khz)    -> int16 I, Q as bytes at .rate, turned by khz, with the pause that belongs after a packet
    .seconds(n, mode)                     time on the air of a packet of n bytes, its pause included
    .receiver(options)                    -> an object with start(on_packet), stop(), dead() (why it can't go on, or None) and, if it likes, levels() (a dict for the log, once a second)

on_packet(data, khz, quality): exactly the bytes given to modulate(), only if they are right; the sender's frequency error as heard and the quality (error vector, dB, lower is
better; the link starts the transmitter anew while it stays above follow.POOR, so give None if yours means something else), or None where the receiver can't tell. It may come from
another thread. Register a class in FORMATS and give its name with --format."""
import ctypes as C, json, os, re, shutil, signal, subprocess, sys, threading
from fractions import Fraction
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))


def ratio(rate, top):
    """the simplest up / down that brings RATE to at most TOP and within 7 % of it, or the nearest"""
    best = Fraction(1)
    for down in range(1, 21):
        best = max(best, Fraction(int(top * down / rate), down))
        if best * Fraction(rate) >= .93 * top: break
    return best


def taps(r):
    """the filter for RATE -> RATE * r, as mediatek/tools/sdr_tx.py's Shaper has it (scipy's firwin2 with numpy alone): it also undoes the roll-off of held samples"""
    if r == 1: return np.ones(1, np.float32)
    up, down = r.numerator, r.denominator; edge = 1 / up; n = 32 * up + 1; f = np.linspace(0, .98 * edge, 60); g = 1 / np.sinc(f * down / 2); nf = max(2049, 1 + 2 ** int(np.ceil(np.log2(16 * n))))
    x = np.linspace(0, 1, nf); a = np.interp(x, np.r_[f, 1.02 * edge, 1], np.r_[g, 0, 0]); return (np.fft.irfft(a * np.exp(-.5j * (n - 1) * np.pi * x))[:n] * np.kaiser(n, 6.) * up).astype(np.float32)


class Wifi5:
    """802.11a frames at 5 MS/s (5 MHz wide), which an RTL8812BU decodes itself in its 5 MHz mode"""
    NAME = 'wifi5'; MODES = ('qpsk12', 'qpsk34', 'qam12', 'qam34'); CAREFUL = 'qam12'; MAX = 2368; FS = 5e6; SA = '57427505d600'; ND = (48, 72, 96, 144); PRE, POST = 50, 450          # SA: the sender in wifi_tx.c; pauses in samples. CAREFUL: from our MT7921 qam34 lost 1.03 % where qam12 lost 0.15 % (evidence/2026-12-26-modulation); its signal came 14 dB weaker than the MT7922's, maybe by its antennas, so try again after a change there

    def __init__(s, rate, exact=False):
        so = os.environ.get('WIFI_TX_SO', HERE + '/wifi_tx.so'); src = HERE + '/wifi_tx.c'
        if not os.path.exists(so) or os.path.exists(src) and os.path.getmtime(src) > os.path.getmtime(so) and shutil.which('cc'):
            tmp = f'{so}.{os.getpid()}'; subprocess.run(['cc', '-O3', '-fno-math-errno', '-fassociative-math', '-fno-signed-zeros', '-fno-trapping-math', '-shared', '-fPIC', '-o', tmp, src, '-lm'], check=True); os.replace(tmp, so)
        s.L = L = C.CDLL(so); L.wtx_init(); P, I = C.c_void_p, C.c_int; L.wtx_frame.argtypes = [P, I, I, I, I, C.c_float, C.c_double, I, I, P, I, I, I, P, I, P, I]
        s.r = Fraction(rate / s.FS).limit_denominator(40) if exact else ratio(s.FS, rate); s.rate = int(s.FS * s.r); s.h = np.ascontiguousarray(taps(s.r) * np.float32(32767)); s.work = np.empty(400000, np.float32); s.out = np.empty((200000, 2), '<i2')

    def seconds(s, n, mode): return (400 + 80 * -(-(22 + 8 * (n + 28)) // s.ND[s.MODES.index(mode)]) + s.PRE + s.POST) / s.FS

    def modulate(s, data, number, mode, khz=0.):
        n = s.L.wtx_frame(bytes(data), len(data), number & 0xfff, 1 + number % 127, s.MODES.index(mode), .19, khz * 1e3 / s.FS, s.PRE, s.POST, s.h.ctypes.data, len(s.h), s.r.numerator, s.r.denominator, s.work.ctypes.data, len(s.work), s.out.ctypes.data, len(s.out))
        if n < 0: raise ValueError(f'a packet of {len(data)} bytes')
        return s.out[:n].tobytes()

    def receiver(s, o): return Rtl8812(s, o)


class Rtl8812:
    """devourer's rxdemo as the decoder; options: rxdemo (its path), usb ('bus-port'), rx_mhz"""
    UNIT = 78.125 / 128          # kHz a step of its frequency reading at 5 MHz width; good to +-78

    def __init__(s, fmt, o): s.sa, s.o, s.p, s.bad, s.up, s.foreign = fmt.SA, o, None, 0, threading.Event(), 0; s.says = b''; s.lev = {}

    def start(s, on_packet):
        bus, port = s.o.usb.split('-', 1)
        env = dict({k: v for k, v in os.environ.items() if not k.startswith('DEVOURER_')}, DEVOURER_PID='0xb812', DEVOURER_USB_BUS=bus, DEVOURER_USB_PORT=port, DEVOURER_CHANNEL=str((s.o.rx_mhz - 5000) // 5), DEVOURER_NB_BW='5', DEVOURER_STREAM_OUT='1', DEVOURER_RX_KEEP_CORRUPTED='1')
        s.p = subprocess.Popen(['setpriv', '--pdeathsig', 'TERM', s.o.rxdemo], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)          # (it ends with us, whatever ends us)
        s.th = threading.Thread(target=s._read, args=(on_packet,), daemon=True); s.th.start(); threading.Thread(target=s._messages, daemon=True).start()
        if not s.up.wait(20): s.stop(); raise RuntimeError(f'the RTL8812BU does not start (another program on it?): {s.says.decode(errors="replace").strip()}')

    def _read(s, on_packet):
        for l in s.p.stdout:
            if l.startswith(b'{"ev":"rx.frame"') and (e := parse_frame(l, s.sa)) is not None:
                s._level('level' if e else 'damaged', l)
                if e: on_packet(*e)
                else: s.bad += 1
            elif b'entering RX loop' in l: s.up.set()

    def _level(s, what, line):
        if m := re.search(rb'"rssi":\[(-?\d+)', line[:400]): s.lev.setdefault(what, []).append(int(m[1]))

    def levels(s):
        """what the chip calls rssi: [number, median, highest] of our packets (level) and of damaged ones, since the last time (rxdemo names only those with our sender's address)"""
        l, s.lev = s.lev, {}; return {k: [len(v), sorted(v)[len(v) // 2], max(v)] for k, v in l.items() if v}

    def _messages(s):
        for l in s.p.stderr:
            s.says = l
            if b'entering RX loop' in l: s.up.set()

    def dead(s): return f'the receiver ended with {s.p.returncode}' if s.p.poll() is not None else None if s.th.is_alive() else 'the receiver is not read any more'

    def stop(s):
        if s.p and s.p.poll() is None:
            s.p.send_signal(signal.SIGTERM)
            try: s.p.wait(6)
            except subprocess.TimeoutExpired: s.p.kill(); s.p.wait()


def parse_frame(line, sa):
    """a line of rxdemo -> (data, kHz, quality dB); () if it is ours but damaged, None if it is somebody else's"""
    try:
        e = json.loads(line); body = bytes.fromhex(e['body'])
        if e['crc'] or len(body) != e['len'] - 24: return ()          # (its address may be damaged too, so this counts others' as well)
        return (body[:-4], e['cfo'] * Rtl8812.UNIT, e['evm'][0]) if e['sa'] == sa else None
    except (ValueError, KeyError, TypeError, IndexError): return ()


FORMATS = {f.NAME: f for f in (Wifi5,)}
