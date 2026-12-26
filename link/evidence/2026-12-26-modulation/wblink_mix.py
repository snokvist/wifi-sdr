# wblink.py with two additions for one measurement (start b with --mode qam34): end b sends its data packets in 16-QAM 3/4 (even number) and 16-QAM 1/2 (odd number) by turns; end a notes every packet of the link its receiver reports (LOG.pkt: s, number, kind, rate, damaged, level, evm)
import json, os, sys, time
H = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(H, '..', '..')); sys.dont_write_bytecode = True
import formats, wblink
if __name__ == '__main__' and sys.argv[1] == 'b' or os.environ.get('MIXTEST'):
    plain = formats.Wifi5.modulate
    def modulate(s, data, number, mode, khz=0.): return plain(s, data, number, mode if mode != 'qam34' else ('qam34', 'qam12')[number & 1], khz)
    formats.Wifi5.modulate = modulate
if '--log' in sys.argv and sys.argv[1] == 'a' or os.environ.get('MIXTEST'):
    F = open((sys.argv[sys.argv.index('--log') + 1] if '--log' in sys.argv else os.environ['MIXTEST']) + '.pkt', 'w', buffering=1 << 16); parse = formats.parse_frame
    def parse_frame(line, sa):
        r = parse(line, sa)
        if r is not None:
            try: e = json.loads(line); b = bytes.fromhex(e['body'][:8]); F.write(f"{time.time():.4f} {int.from_bytes(b[2:4], 'little')} {b[1]} {e['rate']} {int(not r)} {e['rssi'][0]} {e['evm'][0]}\n")
            except (ValueError, KeyError, IndexError): pass
        return r
    formats.parse_frame = parse_frame
    end = os._exit; os._exit = lambda c: (F.flush(), end(c))
if __name__ == '__main__': wblink.main()
