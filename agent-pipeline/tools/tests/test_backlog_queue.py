"""The backlog-loop queue picker: FIFO order, the batch cap, features alone, and features held behind a blocked one."""

import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline.backlog_file import Entry, parse_line
from pipeline.backlog_queue import held_features, next_batch, queue_order


def _entry(line: str) -> Entry:
    """Parse a line that must be an entry: the tests only pass lines the parser knows."""
    entry = parse_line(line)
    assert entry is not None, line
    return entry


def _small(number: int, date: str = "2026-12-25", blocked: str = "") -> Entry:
    tail = f" | blocked: {blocked}" if blocked else ""
    return _entry(f"- L{number} {date} [change] Small job {number} | done: job done | from: claude-safe{tail}")


def _feature(number: int, date: str = "2026-12-25", blocked: str = "") -> Entry:
    tail = f" | blocked: {blocked}" if blocked else ""
    return _entry(f"- L{number} {date} [feature] Big job {number} | done: job done | from: claude-safe{tail}")


def _ids(entries: list[Entry]) -> list[str]:
    return [entry.id for entry in entries]


class QueueOrderTests(unittest.TestCase):
    def test_orders_by_date_then_id_number_for_any_file_order(self):
        # Arrange: L10 is listed first, L9 after it, on one date
        entries = [_small(10), _small(9), _small(2, date="2026-12-24")]
        # Act
        ordered = queue_order(entries)
        # Assert: the older date first, then L9 before L10 by number, not by text
        self.assertEqual(_ids(ordered), ["L2", "L9", "L10"])

    def test_order_ignores_kind_and_size(self):
        # Arrange: a feature sits between two small entries of one date
        entries = [_small(3), _feature(1), _small(2)]
        # Act
        ordered = queue_order(entries)
        # Assert: only the date and the id number decide the order
        self.assertEqual(_ids(ordered), ["L1", "L2", "L3"])


class CostOrderTests(unittest.TestCase):
    def test_costly_small_entries_come_first_and_the_rest_stays_oldest_first(self):
        costs = [replace(_small(4), usd=6.0), replace(_small(5), minutes=120), replace(_small(6), usd=9.5)]
        self.assertEqual(_ids(queue_order([_small(1), *costs, _small(2)])), ["L6", "L5", "L4", "L1", "L2"])
        self.assertEqual(_ids(next_batch([_small(1), *costs], 2)), ["L6", "L5"])

    def test_a_small_cost_does_not_move_an_entry(self):
        nit = replace(_small(4), usd=0.4, minutes=5)
        self.assertEqual(_ids(queue_order([_small(1), nit, _small(2)])), _ids(queue_order([_small(1), _small(4), _small(2)])))


class NextBatchCapTests(unittest.TestCase):
    def test_cap_one_gives_only_the_oldest_small_entry(self):
        entries = [_small(2), _small(1)]
        self.assertEqual(_ids(next_batch(entries, 1)), ["L1"])

    def test_cap_equal_to_count_gives_every_entry(self):
        entries = [_small(3), _small(1), _small(2)]
        self.assertEqual(_ids(next_batch(entries, 3)), ["L1", "L2", "L3"])

    def test_one_entry_more_than_cap_gives_cap_oldest(self):
        entries = [_small(4), _small(1), _small(3), _small(2)]
        self.assertEqual(_ids(next_batch(entries, 3)), ["L1", "L2", "L3"])

    def test_cap_below_one_raises_naming_batch_cap(self):
        with self.assertRaisesRegex(ValueError, "batch_cap"):
            next_batch([_small(1)], 0)


class FeatureAloneTests(unittest.TestCase):
    def test_ready_feature_at_head_is_returned_alone(self):
        entries = [_feature(1), _small(2), _small(3)]
        self.assertEqual(_ids(next_batch(entries, 5)), ["L1"])


class SmallBeforeFeatureTests(unittest.TestCase):
    def test_small_entries_stop_before_the_next_ready_feature(self):
        # Arrange: small A, feature F, small B
        entries = [_small(1), _feature(2), _small(3)]
        # Act and Assert: A, then F, then B, each batch removed before the next
        first = next_batch(entries, 5)
        self.assertEqual(_ids(first), ["L1"])
        entries = [e for e in entries if e.id not in _ids(first)]
        second = next_batch(entries, 5)
        self.assertEqual(_ids(second), ["L2"])
        entries = [e for e in entries if e.id not in _ids(second)]
        self.assertEqual(_ids(next_batch(entries, 5)), ["L3"])


class BlockedFeatureHoldsTests(unittest.TestCase):
    def test_blocked_feature_holds_later_features(self):
        # Arrange: F1 is blocked, F2 is a later open feature
        entries = [_feature(1, blocked="waits for a person"), _feature(2)]
        # Act and Assert
        self.assertEqual(_ids(held_features(entries)), ["L2"])
        self.assertEqual(next_batch(entries, 5), [])

    def test_small_entries_after_blocked_feature_are_still_returned(self):
        entries = [_feature(1, blocked="waits for a person"), _small(2)]
        self.assertEqual(_ids(next_batch(entries, 5)), ["L2"])

    def test_small_entries_are_returned_past_a_held_feature(self):
        # Arrange: blocked feature, then a held feature, then a small entry
        entries = [_feature(1, blocked="waits for a person"), _feature(2), _small(3)]
        # Act and Assert: the held feature is skipped, the small entry is returned
        self.assertEqual(_ids(next_batch(entries, 5)), ["L3"])


class BlockedSmallHoldsNothingTests(unittest.TestCase):
    def test_older_feature_is_not_held_by_a_blocked_feature(self):
        entries = [_feature(1), _feature(2, date="2026-12-26", blocked="waits for a person")]
        self.assertEqual(_ids(held_features(entries)), [])
        self.assertEqual(_ids(next_batch(entries, 5)), ["L1"])

    def test_blocked_small_entry_holds_nothing(self):
        entries = [_small(1, blocked="waits"), _feature(2)]
        self.assertEqual(_ids(held_features(entries)), [])
        self.assertEqual(_ids(next_batch(entries, 5)), ["L2"])


class EmptyBatchTests(unittest.TestCase):
    def test_no_entry_gives_empty_batch(self):
        self.assertEqual(next_batch([], 5), [])

    def test_only_blocked_entries_give_empty_batch(self):
        entries = [_small(1, blocked="waits"), _feature(2, blocked="waits")]
        self.assertEqual(next_batch(entries, 5), [])

    def test_only_held_features_give_empty_batch(self):
        entries = [_feature(1, blocked="waits"), _feature(2)]
        self.assertEqual(next_batch(entries, 5), [])


if __name__ == "__main__":
    unittest.main()
