# NEEDS — requests for Joakim

Newest at the bottom. Resolved entries are marked, never deleted.

---

### N1 — 2026-10-25 — Plug in an RTL8812CU (target 2)
- **Need:** an RTL8812CU / RTL8822CU adapter connected to this machine, ideally on a USB 3 port.
- **Why:** only one Realtek adapter is attached (0bda:b812, RTL8812BU). Phase 1 asks for an LA baseline on
  the 8812CU too, and Phase 5 is the 8812CU port.
- **Unblocks:** Phase 1 (8812CU half), Phase 5.
- **Meanwhile:** all 8812BU work (Phases 1–4) proceeds; the 8822C firmware/LA dialect is being studied offline.
- **Status:** RESOLVED 2026-10-25 ~07:15 — 8812CU (0bda:c812) plugged in; note it enumerates USB 2 (480M).

### N2 — 2026-10-25 — A controllable test transmitter
- **Need (any one of):**
  1. a second devourer-supported Realtek adapter (e.g. an 8812AU/8812EU) to run `txdemo` as the test source; or
  2. a Pluto / HackRF / B210 (devourer's own tests reference a B210 on this bench) for a CW tone; or
  3. permission to `rfkill unblock` the internal MT7922 (`wlp2s0`, currently soft-blocked — I assumed that is
     deliberate and have not touched it) and use it as a low-power monitor-mode injector on a standard channel.
- **Why:** a known, controllable signal makes layout/orientation/frequency verification and the streaming
  continuity test unambiguous. Ambient APs work for now (strong traffic on ch 1, 36, 44, 149), and an
  off-centre tune against an ambient AP gives an asymmetric spectrum for the I/Q-orientation test, but
  ambient frames have unknown timing and level.
- **Unblocks:** a coded-continuity test for Phase 3, a CW-based tuning table, gain characterization.
- **Meanwhile:** using ambient Wi-Fi as the signal source; L-LTF correlation as the orientation check.
- **Status:** OPEN

### N3 — 2026-10-25 — A USB 3 hub with per-port power switching (uhubctl-compatible)
- **Need:** a uhubctl-supported hub (e.g. a USB 3 hub on the uhubctl compatibility list).
- **Why:** `uhubctl` finds no switchable hub, so the wedge-recovery ladder stops at `usbreset`; a wedged
  chip (likely during custom-firmware work) then needs a manual replug. A real VBUS cycle is also the only
  true cold-boot.
- **Unblocks:** unattended recovery during Phase 3/5 firmware experiments.
- **Meanwhile:** recovery is libusb reset → usbreset → (ask for replug, logged here).
- **Status:** OPEN

### N4 — 2026-10-25 — Judgment call: ac54_sdr has no license
- **Need:** your call on whether that is acceptable as handled below, or whether you want to contact the
  author (djObsidian) to ask for a license.
- **Why:** `djObsidian/ac54_sdr` has no LICENSE file, so its code is all-rights-reserved by default.
- **What I'm doing:** using it only as documentation of a technique (register addresses, sequences and
  protocol facts). All code under `~/wifi-sdr/` is written fresh; nothing is copied from it. Its Windows
  driver artifact (`rtwlanu.sys`) and anything extracted from it stay in the gitignored `vendor/`.
- **Status:** OPEN (proceeding as described)

### N5 — 2026-10-25 — (stretch) an RTL8812EU module
- **Need:** an RTL8812EU (waybeam air-unit radio) on USB, only when Phases 3–5 are done.
- **Unblocks:** Phase 6.
- **Status:** RESOLVED 2026-10-29 — 8812EU (0bda:a81a, 5 GHz only) plugged in; it runs the 8822C code unchanged (notes/cu-custom-code.md, "RTL8812EU").

### N6 — 2026-12-01 — DoA: the 8812BU's antennas (which is A, where, how far apart, polarisation)
- **Need:** for the 8812BU `40:a5:ef:51:56:61` (bus 8, the "AC1200 Techkey"):
  1. Are its two antennas external (connectors) or soldered/internal? A photo of the board helps.
  2. The distance between the two antennas' feed points, in mm.
  3. Their orientation: both vertical, or one horizontal (cross-polarised)?
  4. Which one is path A: disconnect or cover one antenna, and I will see which path drops (tell me
     which one you covered and when).
- **Why:** the interferometer angle is `theta = asin(phase * lambda / (2 pi d))`. Without d and the
  A->B direction no angle can be absolute. If the antennas are cross-polarised, the A/B phase is not a
  plane-wave phase at all and this unit cannot do DoA without new antennas.
- **Best setup:** two identical vertical dipoles (RP-SMA), feed points **2.0–2.3 cm apart** at
  5 GHz (≤ 0.4 λ; at λ/2 = 2.9 cm the two endfire directions alias, see `tools/doa_selftest.py`).
