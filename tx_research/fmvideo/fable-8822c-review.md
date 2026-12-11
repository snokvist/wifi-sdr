# RTL8822C (RTL8812CU) as an FM video transmitter: source review

Date: 2026-12-11. Source only: no hardware touched, no repo file changed.

Tags: **[S]** stated in the cited source, **[V]** measured earlier on this bench (cited note), **[H]** my
inference, stated nowhere.

Path shorthands:

- `REF/` = `external/devourer/reference/rtl88x2cu/` (the devourer submodule)
- `API-C` = `REF/hal/phydm/rtl8822c/phydm_hal_api8822c.c`
- `IQK-C` = `REF/hal/phydm/halrf/rtl8822c/halrf_iqk_8822c.c`
- `DPK-C`, `GAPK-C`, `TSSI-C`, `RF-C` = `halrf_dpk_8822c.c`, `halrf_txgapk_8822c.c`, `halrf_tssi_8822c.c`,
  `halrf_8822c.c` in the same folder
- `MP` = `REF/hal/phydm/phydm_mp.c`
- `DEV/` = `external/devourer/src/jaguar3/` (commit aa669e8)
- `README` = `tx_research/fmvideo/README.md`, `SPEED` = `tx_research/fmvideo/fable-speed-review.md`

---

## 0. Answer

**The 8822C offers no proven better method. It offers the same method with small gains, and one
high-value lead that is unlikely to work.**

| Rank | Candidate | Benefit if it works | Odds [H] | Settled by |
|---|---|---|---|---|
| 1 | Same IDAC circle through the direct RF window (RF `0x58`, gate `0xDF[4]`) | Small: maybe 6.3 MS/s instead of 5; IDAC full-scale control (`idac_bs`) | Works: ~85 %. Faster than 200 ns: ~50 %. 10 MS/s or more: under 10 % | M1, M2 |
| 2 | NCTL calibration tone as a carrier, FM by its frequency word (`0x1b20[31:20]`) | Large for B/W: real DAC power, any deviation, no 5 MHz ripple. Colour gets worse below ~7.2 MS/s (section 2.1) | Tone holds: ~20 %. With microcode work: ~35 % | M3 |
| 3 | NCTL sequencer as a hardware register writer | None for video (immediate data only) | Low | - |
| 4 | DAC DC-offset trim (DACK registers) as a second vector | Negative: 2 to 4 writes per sample, latched by a state machine | Low | - |
| 5 | `0x1ca4` single-carrier / single-tone test modes | Unknown; on the 8822B the same modes gave a comb | Low | optional row in M3 |
| 6 | DDMA feeding register writes | 7.6 MS/s if a fixed-destination mode existed; none is defined | Very low | optional row in M1 |

No DAC playback, no TX NCO or CFO register and no digital TX DC-offset register exist in the 8822C
sources [S for "not found"].

---

## 1. RF register access and the LO-leak IDAC

### 1.1 How RF registers are written

| Route | Registers | Used for | Delay in vendor code |
|---|---|---|---|
| Direct window | BB `0x3c00 + 4*addr` (path A), `0x4c00 + 4*addr` (path B), 20 bits | Every RF register except `0x00`, read and write | `ODM_delay_us(1)` after each write, all interfaces (`API-C:233-259`, delay at `:252`) [S] |
| Serial port (the code calls it 3-wire, HSSI and PI) | BB `0x1808` (A), `0x4108` (B): address `[27:20]`, data `[19:0]` | RF `0x00` only | 13 us, PCIe and in-firmware builds only (`API-C:262-322`) [S] |

- devourer does the same and adds that the window is a read-only shadow for RF `0x00`
  (`DEV/Halrf8822c.cpp:85-102`, `DEV/RtlJaguar3Device.cpp:1284-1294`) [S].
- **No serial clock or timing register is written anywhere** for this chip. The related switches are:
  - `0x180c[1:0]` / `0x410c[1:0]` = 3 turns "3-wire" on, 0 off (`API-C:2225-2228`, `IQK-C:2645-2646`) [S].
  - `0x1c90[8]` "PI hardware" enable, commented "reset HSSI" (`API-C:94-117`, `:131-142`) [S].
  - `0x1c[31:30]` (A) / `0xec[31:30]` (B): 0 = "PI", 2 = "direct access" (`IQK-C:3110-3130`) [S]. The driver
    selects PI only while an NCTL one-shot runs, so the calibration engine can drive the RF itself
    (`IQK-C:3702-3706`, `GAPK-C:409-431`) [S for the sequence, H for the reason].
