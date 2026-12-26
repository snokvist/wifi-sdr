# MediaTek MT7922 and MT7921 as raw-I/Q radios

The kernel module, the program on the card, the findings and the open ideas live in
[`mediatek/`](../mediatek/) (until 2026-12-26 the repository mt-wifi-sdr), a fork of unstablerobotgf/mt7922-sdr:

- [STATUS.md](../mediatek/STATUS.md): what works
- [FINDINGS.md](../mediatek/FINDINGS.md): measurements and reasons
- [ROADMAP.md](../mediatek/ROADMAP.md): open ideas with sources
- [CLAUDE.md](../mediatek/CLAUDE.md): building on Ubuntu 7.0 and the rules for the card

**Here:** what uses the card through `/dev/mt7921_sdr`: `src/receiver_mt7922.cpp` (`wsdr::Receiver`), `src/mt_chip.h` (gain steps),
the SoapySDR module (`src/soapy/SoapyWsdr.cpp`, the only one for these cards) and `evidence/mt7922/`. `src/mt7921_sdr_ioctl.h`
only includes `mediatek/driver/mt7921_sdr_ioctl.h`.

**Bench rule:** SDR mode takes the PC's Wi-Fi and Bluetooth away until `sdr-down.sh`, so only with the owner's OK.

The first trial of 2026-12-17 and the comparison with the 8812BU of that time are in this file's older version:
`git show 48606b1:notes/mt7922-sdr.md`.
