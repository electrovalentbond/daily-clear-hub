import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[1] / "integrations" / "dotabyss-automas"


class TestDotAbyssTavernPolicy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(sys, "path", [str(PROJECT), *sys.path]):
            from battles import tavern_policy
        cls.policy = tavern_policy

    def offer(self, percent, category, targets=None):
        return SimpleNamespace(percent=percent, category=category, targets=targets)

    def test_opening_card_prefers_five_percent_and_avoids_repeating_next_turn_food(self):
        cells = (frozenset(),) * 9
        offers = [self.offer(80, "drink"), self.offer(5, "food"), self.offer(5, "service")]
        self.assertEqual(self.policy.choose_card(1, offers, cells), 2)
        self.assertEqual(self.policy.choose_skill(1, 5, cells, {1, 4, 6, 8}), 6)
        self.assertIsNone(self.policy.choose_skill(1, 5, cells, {1, 4, 8}))

    def test_second_round_falls_back_to_ten_then_eighty_and_requires_the_bottom_right_skill(self):
        cells = (frozenset({"food"}),) * 9
        offers = [self.offer(80, "drink"), self.offer(10, "service", frozenset({0, 1, 2}))]
        self.assertEqual(self.policy.choose_card(2, offers, cells), 1)
        self.assertEqual(self.policy.choose_card(2, offers[:1], cells), 0)
        for percent in (10, 80):
            with self.subTest(percent=percent):
                self.assertEqual(self.policy.choose_skill(2, percent, cells, {5, 8}), 8)
                self.assertIsNone(self.policy.choose_skill(2, percent, cells, {5}))

    def test_second_round_uses_the_live_board_to_complete_staff_first(self):
        cells = (frozenset({"service", "food"}),) * 4 + (frozenset({"drink"}),) * 5
        self.assertEqual(self.policy.choose_skill(2, 5, cells, {1, 3, 4, 5, 7}), 3)
        self.assertEqual(self.policy.choose_skill(2, 5, cells, {1, 4, 7}), 4)

    def test_later_rounds_use_post_card_buffs_to_choose_spread_or_score_skills(self):
        unfinished = (self.policy.BUFFS,) * 8 + (self.policy.BUFFS - {"drink"},)
        complete = (self.policy.BUFFS,) * 9
        for turn in range(3, 6):
            with self.subTest(turn=turn):
                self.assertEqual(self.policy.choose_skill(turn, 5, unfinished, {3, 6, 7, 8}), 3)
                self.assertEqual(self.policy.choose_skill(turn, 5, complete, {3, 6, 7, 8}), 8)

        self.assertEqual(self.policy.choose_skill(3, 5, complete, {0, 6, 7, 8}), 8)
        self.assertEqual(self.policy.choose_skill(4, 5, complete, {0, 6, 7}), 6)
        self.assertEqual(self.policy.choose_skill(5, 5, complete, {0, 1, 7}), 7)
        self.assertEqual(self.policy.choose_skill(5, 5, complete, {0, 1, 2, 3}), 0)
        self.assertIsNone(self.policy.choose_skill(5, 5, complete, {3, 4, 5}))

    def test_completed_buffs_use_eighty_five_ten_priority_from_turn_three(self):
        complete = (self.policy.BUFFS,) * 9
        offers = [self.offer(10, "service", frozenset({6, 7, 8})), self.offer(5, "drink"), self.offer(80, "food")]
        for turn in range(3, 6):
            with self.subTest(turn=turn):
                self.assertEqual(self.policy.choose_card(turn, offers, complete, scores=(1,) + (20,) * 8), 2)
                self.assertEqual(self.policy.choose_card(turn, offers[:2], complete), 1)
                self.assertEqual(self.policy.choose_card(turn, offers[:1], complete), 0)

    def test_missing_buffs_keep_five_ten_eighty_priority_for_the_current_card(self):
        partial = (self.policy.BUFFS,) * 8 + (self.policy.BUFFS - {"drink"},)
        offers = [self.offer(80, "drink", {8}), self.offer(10, "drink", {6, 7, 8}), self.offer(5, "food")]
        for turn in range(3, 6):
            with self.subTest(turn=turn):
                self.assertEqual(self.policy.choose_card(turn, offers, partial), 2)
                self.assertEqual(self.policy.choose_card(turn, offers[:2], partial), 1)
                self.assertEqual(self.policy.choose_card(turn, offers[:1], partial), 0)

    def test_late_staff_use_measurable_score_coverage(self):
        partial = (self.policy.BUFFS,) + (frozenset({"drink", "service"}),) * 8
        self.assertEqual(self.policy.choose_skill(4, 5, partial, {6, 8}), 6)
        self.assertEqual(self.policy.choose_skill(4, 5, partial, {6, 8}, scores=(90, 1, 1, 1, 1, 1, 1, 1, 1)), 8)

    def test_restart_only_for_verified_incomplete_round_four_within_limit(self):
        incomplete = (self.policy.BUFFS,) * 8 + (frozenset({"drink", "service"}),)
        complete = (self.policy.BUFFS,) * 9
        for restarts in range(3):
            self.assertTrue(self.policy.should_restart(4, incomplete, restarts))
        self.assertFalse(self.policy.should_restart(4, incomplete, 3))
        self.assertFalse(self.policy.should_restart(4, complete, 0))
        self.assertFalse(self.policy.should_restart(3, incomplete, 0))
        self.assertFalse(self.policy.should_restart(5, incomplete, 0))
        self.assertFalse(self.policy.should_restart(4, (), 0))


if __name__ == "__main__":
    unittest.main()