- The direct window keeps working with "3-wire" off: the whole IQK writes RF registers through it after
  `0x180c[1:0] = 0` (`IQK-C:2645-2646`, then `_iqk_lok_setting_8822c`, `IQK-C:3211-3272`) [S]. So the window
  is not the serial port [H].
- Evidence that a window write is not always instant or reliable:
  - the 1 us delay above;
  - `_iqk_rf_set_check_8822c` writes, reads back and retries up to 100 times with 10 us pauses, used for RF
    `0xDF` (`IQK-C:2445-2463`, `:2991-2992`) [S];
  - "BB HW does not send 3-wire command automatically when BB setting is changed" (`API-C:171-184`) [S]: the
    BB pushes RF state by itself, which can collide with host writes [H].

### 1.2 The IDAC override exists, same layout as on the 8822B

- Gate and data: `RF 0xDF[4] = 1`, then `RF 0x58` (20 bits), in the vendor reload path
  (`IQK-C:2988-2993`) [S].
- The vendor also uses it as a plain setting: TX gap-K writes `RF 0xDF[4] = 1` and `RF 0x58[19:8] = 0x820`,
  which is I = `0x20`, Q = `0x20` (`GAPK-C:410-411`, `:492-493`) [S].
- Fields: I = `0x58[19:14]`, Q = `0x58[13:8]`, 6 bits each, `0x20` = zero; a result at or below 3 or at or
  above `0x3c` fails (`IQK-C:3642-3645`, `:4021-4032`) [S].
- LO enable is `RF 0x58[1]`, and the MP single tone is still the analog LO (`MP:36-230`) [S].
- **IDAC full scale `idac_bs`:** `RF 0xEF[2] = 1`, `RF 0x33[0] = 0` (5 GHz), `RF 0x08[6:4] = idac_bs`,
  `RF 0xEF[2] = 0` (`IQK-C:3246-3251`). The LOK starts at 4 and raises it until the result is in range
  (`IQK-C:3991-4001`) [S]. A larger value should give a larger circle, so more carrier power than the 8822B's
  fixed range [H].
- `RF 0x57[0] = 0` is written before every LOK (`IQK-C:3253`, `:4034`); meaning not stated [S].
- LUT route as on the 8822B: `RF 0xEF[4] = 1`, `RF 0x33[6:0] = 0x20` (5 GHz), `RF 0x08` I `[19:14]`,
  Q `[9:4]`, `RF 0xEF[4] = 0` (`IQK-C:3284-3294`) [S]. Two writes per step, so the direct route is the one
  to use.
- The 8822E is worse for this: 5-bit fields (`fm-register-research.md`, section 1.2) [S].

### 1.3 What the CPU would write

| Step | Path A | Path B |
|---|---|---|
| Gate, once | CPU `0xB8643F7C` (BB `0x3f7c` = RF `0xDF`): set bit 4 | `0xB8644F7C` |
| Per sample, one `sw` | CPU `0xB8643D60` (BB `0x3d60` = RF `0x58`): `(I<<14) \| (Q<<8) \| low` | `0xB8644D60` |

- `low` = the read-back low byte with bit 1 clear. The register base `0xB8640000` is the one our 8822C code
  already uses (`src/fw/stream8822c.S:70`) [V].
- RF TX mode and gain go through `0x1808`: `(RF0x00 & ~0xf001f) | 0x20000 | gain` (`DEV/RtlJaguar3Device.cpp:1326-1333`) [S].
- **The 8822C needs the BB held in TX.** devourer notes that without PMAC on (`0x1d08[0] = 1`,
  `0x1e70[3:0] = 4`) and the continuous-TX hold (`0x1ca4[2:0] = 1`) the BB drives RF `0x00` back to RX within
  milliseconds (`DEV/RtlJaguar3Device.cpp:1284-1325`) [S]. `notes/tx-feasibility.md` records the CW mode as
  armed but never measured on air [V], so the carrier itself is unverified on this bench.

### 1.4 Could a burst of writes beat 200 ns each?

- On the 8822B the 200 ns is the CPU-to-register bridge, not the serial bus (`SPEED:204-213`) [V].
- The 8822C has the same CPU clock field, `REG_MCUFW_CTRL 0x80[13:12]`
  (`REF/hal/halmac/halmac_bit_8822c.h:1349-1359`) [S]. No faster setting is documented.
