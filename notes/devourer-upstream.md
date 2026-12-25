# What here could go to devourer

Compared on 2026-12-25 with devourer 9e3b53a (then upstream's master), by reading both trees; nothing of it was run for this list.

Already there, from this repo's work: the RX DFIR by width (#497), the optional Jaguar3 runtime thread (#498), 5 GHz channels 65 to 99
(#501), the RF18 re-latch (#582), the antenna switch and RF18 band bits on a band change (#612), the CCK block after a 5 GHz narrowband tune (#615), the wait for the LCK's end before the IQK
(8822B, #651; not in the pin yet), among others.

## Sent, not merged yet
- **IQK again on a band change, and a tune after it** (8822B; OpenIPC/devourer#613's first point). OpenIPC/devourer#650. FINDINGS "The band of the bring-up".
- Not sent, waits for #650: a `FastRetune` hop into the other band with that band's saved IQK, opt-in (`feature/jaguar2-hop-iqk`). 1 to 2 dB of TX EVM on
  2.4 GHz, next to nothing on 5 GHz, for 8 ms a hop (about 70 ms for the first one into a band).
- **USB 2 to USB 3 switch for the 8812BU**, opt-in as the 8852C's (#619, by agustinglez). OpenIPC/devourer#649. The sequence is the vendor's
  `set_usb_mode_88xx`, the same writes as in `src/usbmode.cpp`. As the vendor's driver, it switches only with a valid efuse that allows it (logical
  0x06 bit 7); `usbmode.cpp` does not ask.

## Candidates
1. **LA capture docs: the 8822C / 8822E high dword is not the second antenna.** `docs/la-capture.md` and `tools/la_decode.py` say it
   is the second RX path; it is path A before its filter (FINDINGS "8822C: both antennas"). `dma_type 4` has both antennas, on the 8822B as well. The doc's
   note on the leakage "on both RX paths" compares one antenna with itself.
2. **LA readback in blocks on the 8822B.** `LaCapture::readback` makes two 4-byte reads a sample: 1.22 s for the whole ring on USB 3.
   `Reg::sram_read` takes 12.5 ms (504-byte reads there, 4096 at USB 2). Not on the 8822C: a 4 KiB read hung it until it was
   replugged (`notes/cu-custom-code.md`). The 8821C and 8814A are not tried.
3. **No USB 3 link sleep on the 8822B** (0xFF08 bits 3 and 4, FINDINGS "USB 3 link sleep"). devourer clears the 8814A's (0xF008). Needs a
   measurement with packets first, ours are of the I/Q stream; and the bits have to be set back at close (a phone's battery).
4. **Link speed when the kernel does not give it** (`superspeed_link` in `src/session.cpp`, by Jordan Peck: Android with kernel 4.9). devourer takes
   an unknown speed for less than USB 2: 64-byte bulk packets in `usb_bulk_mps`, so more padding than needed; no failure known from it.

## Stays here
- The on-chip programs and their loaders, the C2H stream, Receiver, recording, SoapySDR, web, FM video, MediaTek.
- The RX-DMA stall's recovery, unless devourer's packet receive is shown to stall too (`rxdemo` on a port that stalls would show it).
