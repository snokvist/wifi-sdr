# SPDX-License-Identifier: GPL-2.0-only
# FM video by IDAC rotation for the 8822B embedded CPU. Plain MIPS16 plus LUI
# (this core has no SEB/SEH/ZEB/ZEH; see FINDINGS "Embedded CPU"). A run list describes one
# field; every sample advances an 8-bit phase index by a signed step (the
# instantaneous frequency, in 1/256 of the write rate) and writes circle[phase],
# a precomputed LSSI word for RF 0x58 (the LO-leak IDAC, LO injection off), to
# the path's LSSI port. One store per sample: the rate is set by the BB store
# (~200 ns, 5 MS/s). Linked at 0x80000230 behind the vendor prologue.
#
# DMEM block at 0x80201000 (host-seeded):
#   +0  magic 0x54585631 ("TXV1")   +4  BB register offset (LSSI port)
#   +8  run list (KSEG address)     +12 run list end (KSEG address)
#   +16 field limit (0 = forever)   +20 t0 (scratch)
#   +24 elapsed us (at the end)     +28 done (1)
#   +32 fields played               +36 elapsed us at the last field end
#   +0x40 circle: 256 words
# Run word: [31:23] samples, [22] 1 = pixel run, [15:0] signed step (const run)
# or [21:0] offset of signed byte steps, one per sample (pixel run; address =
# 0x80000000 + offset: DMEM at 0x200000, IMEM below it).
        .set    noreorder
        .set    mips16

        .macro  LI32 reg, val
        lui     \reg, (((\val) + 0x8000) >> 16) & 0xffff
        addiu   \reg, ((\val) & 0xffff) - (((\val) & 0x8000) << 1)
        .endm

        .text
        .globl  _start
_start:
        LI32    $4, 0x80201000
        lui     $3, 0xb864
        lw      $2, 4($4)
        addu    $16, $3, $2             # s0 = LSSI port
        addiu   $17, $4, 0x40           # s1 = circle
        lw      $2, 0x568($3)
        sw      $2, 20($4)              # t0
        li      $7, 0                   # a3 = phase index
field:
        LI32    $3, 0x80201000
        lw      $4, 8($3)               # a0 = run pointer
run:
        lw      $2, 0($4)               # run word
        addiu   $4, 4
        srl     $6, $2, 23              # a2 = samples
        srl     $3, $2, 22
        li      $5, 1
        and     $3, $5
        bnez    $3, pix
        nop
        sll     $2, $2, 16              # (no SEH on this core: shift pair)
        sra     $5, $2, 16              # a1 = step
cst:    addu    $7, $7, $5
        sll     $3, $7, 24              # (phase & 0xff) << 2, no ZEB
        srl     $3, $3, 22
        addu    $3, $17, $3
        lw      $2, 0($3)
        sw      $2, 0($16)
        addiu   $6, -1
        bnez    $6, cst
        nop
        b       next
        nop
pix:    sll     $2, $2, 10              # offset = low 22 bits
        srl     $2, $2, 10
        lui     $5, 0x8000
        addu    $5, $5, $2              # a1 = step bytes
pl:     lb      $2, 0($5)
        addiu   $5, 1
        addu    $7, $7, $2
        sll     $3, $7, 24              # (phase & 0xff) << 2, no ZEB
        srl     $3, $3, 22
        addu    $3, $17, $3
        lw      $2, 0($3)
        sw      $2, 0($16)
        addiu   $6, -1
        bnez    $6, pl
        nop
next:   LI32    $3, 0x80201000
        lw      $2, 12($3)              # run list end
        subu    $2, $4, $2
        bnez    $2, run
        nop
        # end of field: count it, stamp the time, stop at the limit
        lw      $2, 32($3)
        addiu   $2, 1
        sw      $2, 32($3)
        lui     $5, 0xb864
        lw      $5, 0x568($5)
        lw      $6, 20($3)
        subu    $5, $5, $6
        sw      $5, 36($3)
        lw      $6, 16($3)              # limit
        beqz    $6, field
        nop
        subu    $6, $2, $6
        bnez    $6, field
        nop
        sw      $5, 24($3)
        li      $2, 1
        sw      $2, 28($3)
9:      b       9b
        nop