- The only timing we have: the marker loop (one register read, three DMEM accesses, one branch) runs at
  5.33 M/s on the 8822C against 4.2 M/s on the 8822B (`notes/cu-custom-code.md`) [V]. If the bridge scales
  the same way, a write costs about 158 ns, which is 6.3 MS/s [H]. A BB or RF-window write from the 8822C
  CPU has never been timed.
- At 6.3 MS/s the chroma alias moves from 1.42 to 2.72 MHz and the ripple from 5 to 6.3 MHz. That is an
  improvement, not a cure.
- Whether the IDAC follows a window write at once, or only after the 1 us the vendor waits, is unknown [H].

---

## 2. Digital tone and frequency sources

### 2.1 NCTL calibration tone (IQK engine): the one lead with a large payoff

- **Frequency word:** `0x1b20[31:20]` and `0x1b24[31:20]`, written as `(tone_index << 20) | 0x00040008` and
  `| 0x00060008` (`IQK-C:4338-4346`, `:4381-4382`, `:4465-4466`) [S].
- **Step size:** index `0x08 | (i << 4)` is labelled 1.25, 3.75, 6.25 ... 36.25 MHz, and `0xff8 - (i << 4)`
  the negative side (`IQK-C:4559-4561`, `:4601-4603`). So one index step is 156.25 kHz, 12 bits two's
  complement [H from S].
- **Amplitude:** `0x1bcc[5:0]`, called "ItQt": `0x00` = 0 dB, `0x09` = "shift 1 bit" (-6 dB), `0x3f` = path
  off (`DPK-C:687`, `:700`, `:1423`; `IQK-C:2415-2422`). It reads as a 3-bit shift per rail [H].
- **Routing bits:** `0x1b20[31:30]` "CFIR to TX" (`DPK-C:541`), `0x1b20[25]` DPD bypass (`DPK-C:1421`),
  `0x1bcc[13]` "DPD input = single tone / OFDM" (`IQK-C:4253-4264`; the function is never called) [S].
- **How the vendor starts it:** a one-shot. TX-IMR check: `0x1b0c = 0x3000`, `0x1b1c = 0xA2193C32`,
  `0x1b15 = 0`, the two tone words, `0x1b2c = 7`, `0x1b38 = 0x1b3c = 0x40000000`, `0x1bcc = 0x0f` or `0x09`,
  then `0x1b34 = 0x801`, `0x800`, wait 1 ms, read power through `0x1bd4` / `0x1bfc` (`IQK-C:4355-4417`) [S].
  The TX-IMR test is commented out; the RX-IMR twin is reachable through the IQK debug hook
  (`IQK-C:4672-4673`) [S].
- **Can it be held?** Nothing in the source says so. It is the same engine generation that held no tone on
  the 8822B in four attempts (`tx_research/LOG.md`, "IQK tone-engine test") [V]. Odds about 20 % [H].
- **What is new on the 8822C:** the engine's program is visible and writable. The driver loads 692
  16-bit words through `0x1b80` ("nctl_8822C_20180626_wi_iqk_dpk_v1_driver", `IQK-C:1018-2406`; devourer
  `Halrf8822c::nctl`, `DEV/Halrf8822c.cpp:112`) [S]. My partial reading [H]: high byte = an engine register,
  low byte = data; `0xe2xx` = call, `0x0001` = return, `0x30xx` = jump; the tone sweep shows as
  `6c10 6d0f`, `6c24`, `6c44` ... `6cf0` (index -240 to +240). A program that starts the tone and does not
  stop it is a reverse-engineering task of days, not hours.
- **Would it carry video FM?** One 32-bit write per sample sets the frequency, at the same 5 to 6.3 MS/s.
  - Deviation: 8 MHz peak to peak is 51 index steps, about 2.7 IRE per step; dithering can hide that. The
    RTL8922 work did exactly this with a 250 kHz step (`fm-register-research.md`, section 3.5) [S].
  - The hold is on frequency, not on phase, so the 5 MHz ripple goes and goggles should lock at any level [H].
  - **Colour gets worse at these rates.** Today each write is a phase step, an impulse in frequency, so the
    3.58 MHz chroma and its 1.42 MHz alias come out equal. A frequency hold weights them by sinc: at
    5 MS/s the chroma is x0.35 and the alias x0.87, alias 8 dB above chroma; at 6.3 MS/s x0.55 against
    x0.72. Colour needs more than 7.2 MS/s on this route [H].
  - Phase continuity across an index write is unknown [H].

