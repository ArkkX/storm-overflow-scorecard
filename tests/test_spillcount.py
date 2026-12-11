"""12/24 counting: hand-worked cases for the literal reading of the rule."""
import pytest

from sos.spillcount import count_1224, merge_touching

H = 3600


def c(*pairs):
    return count_1224([a * H for a, _ in pairs], [b * H for _, b in pairs])


@pytest.mark.parametrize("pairs,expected,why", [
    ([], 0, "no discharges"),
    ([(0, 0.5)], 1, "one short discharge"),
    ([(0, 0)], 1, "zero-length still counts: the rule has no minimum"),
    ([(0, 1), (5, 6), (11.9, 11.95)], 1, "all inside the first 12h block"),
    ([(0, 1), (12.5, 13)], 2, "second discharge in the first 24h block"),
    ([(0, 1), (35.9, 36)], 2, "second discharge at the very end of block 2"),
    ([(0, 1), (36.5, 37)], 2, "block 2 [12,36) is empty so the sequence ends; 36.5 starts a new one"),
    ([(0, 12)], 1, "stop exactly on the 12h boundary does not reach block 2"),
    ([(0, 12.01)], 2, "continuous into block 2"),
    ([(0, 36.01)], 3, "continuous into block 3"),
    ([(0, 24 * 7)], 8, "7 days: blocks end at 12,36,...,156,180 -> 8 blocks touched"),
    ([(0, 1), (40, 41)], 2, "gap of a full empty 24h block: new sequence"),
])
def test_count(pairs, expected, why):
    assert c(*pairs) == expected, why


def test_sequence_restarts_at_next_discharge_not_block_grid():
    # first sequence: block1 [0,12) has a discharge, block2 [12,36) empty -> ends.
    # next discharge at 37 starts a NEW 12h block [37,49): (47,48) is inside it -> still 2.
    assert c((0, 1), (37, 38), (47, 48)) == 2
    # with the grid continuing from 0 instead, 47 would be in [36,60) together with 37 -> 2 as well,
    # but (49.5, 50) shows the difference: new grid puts it in block [49,73) -> 3.
    assert c((0, 1), (37, 38), (49.5, 50)) == 3


def test_negative_durations_ignored_and_order_irrelevant():
    assert c((13, 14), (0, 1), (5, 4)) == 2


def test_blocks_returned():
    n, blocks = count_1224([0], [30 * H], return_blocks=True)
    assert n == 2
    assert [(b.block_start / H, b.block_end / H) for b in blocks] == [(0, 12), (12, 36)]


def test_merge_touching():
    s, e = merge_touching([0, 5, 10, 20], [5, 8, 12, 21])
    assert list(zip(s, e)) == [(0, 8), (10, 12), (20, 21)]
