# wblink.py that also notes when each packet came to the interface and, with the measuring driver (debugfs "when"), when it would have been played. For a card with its transmitter off. Env LAT: output, LATLINK: link/
import json, os, shutil, sys, time
sys.path.insert(0, os.environ['LATLINK']); import flows, senders, wblink
raw = lambda: time.clock_gettime(time.CLOCK_MONOTONIC_RAW); N = []; last = [None]; get = flows.Flows.get; stream = senders.Card.stream; leave = os._exit; st = [0]
def get2(s, *a): last[0] = r = get(s, *a); return r
def stream2(s, packets, khz):
    k = st[0]; st[0] += 1; cum = 0
    def through():
        nonlocal cum
        for iq, secs in packets:
            cum += len(iq) // 4; x, last[0] = last[0], None; off = raw() - time.monotonic(); N.append((k, cum, x and x[0] + off, x and len(x[1]), raw())); yield iq, secs
    return stream(s, through(), khz)
def leave2(rc):
    shutil.copyfileobj(open('/sys/kernel/debug/mt7921_sdr/when', 'rb'), open(os.environ['LAT'] + '.when', 'wb')); json.dump(N, open(os.environ['LAT'] + '.json', 'w')); leave(rc)
flows.Flows.get, senders.Card.stream, os._exit = get2, stream2, leave2; wblink.main()