### 2.2 DPK

- Runs as NCTL one-shots: command `(0x14..0x1d) << 8 | 0x48` to `0x1b00`, then `+1`, poll `0x2d9c == 0x55`,
  about 6 ms each (`DPK-C:543`, `:647-718`) [S].
- The driver sets no stimulus frequency; the microcode generates it. Nothing to set or hold from outside [S].
- Its outputs are gain scalars and predistortion coefficients (`DPK-C:1045-1162`) [S]. Not a source.

### 2.3 TX gap-K

- NCTL command `0xd18` / `0xd19` (path A), `0x1b2c[7:0] = 0x18`, `0x1bcc[7:0] = 0x2d`, poll `0x2d9c`
  (`GAPK-C:413-430`) [S]. Same one-shot pattern; results are 4-bit gain offsets.
- Its only use here is as the proof that the vendor writes the IDAC override directly (section 1.2).

### 2.4 DACK: a DC offset at the DAC, but not a live one

- Value: 8 bits per DAC, `0x80` = zero. Path A I-DAC = `0x18bc[31:28]` (low nibble) + `0x18c0[3:0]` (high
  nibble); Q-DAC = `0x18d8[31:28]` + `0x18dc[3:0]`; manual bit `0x18bc[19]` / `0x18d8[19]`. Path B:
  `0x41bc`, `0x41c0`, `0x41d8`, `0x41dc` (`RF-C:506-519`, `:584-600`) [S].
- It is loaded by a sequence with millisecond waits and a poll until `0x2824[26:19]` equals the value
  (`RF-C:994-1014`) [S]. That reads as a latched calibration parameter [H].
- Even if it were live, one vector costs two to four writes. Worse than RF `0x58` in every respect.
- `0x1868` is the ADC offset (RX), and `0x189c[17:8]` the TSSI detector offset (`TSSI-C:915`) [S]. Neither
  reaches the TX output.

### 2.5 TSSI

- Sends PMAC packets (`0x1d08[0]`, `0x1ca4[0]`, `0x1e70`) and reads a power detector
  (`TSSI-C:982-1081`) [S]. No tone.

### 2.6 MP modes and PMAC

- Single tone: RF `0x58[1]`, the LO (`MP:36-230`) [S].
- `0x1ca4[2:0]`: 1 = continuous TX, 2 = single carrier (`MP:299-333`,
  `REF/hal/phydm/phydm_pmac_tx_setting.c:51-125`) [S]. The enum's single-tone value 4 is not used for
  Jaguar3, and no tone-index register for it appears [S]. On the 8822B the matching `0x914` modes gave a
  comb and no clean steering [V].
- PMAC builds packets from a rate and a length; no host payload or sample port [S].

### 2.7 TX IQ compensation

- Wideband: 17 complex CFIR taps through `0x1bd8`, selected by `0x1b20[31:30]` (`IQK-C:2996-3030`) [S].
- Narrowband: one word each, `0x1b38` (TX) and `0x1b3c` (RX), unity `0x40000000`, chosen by `0x1b20[26]`
  (`IQK-C:2997-3006`) [S].
- Both multiply TX samples. With no sample source they move nothing, and with a held tone the frequency
  word is the better control.

### 2.8 Not found [S]

- A TX NCO, CFO or phase register.
- A digital TX DC-offset register in the BB.
- A DAC test mode, sample RAM or playback pointer.

---

## 3. Anything else in Jaguar3

- **CPU:** 1.27 x the 8822B's loop rate [V]; same clock-select field [S]. Covered in 1.4.
- **DDMA:** six channels at `0x1200..0x1258`. Control bits: OWN 31, IDMEM_ERR 30, CHKSUM_EN 29,
  DA_W_DISABLE 28, CHKSUM_STS 27, **DDMA_MODE 26**, RESET_CHKSUM_STS 25, CHKSUM_CONT 24, length `[17:0]`
  (`REF/hal/halmac/halmac_bit_8822c.h:7533-7544`) [S].
  - No fixed-destination mode is defined, and no halmac C file uses DDMA_MODE [S].
  - A copy increments the destination, so aimed at `0x18643D60` it would write RF `0x58`, `0x59`, `0x5a` ... [H].
  - For scale: the 8822B DDMA moves a word in about 132 ns (32 KB in 1084 us, `README:78-80`) [V], which
    would be 7.6 MS/s. Only bit 26 could make that usable, and that is a guess.
