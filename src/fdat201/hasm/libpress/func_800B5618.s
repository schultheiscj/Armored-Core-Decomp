# Hand-written assembly: Psy-Q libpress (VLC.OBJ), DecDCTvlc, the MDEC bitstream decoder, and its saved state.
# Restored as source: no C produces it. Identified by its bytes against the Psy-Q 3.7/4.0 library signatures; the
# object starts in func_800B55E4.s (the size word and DecDCTvlcSize). It uses `add`/`addi`/`sub` (GCC only emits
# the non-trapping forms), `bgez $zero` as an unconditional branch, $at as a scratch register, mtc0 to the status
# register, no stack frame, and keeps its state in .text behind the code. Assembled inside ASM_SOURCE's
# `.set noat` / `.set noreorder`: every instruction below is one retail word (VLC_REFILL is seven), and the ones
# indented by a space sit in delay slots.
#
# int DecDCTvlc(u_long *bs, u_long *buf);        (func_800B5618 to the rest of the tree)
#
# Turns one frame of a movie's bitstream (`bs`, 16-bit words, most significant bit first) into the run-level codes
# the MDEC takes (`buf`), stopping after a block once the limit set by DecDCTvlcSize is passed.
#   returns 0: the frame is finished;
#   returns 1: the limit was reached; the state is in D_800B5958 and a call with bs == 0 goes on from it into the
#              output pointer saved there (the new call's `buf` is ignored).
# There is no error return.
# The movie code calls it as func_800B5618(frame, buf) and never resumes.
#
# Input:   +0 size, +2 0x3800 (both copied to the output: the MDEC's command word), +4 quantizer scale,
#          +6 version (2, or 3 and up for Huffman-coded DC differences), +8 the bit stream.
# Output:  the two header words, then per block (quantizer << 10 | DC), the block's run-level codes and
#          VLC_EOB; at the end of the frame 65 more VLC_EOB.
#
# Registers:
#   $a0  bs: the next input word                     $a1  buf: the last word written (advanced before a block's DC,
#   $a2  D_800BEB58, the 13-bit code table                and after each code inside one)
#   $a3  D_800CEB58, the table for codes that        $t4  quantizer scale << 10
#        open with eight zero bits                   $t5  0 for version 2; else the block's place in its macroblock,
#   $v0  the bit window: the next bits, from             1 to 6 (Cr, Cb, then four Y)
#        bit 31 down                                 $t6  where the output meets the limit
#   $v1  how many of the window's low 16 bits        $t7, $t8, $t9  the DC predictors of blocks 1, 2 and 3-6
#        are used up (0 to 15)                       $t0-$t3, $at  scratch
#
# D_800BEB58 holds 8192 entries of two words, indexed by the window's top 13 bits: word 0 is a run-level code << 16
# | the bits to consume, word 1 a second and a third code (low and high half) when the same 13 bits hold them too.
# Word 0 is zero for the long codes, which are looked up again in D_800CEB58 (one word per entry, same layout as
# word 0) by the 9 bits after their eight zero bits. In front of D_800BEB58 sit the two DC tables of version 3,
# 256 entries by the window's top 8 bits: u16 code length, u16 length of the difference that follows.
# (The library's names for the two tables are not established; they are kept as splat's D_ symbols.)

# Codes in the tables and in the output.
.set VLC_EOB,        0xFE00     /* end of block */
.set VLC_ESCAPE,     0x7C1F     /* (tables only) the next 16 bits are the run-level code itself */

# The 10 bits that end a frame where a block's DC would start.
.set VLC_END_V2,     0x1FF
.set VLC_END_V3,     0x3FF

# The DC tables, from D_800BEB58.
.set VLC_DC_CHROMA,  -0x400
.set VLC_DC_LUMA,    -0x800

# The input's header.
.set VLC_BS_SIZE,        0x0
.set VLC_BS_MAGIC,       0x2
.set VLC_BS_QUANT,       0x4
.set VLC_BS_VERSION,     0x6
.set VLC_BS_BITS,        0x8
.set VLC_BS_HEADER_SIZE, 0xC        /* with the first two words of bits, which fill the window */

