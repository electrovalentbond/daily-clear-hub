import re
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call

from core.pcr_campaign_exchange import exchange_navigation_exit, recover_exchange_receipt


class Screen:
    def __init__(self, *items):
        self.items = items

    def find(self, pattern, roi, exact=False):
        match = re.fullmatch if exact else re.search
        for text, x, y in self.items:
            if roi[0] <= x <= roi[2] and roi[1] <= y <= roi[3] and match(pattern, text):
                return text, x, y
        return None


RECEIPT_TITLE = ("报酬党换", 109, 29)
RECEIPT_NEXT = ("前往获得一览", 480, 427)
BALANCE = Screen(("报酬兑换", 109, 29), ("奖励券", 790, 450), ("0", 900, 450))


class ExchangeReceiptTests(unittest.TestCase):
    def test_reported_receipt_advances_and_closes_a_recognized_result(self):
        task = SimpleNamespace(ui=Mock(), log=Mock())
        receipt = Screen(RECEIPT_TITLE, ("×100", 257, 192), RECEIPT_NEXT)
        close = ("关闭", 480, 465)
        result = Screen(*BALANCE.items, ("获得报酬一览", 480, 53), close)

        def wait(ready, description, *, timeout, handle):
            self.assertFalse(ready(result))
            handle(result)
            handle(result)
            self.assertTrue(ready(BALANCE))
            return BALANCE

        task.ui.wait.side_effect = wait

        self.assertTrue(recover_exchange_receipt(task, receipt))
        self.assertEqual(task.ui.click.call_args_list, [call(RECEIPT_NEXT), call(close)])

    def test_exchange_summary_can_follow_reward_list_once(self):
        task = SimpleNamespace(ui=Mock(), log=Mock())
        close = ("关闭", 480, 465)
        confirm = ("确认", 478, 370)
        summary = Screen(("一键交换完毕", 480, 146), confirm)
        self.assertEqual(exchange_navigation_exit(summary), confirm)
        self.assertIsNone(exchange_navigation_exit(Screen(*summary.items, ("取消", 350, 370))))

        def wait(ready, description, *, timeout, handle):
            handle(Screen(("获得报酬一览", 480, 53), close))
            handle(summary)
            handle(summary)
            self.assertTrue(ready(BALANCE))

        task.ui.wait.side_effect = wait
        self.assertTrue(recover_exchange_receipt(task, Screen(RECEIPT_TITLE, RECEIPT_NEXT)))
        self.assertEqual(task.ui.click.call_args_list, [call(RECEIPT_NEXT), call(close), call(confirm)])

    def test_unrelated_button_or_off_position_is_not_clicked(self):
        task = SimpleNamespace(ui=Mock(), log=Mock())
        for screen in (Screen(RECEIPT_NEXT), Screen(RECEIPT_TITLE, ("前往获得一览", 480, 100))):
            with self.subTest(items=screen.items):
                self.assertFalse(recover_exchange_receipt(task, screen))
                self.assertIsNone(exchange_navigation_exit(screen))
        task.ui.click.assert_not_called()

    def test_startup_can_exit_receipt_and_balance_without_confirming_an_exchange(self):
        self.assertEqual(exchange_navigation_exit(Screen(RECEIPT_TITLE, RECEIPT_NEXT)), RECEIPT_NEXT)
        self.assertEqual(exchange_navigation_exit(BALANCE), (32, 30))
        confirmation = Screen(*BALANCE.items, ("一键交换确认", 480, 53), ("确认", 480, 433))
        self.assertIsNone(exchange_navigation_exit(confirmation))

    def test_reset_prompt_blocks_result_confirmation_even_when_result_title_remains_visible(self):
        task = SimpleNamespace(ui=Mock(), log=Mock())
        receipt = Screen(RECEIPT_TITLE, RECEIPT_NEXT)
        reset_prompt = Screen(
            *BALANCE.items, ("获得一览", 480, 53), ("是否重置报酬", 480, 160), ("确认", 480, 433),
        )

        def wait(ready, description, *, timeout, handle):
            self.assertFalse(ready(reset_prompt))
            handle(reset_prompt)
            raise RuntimeError("无法确认兑换结算已退出")

        task.ui.wait.side_effect = wait

        with self.assertRaisesRegex(RuntimeError, "无法确认兑换结算已退出"):
            recover_exchange_receipt(task, receipt)
        self.assertIsNone(exchange_navigation_exit(reset_prompt))
        task.ui.click.assert_called_once_with(RECEIPT_NEXT)
