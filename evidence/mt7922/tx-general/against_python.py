import sys, subprocess, time; import numpy as np
sys.path.insert(0, sys.argv[1]); import sdr_tx as T
rng = np.random.default_rng(3); n = 200000; x = rng.normal(size=(n, 2)) * .18; k = np.fft.fft(x[:, 0] + 1j * x[:, 1]); k[abs(np.fft.fftfreq(n)) > .42] = 0; z = np.fft.ifft(k); s = np.clip(np.round(np.stack([z.real, z.imag], 1) * 32767), -32767, 32767).astype('<i2')
for rate, top in ((2.5e6, 7.53e6), (5e6, 7.53e6), (5e6, 5.5e6), (1.2e6, 7.53e6)):
    r = T.ratio(rate, top); a = np.frombuffer(T.Shaper(r, -3)(s.tobytes(), last=True), '<i2').astype(float)
    p = subprocess.run([sys.argv[2], str(rate), str(top), str(10 ** (-3 / 20))], input=(s.astype('<f4') / 32767).tobytes(), capture_output=True); b = np.frombuffer(p.stdout, '<i2').astype(float)
    print(f'{rate/1e6} to {float(p.stderr)/1e6} MS/s (Python {rate*float(r)/1e6}): {len(a)//2} / {len(b)//2} samples, difference {20*np.log10(np.std(a[:len(b)]-b[:len(a)])/np.std(a)):.1f} dB')