# The saved state, D_800B5958.
.set VLC_ST_BS,          0x00
.set VLC_ST_OUT,         0x04
.set VLC_ST_WINDOW,      0x08
.set VLC_ST_USED,        0x0C
.set VLC_ST_QUANT,       0x10
.set VLC_ST_BLOCK,       0x14
.set VLC_ST_DC_CR,       0x18
.set VLC_ST_DC_CB,       0x1C
.set VLC_ST_DC_Y,        0x20
.set VLC_ST_SIZE,        0x24

# After bits were taken from the window ($v0 shifted, their count added to $v1): once 16 or more are used up, puts
# the next input word under the bits that are left.
.macro VLC_REFILL tmp
    andi       $at, $v1, 0x10
    beqz       $at, 1f
     andi      $v1, $v1, 0xF
    lhu        \tmp, 0x0($a0)
    addi       $a0, $a0, 0x2
    sllv       \tmp, \tmp, $v1
    or         $v0, $v0, \tmp
1:
.endm

glabel DecDCTvlc
alabel func_800B5618                            /* splat's name: what fdat201.c and the unmatched asm call */
    lui        $t0, %hi(.Lvlc_size)
    addiu      $t0, $t0, %lo(.Lvlc_size)
    lui        $a2, %hi(D_800BEB58)
    addiu      $a2, $a2, %lo(D_800BEB58)
    lui        $a3, %hi(D_800CEB58)
    addiu      $a3, $a3, %lo(D_800CEB58)
    bnez       $a0, .Lvlc_new_frame
     lw        $t1, 0x0($t0)                    /* the limit, in 16-bit codes */

    /* bs == 0: go on from the saved state, with the limit counted from the saved output pointer */
    lui        $t0, %hi(D_800B5958)
    addiu      $t0, $t0, %lo(D_800B5958)
    lw         $a0, VLC_ST_BS($t0)
    lw         $a1, VLC_ST_OUT($t0)
    lw         $v0, VLC_ST_WINDOW($t0)
    lw         $v1, VLC_ST_USED($t0)
    lw         $t4, VLC_ST_QUANT($t0)
    lw         $t5, VLC_ST_BLOCK($t0)
    lw         $t7, VLC_ST_DC_CR($t0)
    lw         $t8, VLC_ST_DC_CB($t0)
    lw         $t9, VLC_ST_DC_Y($t0)
    add        $t1, $t1, $t1
    bgez       $zero, .Lvlc_codes               /* (a block's DC was the last thing written) */
     add       $t6, $a1, $t1

.Lvlc_new_frame:
    add        $t5, $zero, $zero
    add        $t7, $zero, $zero
    add        $t8, $zero, $zero
    add        $t9, $zero, $zero
    add        $t1, $t1, $t1
    add        $t6, $a1, $t1                    /* buf + limit * 2 bytes */
    lhu        $t0, VLC_BS_SIZE($a0)
    lhu        $t1, VLC_BS_MAGIC($a0)
    lhu        $t4, VLC_BS_QUANT($a0)
    lhu        $t2, VLC_BS_VERSION($a0)
    lhu        $v0, (VLC_BS_BITS + 0)($a0)
    lhu        $v1, (VLC_BS_BITS + 2)($a0)
    addi       $t2, $t2, -0x3
    bltz       $t2, .Lvlc_header_done
     sll       $t4, $t4, 10
    addi       $t5, $zero, 0x1                  /* version 3: this is block 1 */
.Lvlc_header_done:
    addi       $a0, $a0, VLC_BS_HEADER_SIZE
    sll        $v0, $v0, 16
    or         $v0, $v0, $v1                    /* the window: 32 bits, none used */
    or         $v1, $zero, $zero
    sh         $t0, 0x0($a1)
    sh         $t1, 0x2($a1)
    addi       $a1, $a1, 0x2

    /* A block starts: its DC, or the end of the frame. */
.Lvlc_block:
    beqz       $t5, .Lvlc_dc_v2
     srl       $t0, $v0, 22                     /* the next 10 bits */

    /* Version 3: a Huffman code for the length of a difference, then the difference from the last DC of this
       kind of block. */
    xori       $at, $t0, VLC_END_V3
    beqz       $at, .Lvlc_end
     addi      $a1, $a1, 0x2
    addi       $at, $t5, -0x3
    bltz       $at, .Lvlc_dc_lookup
     addi      $at, $a2, VLC_DC_CHROMA          /* blocks 1 and 2 */
    addi       $at, $at, (VLC_DC_LUMA - VLC_DC_CHROMA)