- **Register-list engines:**
  - halmac `cfg_parameter` is a list executed by the vendor firmware, so it is CPU code and no faster [S for
    existence, H for speed].
  - The NCTL sequencer is real hardware that writes registers from a stored program (2.1). It carries
    immediate data only, so it can loop a fixed pattern, not play a picture [H]. During LOK it drives the
    IDAC itself through "PI" (`IQK-C:3702-3706`) [H], so a constant IDAC tone at its own clock may be
    possible. That would not be video.
- **Porting costs on the 8812CU** [V, `notes/cu-custom-code.md`]:
  - EP0 transfers above 4 bytes hang the chip, so frames must be staged by bulk-OUT into TXFF and copied by
    DDMA (both work on the 8822C).
  - USB 2 only: 44.7 MB/s measured, enough for 1.9 MB/s of frames.
  - The Jaguar3 runtime thread must stay off (`tuning.j3_runtime_thread = false`); it rewrites IGI.

---

## 4. Measurements, in order

All RF runs: channel 161, bursts of 2 s or less, TX gain 0, RX on the second adapter at 20 MS/s.

### M1. Bus timing on the 8822C CPU (no RF at all)

Port `src/fw/txbench8822b.S` to the 8822C loader. 1,000,000 `sw` each, timed with `REG 0x568`:

| Row | Target | Value written |
|---|---|---|
| a | CPU `0xB8641BCC` (BB `0x1bcc`) | its read-back |
| b | CPU `0xB8643D60` (RF `0x58` A, gate off) | its read-back |
| c | CPU `0xB8644D60` (RF `0x58` B, gate off) | its read-back |
| d | a MAC scratch register | constant |
| e, optional | DDMA of 64 bytes TXFF to DMEM with CTRL bit 26 set | compare the landing pattern with bit 26 clear |

- Rows b and c: read the word back after the loop to confirm the window took the writes.
- Result: ns per write. 200 ns means the 8822C brings no rate gain. Under about 160 ns means go on to M2.
  Under 140 ns (above 7.2 MS/s) also reopens colour on the frequency-word route.

### M2. IDAC circle tone (one 2 s burst)

1. Arm as devourer's `StartCwTone(0)`: `0x1d58[11:3] = 0x1ff`, `0x1d08[0] = 1`, `0x1e70[3:0] = 0` then `4`,
   `0x1c3c[0] = 1`, `0x1a00[1:0] = 0`, `0x1a00[3] = 1`, `0x1ca4[2:0] = 1`,
   `0x1808 = (RF0x00 & ~0xf001f) | 0x20000`.
2. Leave RF `0x58[1]` clear. Read `v0` = BB `0x3d60`; `low = v0 & 0xfd`.
3. BB `0x3f7c` bit 4 = 1; read it back.
4. First 0.5 s, from the host: alternate `0x3d60` between `(0x20<<14)|(0x20<<8)|low` and
   `(0x30<<14)|(0x20<<8)|low` at about 1 kHz.
5. Next 1.5 s, on the chip: a 16-point circle, radius 14 codes around (`0x20`, `0x20`), one `sw` to
   `0xB8643D60` per point.
6. Stop: gate off, `v0` back, then the `StopCwTone` sequence.

Read from the capture:

- Step 4: does the carrier follow the gate and the code (the 8822B needed the gate), and the 10 to 90 % rise
  time. One or two samples at 20 MS/s means the window is instant.
- Step 5: one line at `1/(16*T)`. 312.5 kHz means T = 200 ns; 396 kHz means 158 ns. The hold images at
  `1/T - f` give T a second time.
- Level over the floor, against the 8822B's 42.7 dB at gain 0 (`README:40`).
- Optional third 0.5 s segment: `idac_bs` = 4, 5, 6, 7 through RF `0xEF[2]` / `0x33[0]` / `0x08[6:4]`
  (section 1.2); tone level per value.

### M3. NCTL tone: is it there, does it hold, does it steer

