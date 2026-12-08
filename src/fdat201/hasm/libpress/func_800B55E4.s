# Hand-written assembly: Psy-Q libpress (VLC.OBJ), DecDCTvlcSize and the size word in front of it.
# Restored as source: no C produces it. `addi`, which GCC never emits, the use of $at, and a data word placed in
# .text in front of the code mark it as hand-written. Identified by its bytes against the Psy-Q 3.7/4.0 library
# signatures; VLC.OBJ runs from here to the end of func_800B5618.s (0x800B55E4 to 0x800B597B).
# Assembled inside ASM_SOURCE's `.set noat` / `.set noreorder`: every instruction below is one retail word, and
# the ones indented by a space sit in delay slots.
#
# Symbols:
#   func_800B55E4   splat's name for the whole block: it took the data word for the start of a function. Kept as
#                   the block's object symbol: it is the name upstream's asm and progress report know.
#   .Lvlc_size      the size word (an unnamed static in the library). DecDCTvlc reads it at its entry.
#   DecDCTvlcSize   the function, at 0x800B55E8. Nothing in the game calls it, so the word keeps its initial value.

# The decoder's output limit, in 16-bit codes. 0x00FFFFFF is "no limit".
.set VLC_NO_LIMIT, 0x00FFFFFF

dlabel func_800B55E4
.Lvlc_size:
    .word      VLC_NO_LIMIT

# int DecDCTvlcSize(int size);
#
# Sets DecDCTvlc's limit to `size` 32-bit words of output, or to "no limit" when size is 0 or 1, and returns the
# old one. The word holds size << 1, a count of 16-bit codes, and that is also what is returned (the library
# reference says the previous size).
#
#   $a0  size
#   $v0  the old word (returned)
#   $t0  &.Lvlc_size
#   $at  scratch, and the new word
glabel DecDCTvlcSize
    lui        $t0, %hi(.Lvlc_size)
    addiu      $t0, $t0, %lo(.Lvlc_size)
    addi       $at, $a0, -1
    blez       $at, .Lvlc_size_unlimited        /* size <= 1 */
     lw        $v0, 0x0($t0)                    /* (the old word, on both paths) */
    sll        $at, $a0, 1
    jr         $ra
     sw        $at, 0x0($t0)
.Lvlc_size_unlimited:
    lui        $at, (VLC_NO_LIMIT >> 16)
    ori        $at, $at, (VLC_NO_LIMIT & 0xFFFF)
    jr         $ra
     sw        $at, 0x0($t0)
endlabel DecDCTvlcSize
enddlabel func_800B55E4
