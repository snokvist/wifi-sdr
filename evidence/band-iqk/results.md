# 8812BU: IQK again after a band change, 2026-12-25

RTL8812BU "AC1200 Techkey" (cut 3) at USB 3, receive only, ambient access points. devourer 9e3b53a with `experiment.patch`; `bc_loop.cpp` brings the
adapter up once and then goes back and forth between two channels, 2-3 s on each. IQK_BC: unset = as devourer does it, 1 = IQK and trx mode after the
tune, 5 = that and a second tune, 6 = as 1 without the IQK's last RF 0xB8 writes, 7 = as 1 with an LCK after it. (2 to 4 were not run.)

Deaf: no CRC-good frame in the 2 s that start 0.3 s after the tune; whether RX comes back later was not looked at. The first
table is a summary: the program's output for each change was not kept, nor were the full register dumps. The second part has its output in `runs/`.

To repeat it: apply `experiment.patch` to devourer 9e3b53a and build it, then in that tree (`build/` = its build directory)

    g++ -std=c++20 -Isrc -Iexamples/common $(pkg-config --cflags libusb-1.0) bc_loop.cpp examples/common/env_config.cpp build/libdevourer.a $(pkg-config --libs libusb-1.0) -lpthread -o bc_loop
    IQK_BC=5 DUMP_DIR=some-dir ./bc_loop 36 1 8     # opened on 36, 8 changes; leave IQK_BC out for devourer's own behaviour

| After the tune | Opened on | Changes into 2.4 GHz | Deaf |
|---|---|---|---|
| IQK | 36 | 8 + 2 | 10 |
| IQK | 1 | 7 + 2 | 0 |
| IQK without the 0xB8 writes | 36 | 2 | 2 |
| IQK, tune | 36, 1, 149 | 8, 5, 4 | 0 |
| the code sent to devourer | 36, 1 | 3, 2 | 0 |
| IQK, LCK | 36 | 2 | 0 |