- **3a, passive, no new TX code:** capture channel 161 while the 8812CU runs its normal bring-up on that
  channel. The IQK transmits its tone sweep. Read the tone frequencies (checks the 156.25 kHz step),
  each tone's length and its level at 1 m. If nothing is visible above the floor the route is too weak
  to chase at this distance; repeat closer before dropping it.
- **3b, hold:** after devourer's `macbb()`, `bb_for_dpk_setting()`, `afe_setting(true)`, `txk_setting(A)`:
  `0x1b00 = 0x8`, `0x1b0c = 0x3000`, `0x1b1c = 0xA2193C32`, `0x1b15 = 0`, `0x1b20 = 0x00840008`,
  `0x1b24 = 0x00860008` (index 8, +1.25 MHz), `0x1b2c = 7`, `0x1b38 = 0x1b3c = 0x40000000`, `0x1bcc = 0x09`,
  `0x1b34 = 0x801` then `0x800`. Hold 1.5 s, then restore and `afe_setting(false)`.
  Read: a line at +1.25 MHz, and for how long.
- **3c, steer, only if 3b shows a tone longer than a few ms:** same arming, then the host alternates
  `0x1b20` between `0x00840008` and `0x01040008` (index `0x10`, +2.5 MHz) at about 1 kHz with no new
  one-shot. Read: does the line move without a re-trigger, and is the phase continuous across each change.
- Optional row: `0x1ca4[2:0] = 2`, then `4`, with PMAC on as in M2 step 1, 1 s each. Read: a clean line or
  the 8822B's comb.

### What each result means

| Result | Meaning |
|---|---|
| M1 = 200 ns | Stay on the 8822B. The 8822C adds porting work and USB 2 for no gain, unless M3 holds |
| M1 near 158 ns, M2 clean | The 8822C is a modest upgrade: alias at 2.72 MHz, ripple at 6.3 MHz, `idac_bs` for power |
| M3b holds and M3c steers cleanly | A real-DAC FM carrier: B/W at full deviation and power; colour only if M1 is under 140 ns |
| M3b shows a millisecond burst only | Closed at register level; what remains is rewriting the NCTL microcode (section 2.1) |

---

## Outcome on hardware (2026-12-11)

8812CU on USB 2 transmitting on ch 161; RX an 8812BU at 20 MS/s, about 1 m. The owner then dropped the 8822C route.

- **M1 (`wsdr_cu rfrate`):** 262.5 ns per CPU store, the same to RF `0x58` through the direct window `0x3d60`,
  through the 3-wire port `0x1808` and to a plain BB register `0x1d70` (160,000 stores each). It is the CPU's
  register bus, and it is slower than the 8822B's 200 ns. The IDAC route is worse here; M2 was not run.
- **M3b (`wsdr_cu nctltone`):** one line, 5.89 ms long (on and off within about 2 us), then nothing for the rest
  of the 1.5 s hold. Flat amplitude, clean phase, no image above -30 dBc. A second Fable pass over the captures
  and the vendor source found:
  - `0x1b34` bit 0 is the engine's PSD one-shot (`halrf_psd.c`), a fixed-length measurement; nothing found holds it.
    Where the 5.89 ms comes from is not settled (candidates: `0x1b1c` fields, the `0x1be4`/`0x1be8` table that DPK
    sets with the comment "one-shot 6ms").
  - The tone index is `0x1b2c[11:0]`, not `0x1b20[31:20]`: the shot wrote 7 there and the line sits at
    7 x 156.25 kHz (plus the two cards' -20.6 kHz LO offset: +1.0730 MHz on the RX). So M3c (`--steer`, toggling
    `0x1b20`) tested nothing.
  - As armed the RF was not in TX mode: 85 counts, against about 21,400 for the chip's own bring-up carrier with
    the PA on. The bring-up's own tone sweeps (index +-12, +-28, +-60) confirm the 156.25 kHz step, and it switches
    tones with no gap, so `0x1b2c` probably steers live.
  - The NCTL program (692 words) is byte writes with immediate data and waits: nothing the CPU cannot do.
- **Not tested, for whoever comes back to this:** steering `0x1b2c` inside a shot and re-firing shots back to
  back; which register sets the shot length; a held tone through the normal TX chain with `0x1bcc[13]` (DPD input
  = single tone). Even if all of them work, the best case is black-and-white FM at 3.81 MS/s with 8 MHz
  deviation and no hold ripple; colour is out (chroma 24 dB under its own alias at that rate).
