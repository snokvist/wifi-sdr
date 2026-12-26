# mt-wifi-sdr evidence: the sender of low.txt
# One calibration tone a call, 1.8 s, strength 0. TRANSMITS unless tx_dry; owner's OK for 5180 to 5240 MHz, 2026-12-26.   sudo python3 -I lowsend.py TOOLS MHZ dry|air [KHZ]
import json, sys, time; TOOLS, MHZ, MODE = sys.argv[1:4]; sys.path[:0] = [TOOLS] + sys.argv[5:6]; import numpy as np, sdr_tx as T
G = '/sys/kernel/debug/mt7921_sdr/tx_dry'; P = '/sys/module/mt7921e/parameters/sdr_tx'; assert int(MHZ) in (5180, 5200, 5220, 5240, 5745, 5825)
if (open(P).read().strip() == 'N') != (MODE == 'dry'): sys.exit('SDR mode is not as it should be')
if MODE == 'dry': open(G, 'w').write('Y')
elif open(G).read().strip() != 'N': sys.exit('tx_dry')
R = 16e6 / 3; N = round(.2 * R) // 16 * 16; STEP, GA = 64, .08
SETS = [(0, 0, 0, 0), (STEP, 0, 0, 0), (-STEP, 0, 0, 0), (0, STEP, 0, 0), (0, -STEP, 0, 0), (0, 0, GA, 0), (0, 0, -GA, 0), (0, 0, 0, GA), (0, 0, 0, -GA)]
t = np.arange(N) / R; c, s = .3 * 32767 * np.cos(2e6 * np.pi * t), .3 * 32767 * np.sin(2e6 * np.pi * t)
x = b''.join(np.round(np.stack([c + 64 * a, (1 + g) * s + x_ * c + 64 * b], 1)).astype('<i2').tobytes() for a, b, g, x_ in SETS)
t0 = time.time(); q = T.stream([x[k:k + 262144] for k in range(0, len(x), 262144)], int(R), 0, mhz=int(MHZ) + (float(sys.argv[4]) if len(sys.argv) > 4 else 0) / 1e3); print(json.dumps(dict(mhz=int(MHZ), t0=t0, t1=time.time(), seg=N / R, res=q)), flush=True); sys.exit(q['end'] != 1 or bool(q['errno']))