EVM on 36 (raw phy-status byte, half dB a step, the strongest access point's beacons): no IQK -62.2..-64.1 opened on 36, -55.6..-56.0 opened on 1;
IQK and tune -62.3..-64.3.

RF registers of path A after each change (dA, dB: IQK, opened on 36 and 1; dC: no IQK; dM5, dM6, dM7: IQK_BC 5, 6, 7). BB 0xF38 reads 0
in legs that receive too, so it says nothing about the deaf state.

    dA leg0-ch36 b2=224ec c8=041e2 f38=00000000
    dA leg1-ch1-deaf b2=224de c8=041a4 f38=00000000
    dA leg2-ch36 b2=224ed c8=08162 f38=00000000
    dA leg3-ch1-deaf b2=224de c8=06164 f38=00000000
    dA leg4-ch36 b2=224ed c8=041e2 f38=00000000
    dB leg0-ch1 b2=2245f c8=041a2 f38=0700040a
    dB leg1-ch36 b2=224eb c8=061a2 f38=07e0040a
    dB leg2-ch1 b2=22460 c8=041a2 f38=04f8040a
    dB leg3-ch36 b2=224eb c8=061a2 f38=0700040a
    dB leg4-ch1 b2=22460 c8=041a2 f38=0700040a
    dC leg0-ch36 b2=224ed c8=041e2 f38=00000000
    dC leg1-ch1 b2=22462 c8=041a2 f38=07e0040a
    dC leg2-ch36 b2=224ed c8=061a2 f38=0700040a
    dM5 leg0-ch36 b2=224ed c8=041e2 f38=00000000
    dM5 leg1-ch1 b2=22462 c8=021e2 f38=07e0040a
    dM5 leg2-ch36 b2=224ed c8=041e2 f38=0700040a
    dM5 leg3-ch1 b2=22462 c8=021e2 f38=0700040a
    dM5 leg4-ch36 b2=224ed c8=041e2 f38=07e0040a
    dM6 leg0-ch36 b2=224ec c8=041e2 f38=00000000
    dM6 leg1-ch1-deaf b2=224db c8=06164 f38=00000000
    dM6 leg2-ch36 b2=224ed c8=061a2 f38=00000000
    dM6 leg3-ch1-deaf b2=224dd c8=0e0a4 f38=00000000
    dM6 leg4-ch36 b2=224ed c8=061a2 f38=00000000
    dM7 leg0-ch36 b2=224ea c8=041e2 f38=00000000
    dM7 leg1-ch1 b2=22460 c8=041a2 f38=07e0040a
    dM7 leg2-ch36 b2=224ea c8=041e2 f38=0700040a
    dM7 leg3-ch1 b2=22460 c8=06162 f38=0700040a
    dM7 leg4-ch36 b2=224ea c8=041e2 f38=07e0040a

## The code sent to devourer (#650), the same day

Receiving, `bc_loop.cpp` with the time of each change printed and, for the wide and narrow runs, the second channel's width (`runs/rx_*.txt`; ap = last
byte of the access point's address):

| Opened on, other channel | Changes into 2.4 GHz | Deaf | Files |
|---|---|---|---|
| 36, 1 | 4 + 8 + 4 | 0 | `a_36_1`, `a2`, `final_36_1` |
| 149, 11 | 3 | 0 | `c` |
| 1, 36 | 3 + 2 | 0 | `b`, `final_1_36` |
| 1, 36 at 40 / 80 / 5 MHz | 2 / 2 + 1 / 2 | 0 | `w40`, `w80`, `v80`, `w5` |

- 31 changes, 19 of them after an open on 5 GHz. `final_*` is the code as sent; the others were run before its last changes, which concern failures only.
- EVM on 36 after a change at 20 MHz: -60.4..-64.2; after an open there -61.9..-64.0. A change takes 65 to 71 ms, without the IQK 7 (`c80`, `v80c`:
  `DEVOURER_SKIP_IQK=1`).
- At 80 MHz `w80` and `c80` had the wrong place for channel 36 in the block, so they hear nothing there, with the IQK or without. `v80` and `v80c` have it right:
  18 and 78 frames/s, too few beacons for an EVM. `w10` changes into 1 at 10 MHz, where no access point is: only the way back to 36 says something.

Sending: the 8812BU (`tx.cpp`) sent 100 short frames at each of three rates at TXAGC index 16, an 8812CU (`rx.cpp`) counted them. EVM of path A, raw:

| Sent on | Opened on | Code | 6M | MCS4 | MCS7 | Arrived of 600 |
|---|---|---|---|---|---|---|
| 161 | 161 | #650 | -64.4, -65.2 | -61.1, -61.6 | -58.7, -59.8 | 599 |
| 161 | 1 | #650 | -65.6, -64.1 | -60.8, -62.4 | -57.8, -59.5 | 599 |
| 161 | 1 | before it | -58.6, -59.1 | -55.0, -55.0 | -52.7, -52.4 | 598 |
| 1 | 1 | #650 | -59.7, -59.7 | -57.2, -57.1 | -53.5, -53.9 | 497 |
| 1 | 161 | #650 | -73.1, -69.2 | -72.6, -70.4 | -70.5, -69.1 | 359 |
| 1 | 161 | before it | -71.7, -71.0 | -70.4, -70.5 | -67.2, -66.5 | 484 |

One run on channel 1 lost two thirds of its frames, so 161 to 1 was repeated, seven runs of each code in turn (`tx_rep_1`, 300 frames a run): #650 271 106 119 244 248 259
248, before it 197 107 145 231 162 228 178, and a session opened on 11 and set to 1 123 82 149 224 172 260 184. They dip together: the channel was busy. Mean EVM
-71.4, -67.7 and -56.1. So a session opened on 2.4 GHz sends worse there than one that came from 5 GHz, with either code: see the next part.

## The LCK that had not ended, the same day

Found with `lck_tdump.cpp` (opens for sending, sends nothing, dumps the registers) and one change at a time in a copy of devourer. On ch 1, 6 and 11 the
IQK's log line had `TXK retry A/B=3/0` in every open. Only leaving out the LCK's start, or a wait after it, cured that; RFE, coex, TX power, a tune, or
RF 0x0 / 0xC4 did not. RF18 bit 15 clears 197 to 201 ms after the start (14 opens, ch 1 to 161); `do_lck` gave up at 150.

"LCK" = devourer 740fea5 with the longer wait, "both" = with #650 as well.

Receiving on 36 after an open on 1, four opens each in turn (`runs/lck_rx_36.txt`), median EVM: master -53 -55 -51 -54; LCK -60 -58 -58 -60; #650 -60 -63
-60 -63; both -63 -63 -64 -63. Opened on 36: -61 -62 (both), -63 -63 (master).
Nine more opens on 36 each (`runs/lck_rx_native_36.txt`): master -63 -62 -63 -62 -58 -61 -60 -60 -61, LCK -61 -63 -62 -60 -60 -61 -60 -61 -63: the same.
The IQK's log line over all these runs: opened on 2.4 GHz path A's TX IQK failed in 19 of 19 without the wait, 0 of 35 with it.
The code as sent (#651), in turn with the one before its last change: open on 1, then 36 -57 -59 -59 -60, before -58 -60 -59 -60, master -53 -54; three
more runs of it a little earlier read -57 (output not kept).

Sending, as above but medians, three rounds of 300 frames in turn (`runs/lck_tx_*.txt`; the tag's last digit: 1 master, 2 LCK, opened on the sending channel; 3
master, 4 LCK, 5 #650, 6 both, 7 a hop with the saved IQK, opened in the other band). MCS7:

| Sent on | Opened on | master | LCK | #650 | both | hop with the saved IQK |
|---|---|---|---|---|---|---|
| 1 | 1 | -53 -53 -54 | -69 -68 -68 | | | |
| 1 | 161 | -65 -65 -66 | -65 -65 -65 | -67 -69 -69 | -68 -68 -69 | -67 -69 -69 |
| 161 | 1 | -54 -56 -57 | -64 -63 -63 | -66 -67 -63 | -63 -67 -64 | -63 -65 -64 |
| 161 | 161 | -66 -65 -66 | -60 -66 -64 | | | |

Arrived: 896 to 900 of 900 on 161, 650 to 779 of 900 on 1 (busy).

Later the same day, with #646, #648 to #651 and the hop code below together (`comb1_set*`, `comb2_set*` in `runs/hop_rx.txt`): open on 1, then 36 -63 -62 -61 and
-58 -60. So "both" is -58 to -64 over nine opens, and what #650 adds in reception to the longer wait is less sure than the four opens above say.

## A second 8812BU, the same evening

Another "AC1200 Techkey" on the same computer, USB 3, nothing sent (`runs/second_unit.txt`; without = devourer 8144131 with #651 taken out, with = 8144131).
Opened on 1, in turn: path A's TX IQK failed in 6 of 6 without the wait, 0 of 6 with it; the first unit in the same session 3 of 3 and 0 of 3. Opened
on 36 it passed either way, 3 of 3 each. Then open on 1, tuned to 36, four each in turn, median EVM of 14 or 15 beacons:

| Code | EVM on 36 | TX IQK at the open on 1 |
|---|---|---|
| without #651 | -56 -48 -58 -58 | failed, 4 of 4 |
| with #651 | -59 -59 -60 -55 | passed, 4 of 4 |
| with #651 and #650 | -61 -60 -60 -61 | passed, 4 of 4 |

In 2 of the 30 opens of this unit, one with and one without #651, the firmware was not ready at the first try and devourer's retry got it going
("DLFW: cpu-reset retry"); not seen on the first unit in its 6 opens of this session. Cause not known.

The maintainer's TP-Link T3U, on another computer (review of #651): `LCK TIMEOUT` in 12 of 12 opens without the wait, but `TXK retry A/B=0/0` in 6 of 6 on ch 1.

## The cost of #650's IQK on a band change

Median of a change, the first unit: USB 3 6.8 ms on master, 67 to 69 with #650, 6.7 with #650 and `DEVOURER_SKIP_BAND_IQK=1`; USB 2 77, 496 to 518, 77. The
maintainer read 485 to 770 at USB 2 and 640 to 830 at USB 3, against 81 to 125 and 116 to 155 on master. A bring-up takes about 12 ms more at USB 3, 0.1 s at USB 2.

## Fast hops with the saved IQK, the same day

An opt-in in devourer (branch `feature/jaguar2-hop-iqk`, `DEVOURER_FASTRETUNE_IQK=1`), not sent yet. `runs/hop_rx.txt`: bursts of 40 hops between 1 and 36,
then the reception on the last channel; 40 bursts with it, none deaf. `final_*` is the code after its review, run with other programs running, so its times
are a little long; `comb1_*` and `comb2_*` have the other open devourer branches in as well, `comb2_*` with the hop code as it is now (206628d).

| Hop, median | Without it | With it (`comb2`) | First hop into a band |
|---|---|---|---|
| software | 6.7 ms | 14.7 ms | about 70 ms |
| by firmware | 1.3 ms | 9.3 ms | about 75 ms, once 96 |

`hop_fwchk.cpp` reads the result back after each firmware hop, 150 ms later or, in the last six runs, 1, 20 or 60 ms: filters, LO words and apply bits right in all of 660
(180 of them `comb2`; the output of 300 was not kept). 187 of the 660 reached the channel only after the call had returned, the latest 98 ms after its start.

In `comb1_chk`, and in one of three runs made to look into it, the code warned once that a LO word did not hold. It had arrived: during a hop the firmware writes RF registers through the same port (0xC90 / 0xE90), and
the check read the firmware's word there. The code now looks in the RF register itself; no warning in `comb2`.

Not measured: sending with the code as it is now, USB 2, a second adapter, the time off the air of a hop, widths other than 20 MHz.
