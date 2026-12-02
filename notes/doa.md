# Passive direction finding with 8812BUs: design notes

Goal: a cheap passive DF system for 2.4/5 GHz emitters (Wi-Fi, BLE, drone control and video links).
Several stations each measure bearings, which are triangulated into a position. Stages:

1. **One station, N adapters, no shared clock** (this note's state, 2026-12-01). Each 8812BU's paths A
   and B share an LO and are coherent at 40 MS/s, so one adapter is a two-element interferometer.
   Baselines at different orientations (an L, a cross) give an unambiguous bearing. No phase is
   combined across adapters, so separate crystals are fine.
2. **A shared 40 MHz reference** fanned out to every adapter (crystals removed) and a noise-source
   calibration switch: all adapters become one coherent 2N-element array (MUSIC and friends).
3. **Several stations**, triangulating bearings; optionally TDOA against a known reference emitter,
   pairing packets across stations with devourer's TSF time sync.

What is measured and what is hypothesis is in FINDINGS "Direction finding". This note is the design.

## Data path (stage 1, built)

```
wsdr_probe stream (one process per adapter, pinned)          tools/ (offline)
  chip LA ring -> C2H -> USB thread: memcpy into a ring  ->  wsdr_rec.py   recording reader, chip->host time
                         writer thread: .u64/.cs16,          bu_doa.py     per frame/burst: R = A conj B per bin,
                         .banks (seq, host ns, chip stamps)                skew + calibration removed, angle
                         .json (MAC, port, centre, clocks,   bu_cal.py     calibration from a reference source,
                                RX IQK state)                              stability across recordings
doa_record.py: N recorders, usbfs, pinning, --start-at,     doa_bearing.py pairing across adapters + fusion
               run manifest                                 doa_selftest.py the math on synthetic plane waves
```

Design rules kept for stages 2–3:
- **Nothing destructive while recording.** `--raw` keeps the LA words exactly as shipped; `.cs16` is
  the same values unpacked. No filtering, decimation or skew correction in the capture path: those
  happen offline, where they can be redone with a better calibration.
- **Sample-accurate time.** Every bank carries the chip's own clock (REG 0x568, the clock the ADC is
  locked to): sample *i* of bank *k* is at `t_arm + k * 204.8 us + i / 40 MHz` on that chip's clock.
  Host CLOCK_MONOTONIC per bank (reaping time) and a clock read pair at the start (monotonic, wall,
  REG 0x568, TSF) map the chip clock to the host and to the TSF.
- **Identity.** Recordings carry the station id and the adapter's efuse MAC (the USB serial is not
  unique); calibrations are keyed by the MAC, so they follow the physical unit across ports.
- **Hardware is discovered**, never assumed: `host_check.sh` (controllers, link speed, hubs, CPU, SIMD,
  RAM, tmpfs, usbfs), `doa_record.py` maps MACs to ports at run time.

## Calibration (stage 1)

Per adapter, per centre and rate: the A/B delay tau and the per-bin A/B phase. Measured facts that
shape it (FINDINGS):
- A bring-up lands in one of four states: tau is -1.5 ns or +143 ns (path B's RX IQK applied or not:
  BB 0x0e94 [11:10], recorded in every JSON), and the phase is X or X + 180 deg (hidden). Within a
  bring-up the phase holds to ~0.15 deg across stream restarts and retunes, including across bands.
- Ambient Wi-Fi frames carry their transmitter's cyclic shift (0 / 200 ns slopes), so traffic cannot
  calibrate the delay; a single-antenna source or a splitter can.

