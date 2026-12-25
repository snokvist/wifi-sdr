# 8812BU: IQK again after a band change, 2026-12-25

RTL8812BU "AC1200 Techkey" (cut 3) at USB 3, receive only, ambient access points. devourer 9e3b53a with `experiment.patch`; `bc_loop.cpp` brings the
adapter up once and then goes back and forth between two channels, 2-3 s on each. IQK_BC: unset = as devourer does it, 1 = IQK and trx mode after the
tune, 5 = that and a second tune, 6 = as 1 without the IQK's last RF 0xB8 writes, 7 = as 1 with an LCK after it. (2 to 4 were not run.)

| After the tune | Opened on | Changes into 2.4 GHz | Deaf |
|---|---|---|---|
| IQK | 36 | 8 + 2 | 10 |
| IQK | 1 | 7 + 2 | 0 |
| IQK without the 0xB8 writes | 36 | 2 | 2 |
| IQK, tune | 36, 1, 149 | 8, 5, 4 | 0 |
| the devourer branch's code | 36, 1 | 3, 2 | 0 |
| IQK, LCK | 36 | 2 | 0 |

EVM on 36 (raw phy-status byte, the strongest access point's beacons): no IQK -62.2..-64.1 opened on 36, -55.6..-56.0 opened on 1;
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
