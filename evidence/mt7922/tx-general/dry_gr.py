# wifi-sdr evidence: GNU Radio to the TX channel with tx_convert, nothing on air (as dry.py). Packets with a length tag, then a continuous signal.
# GNU Radio 3.10's sink drops the first packet of a program (it prints tPtG; writeStream never sees it), so each run starts with one that doesn't matter.
#   sudo TAP=DIR/tap LD_PRELOAD=tap.so SOAPY_SDR_PLUGIN_PATH=build-soapy python3 dry_gr.py BUILD fast|normal
import os, subprocess, sys, time
import numpy as np, pmt
from gnuradio import blocks, gr, soapy
B, MODE = sys.argv[1:3]; TOP = 7.53e6 if MODE == 'fast' else 5.5e6; TAP = os.environ['TAP']; bad = 0; RATE = 2.5e6
if open('/sys/module/mt7921e/parameters/sdr_tx').read().strip() != 'N': sys.exit('would transmit')
open('/sys/kernel/debug/mt7921_sdr/tx_dry', 'w').write('Y')
def check(ok, what): global bad; bad += not ok; print('ok  ' if ok else 'FAIL', what, flush=True)
def shape(x): p = subprocess.run([B + '/txshape_test', repr(RATE), repr(TOP), '1'], input=x.astype('<c8').tobytes(), capture_output=True, env={}); return np.frombuffer(p.stdout, '<i2')
rng = np.random.default_rng(6); noise = lambda n: ((rng.normal(size=n) + 1j * rng.normal(size=n)) * .15).astype(np.complex64)
def run(name, packets, want, gaps, args='tx_convert=1', wait=.3):
    for e in ('.iq', '.log'): open(TAP + e, 'w').close()
    tb = gr.top_block(); k = soapy.sink('driver=wsdr,pid=0x0616', 'fc32', 1, '', args, [''], ['']); k.set_sample_rate(0, RATE); k.set_frequency(0, 5805e6); k.set_gain(0, 0.); k.set_dc_offset(0, 0)
    if packets is None: src = blocks.vector_source_c(want[0].tolist(), False); tb.connect(src, k); want = shape(want[0]); tb.start(); tb.wait()
    else:
        k.set_length_tag_name('packet_len'); p = blocks.pdu_to_tagged_stream(gr.types.complex_t, 'packet_len') if hasattr(blocks, 'pdu_to_tagged_stream') else __import__('gnuradio.pdu', fromlist=['x']).pdu_to_tagged_stream(gr.types.complex_t, 'packet_len')
        p.set_min_output_buffer(131072); tb.connect(p, k); tb.start(); port = pmt.intern('pdus'); time.sleep(wait)
        for x in [noise(1000)] + packets: p.to_basic_block()._post(port, pmt.cons(pmt.PMT_NIL, pmt.init_c32vector(len(x), x.tolist()))); time.sleep(.03)
        time.sleep(.3); tb.stop(); tb.wait()
    del tb, k; time.sleep(.2); got = np.fromfile(TAP + '.iq', '<i2'); log = open(TAP + '.log').read().split('\n'); stop = [l for l in log if l.startswith('stop')]
    g = int(stop[-1].split()[6]) if stop else -1
    check(len(stop) == 1 and stop[0].split()[4] == '1' and 0 <= g <= gaps, f'{name}: {stop}, at most {gaps} gaps'); extra = len(got) - len(want); got = got[max(0, extra):]; check((extra == 0 or packets is not None and 0 < extra <= 6010) and abs(got.astype(int) - want).max() <= ('1' not in args), f'{name}: every sample as expected, {len(got) // 2}, and {extra // 2} of the first packet'); check(not [l for l in log if l.startswith('null')], f'{name}: the carrier correction is left alone')
P = [noise(int(n)) for n in rng.integers(300, 20000, 60)]; S = np.concatenate([shape(x) for x in P]); U = np.rint(np.concatenate(P).view('<f4') * 32767).astype(int)
ORDER = sys.argv[3] if len(sys.argv) > 3 else 'cpcp'       # c: converted, p: as they are
for n, o in enumerate(ORDER): run(f'{n + 1}. 60 packets' + (', not converted' if o == 'p' else ''), P, S if o == 'c' else U, 60, f'tx_convert={int(o == "c")}')
run('3 s continuous', None, [noise(int(RATE * 3))], 0)
print('FAIL' if bad else 'all pass'); open('/sys/kernel/debug/mt7921_sdr/tx_dry', 'w').write('N'); sys.exit(bool(bad))