So: **calibrate per bring-up against a reference emitter** at a known azimuth that is on during every
recording (`[reference]` in the station config; `bu_doa.py` calibrates each recording from the
reference's frames in it). A cheap 1T1R dongle running `txdemo` beacons at 10/s on the channel is
enough. Options that would remove the need, not tried:
- force the RX IQK result (retry IQK until both paths pass, or apply neither) so tau is fixed;
- find the 180 deg state: a known internal signal into both paths (the chip's own TX leakage, or a CW
  tone through a splitter) would show it. Needs TX permission (NEEDS) or the stage-2 noise source.

## What stage 2 (shared clock, coherent 2N array) needs from the data path

1. **Cross-adapter sample alignment.** Each chip's REG 0x568 counts from its own power-up. With a shared
   reference the clocks stop drifting (today: ~19 ppm between this unit and the host, so between two
   units tens of ppm), but their offsets stay unknown. One common event per session aligns them: the
   noise-source switch's on/off edge (seen by every path in the same sample) or a received packet's
   preamble (`doa_bearing.py --xcorr` measures the residual today). After that, `.banks` maps every
   sample of every adapter onto one timeline; stream restarts need no new alignment (REG 0x568 runs on).
2. **Phase calibration of every path against every other**, after every bring-up and every retune that
   relocks a PLL: each chip's LO locks to the shared reference with its own phase, and each path has the
   180 deg state measured above. The noise-source switch is the tool: switched in, all 2N inputs see the
   same signal, and R_ij per bin gives the full calibration in milliseconds. The capture path must keep
   recording while it switches (so the data path needs a way to mark the switch: a GPIO the host
   drives, with the host time logged against the bank times, or a switch pattern recognisable in the
   data).
3. **Verify the lock.** With crystals removed and the reference shared, the per-adapter chip-vs-host
   ppm (`wsdr_rec.py host_fit`) must be identical across adapters; any difference means an adapter is not
   on the reference. Cheap check per run.
4. **One process for N adapters**, or shared memory rings: MUSIC needs all 2N channels for the same
   instants in one place. Today each adapter is its own process writing its own file; a stage-2 live
   path should keep a per-adapter ring keyed by chip time and form covariance matrices per detected
   burst, instead of recording raw (N x 320 MB/s does not fit a small SBC's RAM or disk).
5. **USB budget**: N x 320 MB/s, one adapter per root port (the C2H ceiling is ~391 MB/s per link, and
   controllers differ: `host_check.sh` flags the known bad one and untested ones).
6. **The same RX IQK state on every path**, or the delay per path recorded (it is, in the JSON), since
   path B without IQK is 143 ns early.

## Stage 3 notes

Bearings carry the station id, the adapter MACs, host monotonic and wall time per packet. TDOA across
stations needs a common time: the TSF (devourer's TSF sync) is read with REG 0x568 at the start of each
recording (`clock_sync` in the JSON), so a packet's chip time converts to TSF; the residual of that
single read pair is ~100 us (one EP0 read each), so a better TSF/REG 0x568 pairing (both read by the
on-chip program, or the TSF latched at a bank boundary) is the next step for µs-level TDOA.

## One adapter (2026-12-02)

What a single 8812BU can add without a second unit, roughly by value:
- **Rotation:** on a turntable the A/B phase traces phi0 + k d cos(alpha - beta) over the rotation
  angle beta; the fit gives the bearing over 360 deg, elevation from the amplitude, and phi0, which
  absorbs the per-bring-up calibration (including the 180 deg flip). No reference emitter. Needs a
  persistent emitter while it turns. Planned follow-up.
- **An RF switch on path B** (SP4T, path A the fixed reference): a coherent 5-element array on one
  adapter; the switch timing must be marked in the recording (the stage-2 marker problem).
- **Directional antennas:** the A/B amplitude ratio resolves front/back.
- **Range by ACK timing** to devices that ACK a unicast frame (802.11 hardware ACK after SIFS),
  "Polite WiFi"/Wi-Peep: needs TX, own devices only.
- **Sensing:** see FINDINGS "Sensing with one 8812BU" (passive A/B-ratio baseline, same-adapter CW
  tone feasibility). A tone gives Doppler only; range needs bandwidth (3.75 m at 40 MHz).