.Lvlc_dc_lookup:
    srl        $t0, $v0, 24
    sll        $t0, $t0, 2
    add        $t0, $t0, $at
    lhu        $t1, 0x0($t0)                    /* the code's length */
    lhu        $t2, 0x2($t0)                    /* the difference's length */
    and        $t0, $zero, $zero
    beqz       $t2, .Lvlc_dc_no_diff            /* no bits: the difference is 0 */
     sllv      $v0, $v0, $t1
    addi       $at, $zero, 0x20
    sub        $at, $at, $t2
    srlv       $t0, $v0, $at                    /* the difference's bits */
    bltz       $v0, .Lvlc_dc_diff_done          /* first bit set: they are the value */
     sllv      $v0, $v0, $t2
    addi       $t3, $zero, -0x1
    srlv       $t3, $t3, $at
    sub        $t0, $t0, $t3                    /* else the value is negative: bits - (2^length - 1) */
.Lvlc_dc_diff_done:
    add        $v1, $v1, $t2
.Lvlc_dc_no_diff:
    add        $v1, $v1, $t1
    VLC_REFILL $t1
    addi       $at, $t5, -0x2
    bgtz       $at, .Lvlc_dc_y
     add       $t1, $t9, $t0
    beqz       $at, .Lvlc_dc_cb
     add       $t1, $t8, $t0
    add        $t1, $t7, $t0                    /* block 1 */
    bgez       $zero, .Lvlc_dc_store
     add       $t7, $t7, $t0
.Lvlc_dc_cb:
    bgez       $zero, .Lvlc_dc_store            /* block 2 */
     add       $t8, $t8, $t0
.Lvlc_dc_y:
    add        $t9, $t9, $t0                    /* blocks 3 to 6 */
.Lvlc_dc_store:
    sll        $t1, $t1, 2
    andi       $t1, $t1, 0x3FF
    or         $t1, $t4, $t1
    addi       $t5, $t5, 0x1                    /* the next block, 1 again after 6 */
    addi       $at, $t5, -0x7
    bnez       $at, .Lvlc_dc_done
     sh        $t1, 0x0($a1)
    bgez       $zero, .Lvlc_dc_done
     addi      $t5, $t5, -0x6

    /* Version 2: the DC is the 10 bits themselves. */
.Lvlc_dc_v2:
    xori       $at, $t0, VLC_END_V2
    beqz       $at, .Lvlc_end
     addi      $a1, $a1, 0x2
    sll        $v0, $v0, 10
    addi       $v1, $v1, 0xA
    VLC_REFILL $t1
    or         $t0, $t4, $t0
    sh         $t0, 0x0($a1)

    /* The limit is only checked here, between a block's DC and its codes. */
.Lvlc_dc_done:
    subu       $at, $a1, $t6
    bgez       $at, .Lvlc_suspend
     addi      $a1, $a1, 0x2

    /* The block's run-level codes: up to three for each look at the window's top 13 bits. */
.Lvlc_codes:
    srl        $t0, $v0, 19
    sll        $t0, $t0, 3
    add        $t0, $t0, $a2
    lw         $t1, 0x0($t0)
    nop
    bnez       $t1, .Lvlc_codes_short
     andi      $at, $t1, 0xFF                   /* the bits to consume */
    /* a long code: drop its eight zero bits and look the next 9 up in the second table */
    sll        $v0, $v0, 8
    addi       $v1, $v1, 0x8
    VLC_REFILL $t0
    srl        $t0, $v0, 23
    sll        $t0, $t0, 2
    add        $t0, $t0, $a3
    lw         $t1, 0x0($t0)
    add        $t3, $zero, $zero                /* no second or third code */
    bgez       $zero, .Lvlc_codes_found
     andi      $at, $t1, 0xFF
.Lvlc_codes_short:
    lw         $t3, 0x4($t0)                    /* the second and third codes */
