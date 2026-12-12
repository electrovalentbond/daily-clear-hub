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
        policy = self.policy
        cells = (frozenset(),) * 9
        offers = [self.offer(80, "drink"), self.offer(5, "food"), self.offer(5, "service")]
        self.assertEqual(policy.choose_card(1, offers, cells), 2)
        available = {policy.CENTER_TOP, policy.CENTER_MIDDLE, policy.RIGHT_BOTTOM}
        self.assertEqual(policy.choose_skill(1, 5, cells, available | {policy.LEFT_BOTTOM}), policy.LEFT_BOTTOM)
        self.assertIsNone(policy.choose_skill(1, 5, cells, available))

    def test_second_round_falls_back_to_ten_then_eighty_and_requires_the_bottom_right_skill(self):
        policy = self.policy
        cells = (frozenset({"food"}),) * 9
        offers = [self.offer(80, "drink"), self.offer(10, "service", frozenset(policy.TOP_SCORE_ORDER))]
        self.assertEqual(policy.choose_card(2, offers, cells), 1)
        self.assertEqual(policy.choose_card(2, offers[:1], cells), 0)
        for percent in (10, 80):
            with self.subTest(percent=percent):
                self.assertEqual(policy.choose_skill(2, percent, cells, {policy.RIGHT_MIDDLE, policy.RIGHT_BOTTOM}),
                                 policy.RIGHT_BOTTOM)
                self.assertIsNone(policy.choose_skill(2, percent, cells, {policy.RIGHT_MIDDLE}))

    def test_second_round_uses_the_live_board_to_complete_staff_first(self):
        policy = self.policy
        cells = (frozenset({"service", "food"}),) * 4 + (frozenset({"drink"}),) * 5
        available = {policy.CENTER_TOP, policy.CENTER_MIDDLE, policy.CENTER_BOTTOM}
        self.assertEqual(policy.choose_skill(2, 5, cells, available | {policy.LEFT_MIDDLE}), policy.LEFT_MIDDLE)
        self.assertEqual(policy.choose_skill(2, 5, cells, available), policy.CENTER_MIDDLE)

    def test_five_percent_in_round_two_uses_the_same_spread_and_score_rules_as_later_rounds(self):
        policy = self.policy
        complete = (policy.BUFFS,) * 9
        missing_food = (policy.BUFFS,) * 8 + (policy.BUFFS - {"food"},)
        missing_drink = (policy.BUFFS,) * 8 + (policy.BUFFS - {"drink"},)
        for turn in range(2, 6):
            with self.subTest(turn=turn):
                available = {policy.RIGHT_TOP, policy.CENTER_MIDDLE, policy.CENTER_BOTTOM}
                self.assertEqual(policy.choose_skill(turn, 5, missing_food, available), policy.CENTER_BOTTOM)
                self.assertEqual(policy.choose_skill(turn, 5, missing_drink, available), policy.RIGHT_TOP)
                self.assertEqual(policy.choose_skill(turn, 5, complete, available), policy.RIGHT_TOP)

    def test_score_skills_use_right_top_then_center_top_then_left_top(self):
        policy = self.policy
        complete = (policy.BUFFS,) * 9
        available = set(policy.STAFF)
        for turn, position in ((3, policy.RIGHT_TOP), (4, policy.CENTER_TOP), (5, policy.LEFT_TOP)):
            with self.subTest(turn=turn):
                self.assertEqual(policy.choose_skill(turn, 5, complete, available), position)
                available.remove(position)

        spread_only = {policy.LEFT_MIDDLE, policy.CENTER_MIDDLE, policy.RIGHT_MIDDLE, policy.CENTER_BOTTOM}
        self.assertIsNone(policy.choose_skill(5, 5, complete, spread_only))

    def test_completed_buffs_use_eighty_five_ten_priority_from_turn_three(self):
        complete = (self.policy.BUFFS,) * 9
        lower = {self.policy.LEFT_BOTTOM, self.policy.CENTER_BOTTOM, self.policy.RIGHT_BOTTOM}
        offers = [self.offer(10, "service", lower), self.offer(5, "drink"), self.offer(80, "food")]
        for turn in range(3, 6):
            with self.subTest(turn=turn):
                self.assertEqual(self.policy.choose_card(turn, offers, complete, scores=(1,) + (20,) * 8), 2)
                self.assertEqual(self.policy.choose_card(turn, offers[:2], complete), 1)
                self.assertEqual(self.policy.choose_card(turn, offers[:1], complete), 0)

    def test_missing_buffs_keep_five_ten_eighty_priority_for_the_current_card(self):
        partial = (self.policy.BUFFS,) * 8 + (self.policy.BUFFS - {"drink"},)
        lower = {self.policy.LEFT_BOTTOM, self.policy.CENTER_BOTTOM, self.policy.RIGHT_BOTTOM}
        offers = [self.offer(80, "drink", {self.policy.RIGHT_BOTTOM}), self.offer(10, "drink", lower),
                  self.offer(5, "food")]
        for turn in range(3, 6):
            with self.subTest(turn=turn):
                self.assertEqual(self.policy.choose_card(turn, offers, partial), 2)
                self.assertEqual(self.policy.choose_card(turn, offers[:2], partial), 1)
                self.assertEqual(self.policy.choose_card(turn, offers[:1], partial), 0)

    def test_lower_score_fallback_uses_measurable_score_coverage(self):
        policy = self.policy
        partial = (policy.BUFFS,) + (frozenset({"drink", "service"}),) * 8
        available = {policy.LEFT_BOTTOM, policy.RIGHT_BOTTOM}
        self.assertEqual(policy.choose_skill(4, 5, partial, available), policy.LEFT_BOTTOM)
        self.assertEqual(policy.choose_skill(4, 5, partial, available, scores=(90,) + (1,) * 8), policy.RIGHT_BOTTOM)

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