- **Unblocks:** step 7 (validation) and absolute angles. Everything else proceeds with relative angles.
- **Status:** PARTLY ANSWERED 2026-12-01: dual-band swivel antennas (each can turn 180°), **30 mm**
  apart. 30 mm is 0.52 λ at 5190 MHz: fine near broadside, the endfire edges (|θ| > ~70°) alias. Still
  open: set both to the same orientation (vertical, parallel) for the tests, and which one is path A
  (point 4).

### N7 — 2026-12-01 — DoA: a second (and third) 8812BU
- **Need:** one or more further RTL8812BU adapters (any OEM alias: Archer T3U/T3U Plus/T4U v3) with
  the same antenna setup as N6, each on its own USB 3 root port (`tools/host_check.sh` shows where).
- **Why:** one adapter is one baseline: it gives an angle within ±90° of broadside, mirrored front to
  back. Two adapters with non-parallel baselines (an L) give an unambiguous 360° bearing. The launcher
  and fusion (`tools/doa_record.py`, `tools/doa_bearing.py`) handle N adapters but are tested here with
  one adapter plus the synthetic self-test.
- **Mounting for an L:** adapter 1's antennas along one line, adapter 2's at 90° to it, both pairs
  vertical, in the same horizontal plane, ≥ 5 cm between the pairs; measure the feed-point positions
  (x, y in mm from one corner) into the station config (`tools/doa_station.example.toml`).
- **Status:** OPEN (2026-12-01: none to hand yet)

### N8 — 2026-12-01 — DoA validation: move the test emitter to known angles
- **Need:** with N6 answered, the 8812CU (bus 5) as the emitter on a USB extension cable (or a phone
  hotspot on ch 36 if the cable is too short), and an open spot (no metal within ~1 m):
  1. Put the BU on a table, antennas vertical. Mark "0°" = broadside (perpendicular to the A–B line,
     on the side of the front of the adapter), and tell me which side B is on.
  2. Place the CU (antenna vertical, same height as the BU's antennas) **2.0 m** away at 0°, then
     −90, −60, −30, +30, +60, +90° (positive toward B), and the back side 180° and ±150° if you can.
     Hold each spot ~30 s; tell me (or type in the chat) the angle when it is in place. I record 10 s
     at each and keep the CU beaconing (`txdemo`, ch 36, 10 frames/s, normal power).
  3. Finish with the CU back at 0° (a drift check).
- **Why:** the target is ≤ 10° rms in open space; only known angles measure it.
- **Status:** OPEN

### N9 — 2026-12-01 — DoA: a real power cycle of the 8812BU
- **Need:** unplug the 8812BU, wait 30 s, plug it back into the same port; three times, telling me
  each time (or N3's switchable hub, which lets me do it unattended).
- **Why:** the A/B calibration changes between bring-ups in one of four states (FINDINGS "A/B
  calibration across bring-ups"): I measured 19 bring-ups by software (USB reset + full init), but not
  a real VBUS power loss, and not a cold start (the drift over the first 30 min from cold).
- **Note:** after a replug the 8812BU comes back at USB 2; I switch it to USB 3 with
  `build/wsdr_usbmode` (no replug needed).
- **Status:** OPEN

### N10 — 2026-12-02 — Sensing: a walk test (motion at known places)
- **Need:** ~3 minutes in the room with the 8812BU, at a time you tell me: (1) 30 s sitting still
  ~1.5 m in front of it, breathing normally; (2) 30 s walking slowly to and from it (1–3 m); (3) 30 s
  out of the room. Tell me when each starts.
- **Why:** both sensing tests (FINDINGS "Sensing with one 8812BU") so far only measured noise
  floors with nobody moving. This decides whether the passive A/B ratio sees breathing and slow
  motion, and whether the same-adapter tone shows Doppler lines.
- **Note:** the tone part transmits a bare carrier on ch 36 at the lowest RF gain, ~30 s at a time
  (the user approved this test on 2026-12-02), from the BU itself (same-adapter) and from the 8812CU
  (bistatic: its A/B ratio is the quieter Doppler channel, FINDINGS). Each walk segment is then done
  three times (passive, same-adapter tone, CU tone), or once each if time is short.
- **Status:** OPEN

### N11 — 2026-12-03 — Sensing: control and breath-hold (follows N10's first run)
- **Need:** with the CU tone on (gain 0, ch 36, ~2 min): (1) 40 s with nobody in the room; (2) 40 s
  standing still ~1.5 m in front of the BU, breathing normally; (3) 20 s holding your breath, same
  place; (4) 30 s walking slowly to and from the BU (1–3 m). Tell me if the schedule slips.
- **Why:** the first run (FINDINGS "First run with a person in the room") shows a 0.2 Hz rhythm and
  movement bursts but has no empty-room control, and the breath-hold tests whether the rhythm is
  breathing; the walk is the real test of the Doppler line and its direction.
- **Status:** OPEN
