# link: a two-way radio link as a network interface, with an exchangeable signal format

One end is a computer with two adapters: an MT7922 or MT7921 (driver in `mediatek/`) sends I/Q on one channel, an RTL8812BU receives on another, both at the same time. The link appears as `wblink0`; ping, ssh or any other program uses it unchanged.

**State, 2026-12-26: four runs on the air at close range, 1, 10, 2.5 and 0.7 minutes.**
- The last one (`evidence/2026-12-26-short-delay/`), with packets that go over the silence waiting in the card: **ping 2.6 ms alone** (99 %: 3.1), 9.9 ms with 1372 bytes, 4.7 beside 1 Mbit/s and 8.4 beside 4 Mbit/s both ways. 0 and 5 packets of 4731 and 2231 lost. The other runs were before that. `--mtu 700` lets long packets go out as soon as small ones: by a measurement with the transmitters off 4.3 instead of 7.7 ms for a ping of that length, for 15 % less speed; beside much other traffic it gains little (`packet-sizes.txt` there).
- Ten minutes (`evidence/2026-12-26-ten-minutes/`), 4 Mbit/s both ways at once: 4 of 139269 packets lost one way (MT7922 sending), 1390 (1.0 %) the other (MT7921 sending): a third of them in 10 single seconds in which its signal was weaker, the rest all along; why isn't known; ping 8.7 ms there and back. The MT7922 went 83 kHz down in frequency, 38 of it in the first minute and about 1 a minute at the end; the link followed. It ended 102 kHz beside its channel: the driver tunes up to 100 beside it, what goes beyond is turned into the samples (120 kHz at most).
- One minute (`evidence/2026-12-26-first-run/`): also 7 Mbit/s one way with 0.1 and 0.5 % lost, ping alone 7.5 ms. For 12 s of it a third of one direction's packets were lost, from within a second of the program starting the receiving end's own transmitter anew. Why isn't known; it did not come back in the ten minutes.
- Two modulations by turns, 2.5 minutes (`evidence/2026-12-26-modulation/`): from the MT7921 16-QAM 3/4 lost 1.03 % and 16-QAM 1/2 0.15 %, so an MT7921 now sends the second unless `--mode qam34` is given: 5.25 instead of 7.5 Mbit/s at most. The other numbers here, those with the cable too, are from before that.

Not tried: further away, 7 Mbit/s both ways on the air.

| File | |
|---|---|
| `wblink.py` | one end: interface, packet numbers, frequency reports, time limits |
| `formats.py` | the signal formats: bytes to I/Q and back. **A format of your own goes here**; the interface is at the top of the file |
| `wifi_tx.c` | the first format, `wifi5`: 802.11a frames 5 MHz wide, which the RTL8812BU decodes itself |
| `senders.py` | the card, or a stand-in that only keeps the time |
| `flows.py` | what waits for the radio: flows by turns, small ones first, too old packets dropped |
| `follow.py` | the sender's frequency, corrected by the other end's reports |
| `load.py`, `test_link.py` | load and losses; tests without radio (`python3 -I test_link.py`) |

    sudo SDR_TX_FAST=1 mediatek/tools/sdr-up.sh                                       # without SDR_TX=1 the card can't transmit
    sudo python3 -I link/wblink.py a --cable OTHER_HOST --card --seconds 60           # the other one: b --cable THIS_HOST
    ping 10.77.0.2

`--drift 40` lets the other end seem 40 kHz off, so the frequency is followed and the card tuned; `--hear` runs the receiver as well (needs `--usb` and `--rxdemo`). What this can't show: whether the receiver understands the card, whether the card is tuned the right way, a new start for a poor signal, a drift that goes on.

On the air: `SDR_TX=1` as well (the MT7921: also `SDR_TX_MT7921=1 SDR_TX_MT7921_POWER=80`; it has to be end b, which sends at 5745 MHz), and `--on-air --usb BUS-PORT --rxdemo PATH` in place of `--cable`. Only where and when you may transmit.

**When it stops sending.** After `--seconds` (60), when the other end has been silent for `--silence` s (5; at the start 15 more), when the receiver ends, at Ctrl-C. The sending thread itself looks at these before every packet. An outage in one direction ends both ends; for the frequency search of `follow.py` to help, `--silence` has to be above 20, and 60 for all the places it looks at. Killed hard: the card stopped 0.01 s later (measured). Its sending stuck for a second: the kernel ends it. Frozen as a whole (SIGSTOP): the driver ends the stream after 10 s; until then a weak carrier without packets remains.

**What a format of your own can't do yet.** Send without a pause: `modulate()` is asked packet by packet, and between packets the driver sends silence; a continuous signal needs a call to fill the gaps and a state that goes on. Report another quality than an error vector in dB. Without a measured frequency (None) nothing is corrected or searched. A software receiver has to be a process of its own (as `rxdemo` is), or it takes the time the sending needs.

**Nothing is encrypted.** Anybody near can read it, and packets of others with the right first bytes would be taken. Use ssh, or WireGuard on top.

**Measured with the cable, 2026-12-26** (MT7922 in a desktop computer, MT7921 with an Intel J4125; before the short delay; what the cards buffer, then 3 to 4 ms each way, is not in these times):
7 Mbit/s of UDP both ways at once for 6 s: 0 of 3750 lost each way, no sample late on either card; ping beside it 2.4 ms (mean), 7.2 at most. More than fits (12 Mbit/s, stand-ins for the cards): 7.1 arrive, ping stays at 2.2 ms. TCP: 7.4 Mbit/s, with 2 % of the packets lost 7.3.
1400 bytes take the J4125 0.52 ms to compute (16-QAM 1/2; 0.42 in 3/4) and 2.1 (1.5) ms on the air.
