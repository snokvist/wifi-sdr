# STATUS

_Last updated: 2026-12-26. What works, with rates and limits: the table in [README.md](README.md). Why: [FINDINGS.md](FINDINGS.md).
What happened when: [LOG.md](LOG.md). The first two days' phase-by-phase record with its evidence: [REPORT.md](REPORT.md)._

## Where things stand
- **Receive:** RTL8812BU, RTL8812CU, RTL8812EU over USB; MediaTek MT7922 and MT7921 over PCIe through the
  kernel module in `mediatek/`. All of them through `wsdr::Receiver` and the SoapySDR module. The 8812BU also in a browser (`web/`),
  and as an rtl_tcp server (`wsdr_tcp`, USB 2 rates).
- **Transmit:** any I/Q on the MT7922, and on the MT7921 at 5745 and 5180 to 5240 MHz (`Receiver::tx_start`, the Soapy module's TX channel); not while receiving. The 8812BU sends analog FM video as
  a test source (`wsdr_vtx`). The Realtek chips have no path for arbitrary I/Q (`notes/tx-feasibility.md`),
  only a rough copy inside Wi-Fi packets (`tools/shape_ht40.py`).
- **devourer** (chip bring-up) is the pinned submodule, at upstream's master of 2026-12-26 (14b1642).

## Bench (2026-12-25)
| Adapter | USB id | Where | Link |
|---|---|---|---|
| RTL8812BU "AC1200 Techkey" | 0bda:b812 | 2-1 (at USB 2 the same port is 1-1), xHCI 65:00.3 | USB 3 once switched, see below |
| RTL8812CU | 0bda:c812 | 7-1, xHCI 67:00.4 | USB 2 only (its efuse) |

- An 8812BU is at USB 2 after plugging in. `build/wsdr_usbmode --bus 1 --port 1 --to 3` switches it (README "What works").
- `rtw88` must stay away from the adapters (`tools/rtw88_guard.sh`). The udev rule `70-wsdr.rules` is installed.
- Several sessions share the adapters: take the lock first (`tools/coord.sh`, [coord/README.md](coord/README.md)), and check with
  `fuser -v /dev/bus/usb/BUS/DEV` that no program has the adapter open.

## Open
- **8812BU, calibration after a band change:** RX EVM on 5 GHz is 3 to 4 dB worse after a session opened on 2.4 GHz (two adapters, one model). Sending
  too, and sending on 2.4 GHz itself is 7 dB worse (measured on one of them). Most of it is a calibration that fails in every open on 2.4 GHz (fix:
  OpenIPC/devourer#651), the rest the other band's IQK (OpenIPC/devourer#650). It did not fail on a TP-Link T3U on another computer. FINDINGS "The
  band of the bring-up". Both fixes are in the pin since 2026-12-26 (the I/Q stream with them: LOG 2026-12-26).
- **8812BU, USB 3:** no front end but wsdr-studio switches the adapter by itself. devourer has an opt-in switch (OpenIPC/devourer#649), not used here.
- **The RX-DMA stall** on some USB 3 ports: recovered from, cause not known (FINDINGS "The RX-DMA stall").
- **8812CU / 8812EU below 20 MHz:** devourer has 5 and 10 MHz widths for them, this repo does not use them (FINDINGS "Narrowband widths").
- **Two adapters:** a cold-start crystal offset and two hosts are not measured ([NEEDS.md](NEEDS.md) N6).
- **What could go to devourer:** [notes/devourer-upstream.md](notes/devourer-upstream.md).
- Hardware and decisions waiting for a person: [NEEDS.md](NEEDS.md).