.Lvlc_codes_found:
    sllv       $v0, $v0, $at
    add        $v1, $v1, $at
    VLC_REFILL $t0
    /* the first code; the store in the delay slot is skipped for an escape */
    srl        $t1, $t1, 16
    xori       $at, $t1, VLC_ESCAPE
    beqz       $at, .Lvlc_escape
     xori      $at, $t1, VLC_EOB
    beqz       $at, .Lvlc_block
     sh        $t1, 0x0($a1)
    beqz       $t3, .Lvlc_codes
     addi      $a1, $a1, 0x2
    /* the second */
    andi       $t2, $t3, 0xFFFF
    xori       $at, $t2, VLC_ESCAPE
    beqz       $at, .Lvlc_escape
     xori      $at, $t2, VLC_EOB
    beqz       $at, .Lvlc_block
     sh        $t2, 0x0($a1)
    /* the third */
    srl        $t2, $t3, 16
    beqz       $t2, .Lvlc_codes
     addi      $a1, $a1, 0x2
    xori       $at, $t2, VLC_ESCAPE
    beqz       $at, .Lvlc_escape
     xori      $at, $t2, VLC_EOB
    beqz       $at, .Lvlc_block
     sh        $t2, 0x0($a1)
    bgez       $zero, .Lvlc_codes
     addi      $a1, $a1, 0x2

    /* An escape: the next 16 bits are the code. A whole word leaves the window, so $v1 stays. */
.Lvlc_escape:
    srl        $t0, $v0, 16
    sh         $t0, 0x0($a1)
    addi       $a1, $a1, 0x2
    lhu        $t0, 0x0($a0)
    addi       $a0, $a0, 0x2
    sll        $v0, $v0, 16
    sllv       $t0, $t0, $v1
    bgez       $zero, .Lvlc_codes
     or        $v0, $v0, $t0

    /* The end of the frame: 65 end-of-block codes, bit 17 of the status register set, return 0. */
.Lvlc_end:
    ori        $t0, $zero, VLC_EOB
    addi       $v0, $zero, 0x40
.Lvlc_end_fill:
    sh         $t0, 0x0($a1)
    addi       $a1, $a1, 0x2
    bnez       $v0, .Lvlc_end_fill
     addi      $v0, $v0, -0x1
    mfc0       $t1, $12
    nop
    lui        $at, (0x00020000 >> 16)
    or         $t1, $t1, $at
    mtc0       $t1, $12
    jr         $ra
     add       $v0, $zero, $zero

    /* The limit was reached: save the state, return 1. */
.Lvlc_suspend:
    lui        $t0, %hi(D_800B5958)
    addiu      $t0, $t0, %lo(D_800B5958)
    sw         $a0, VLC_ST_BS($t0)
    sw         $a1, VLC_ST_OUT($t0)
    sw         $v0, VLC_ST_WINDOW($t0)
    sw         $v1, VLC_ST_USED($t0)
    sw         $t4, VLC_ST_QUANT($t0)
    sw         $t5, VLC_ST_BLOCK($t0)
    sw         $t7, VLC_ST_DC_CR($t0)
    sw         $t8, VLC_ST_DC_CB($t0)
    sw         $t9, VLC_ST_DC_Y($t0)
    jr         $ra
     addi      $v0, $zero, 0x1
    .size      func_800B5618, . - func_800B5618
endlabel DecDCTvlc

# The state saved at the limit: an unnamed static in .text right behind the code (splat read it as nine `nop`s
# of the function).
dlabel D_800B5958
    .word      0                                /* VLC_ST_BS      $a0 */
    .word      0                                /* VLC_ST_OUT     $a1 */
    .word      0                                /* VLC_ST_WINDOW  $v0 */
    .word      0                                /* VLC_ST_USED    $v1 */
    .word      0                                /* VLC_ST_QUANT   $t4 */
    .word      0                                /* VLC_ST_BLOCK   $t5 */
    .word      0                                /* VLC_ST_DC_CR   $t7 */
    .word      0                                /* VLC_ST_DC_CB   $t8 */
    .word      0                                /* VLC_ST_DC_Y    $t9 */
enddlabel D_800B5958
