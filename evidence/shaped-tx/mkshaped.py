# waybeam-sdr evidence/shaped-tx: shaped.rec as sent: 200 packets, each with another one of our 100-byte link packets inside (link packet k: number k and pseudorandom bytes)
import os, sys, struct, random; H = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [H + '/../../tools', H + '/../mt7921-soapy-tx']; import numpy as np, shape_ht40 as T, wifi_np as W; from scipy.signal import resample_poly
s = T.Shaper(-11.5); o = open(sys.argv[1], 'wb')
for k in range(200): x = np.r_[np.zeros(40), W.frame(struct.pack('<I', k) + random.Random(k).randbytes(96), k, 1 + k % 127, mcs='qpsk12'), np.zeros(40)]; p = s.payload(resample_poly(x, 8, 1, window=('kaiser', 8.)), np.random.default_rng(k)); o.write(struct.pack('<I', len(p)) + p)
