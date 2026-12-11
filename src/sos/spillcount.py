"""The 12/24 spill counting method, implemented literally.

Rule text (Ofwat PR24 storm overflows PC definition, section 1.2, footnoted as the EA's
September 2018 method; same wording in the EA permit guidance):

    Start counting when the first discharge occurs. Any discharge (or discharges) in the
    first 12-hour block are counted as one spill. Any discharge (or discharges) in the next
    and subsequent 24-hour blocks are each counted as one additional spill per block.
    Continue counting until there is a 24-hour block with no discharge. For the next
    discharge after the 24-hour block with no discharge, begin again with the 12-hour and
    24-hour block spill counting sequence.

Interpretation choices the text does not settle (each is a parameter so the sensitivity of
the result to it can be measured rather than assumed):
  * Blocks are anchored to the start of the first discharge in a sequence and run back to
    back: [s, s+12h), [s+12h, s+36h), [s+36h, s+60h), ...
  * A discharge is "in" a block if its interval overlaps the block by more than zero time
    (a stop exactly on a block boundary does not reach into the next block).
  * The sequence ends at the first 24-hour block with no discharge in it; the next discharge
    starts a new sequence even if it begins before that empty block would have ended.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

H = 3600.0
FIRST_BLOCK = 12 * H
BLOCK = 24 * H


@dataclass(frozen=True)
class Spill:
    seq_start: float      # epoch seconds
    block_start: float
    block_end: float


def count_1224(starts, stops, return_blocks: bool = False, touch_counts: bool = False,
               count_continuations: bool = True):
    """Count spills for ONE overflow. starts/stops are epoch seconds (any order).

    Zero-length discharges count (the rule has no minimum). Intervals with stop < start are
    ignored; callers should flag them separately. Returns int, or (int, [Spill]) if requested.
    touch_counts=True is the alternative boundary reading: a discharge whose stop falls exactly
    on a block boundary also counts in the next block.
    count_continuations=False is a narrower reading: a later 24-hour block counts only if a new
    discharge STARTS in it (a discharge merely continuing into the block does not count).
    """
    s = np.asarray(starts, dtype="float64")
    e = np.asarray(stops, dtype="float64")
    ok = ~(np.isnan(s) | np.isnan(e)) & (e >= s)
    s, e = s[ok], e[ok]
    if s.size == 0:
        return (0, []) if return_blocks else 0
    order = np.lexsort((e, s))
    s, e = s[order], e[order]
    n, i, count = s.size, 0, 0
    blocks: list[Spill] = []
    while i < n:
        seq = s[i]
        b0, b1 = seq, seq + FIRST_BLOCK
        reach = e[i]                              # furthest stop seen in this sequence
        while True:
            # absorb every discharge starting inside the current block
            new = 0
            while i < n and s[i] < b1:
                reach = max(reach, e[i])
                i += 1
                new += 1
            if count_continuations or new or b0 == seq:
                count += 1
                if return_blocks:
                    blocks.append(Spill(seq, b0, b1))
            nb0, nb1 = b1, b1 + BLOCK
            continues = (reach >= nb0 if touch_counts else reach > nb0) or (i < n and s[i] < nb1)
            if not continues:
                break
            b0, b1 = nb0, nb1
    return (count, blocks) if return_blocks else count


def merge_touching(starts, stops, gap_s: float = 0.0):
    """Merge records of the same overflow that overlap or are separated by <= gap_s.

    Used for the 'stitch split records' variant: EA files cut events at midnight on
    1 January (and some companies split long events into several rows).
    """
    s = np.asarray(starts, dtype="float64")
    e = np.asarray(stops, dtype="float64")
    if s.size == 0:
        return s, e
    order = np.argsort(s, kind="stable")
    s, e = s[order], e[order]
    out_s, out_e = [s[0]], [e[0]]
    for a, b in zip(s[1:], e[1:]):
        if a <= out_e[-1] + gap_s:
            out_e[-1] = max(out_e[-1], b)
        else:
            out_s.append(a)
            out_e.append(b)
    return np.array(out_s), np.array(out_e)
