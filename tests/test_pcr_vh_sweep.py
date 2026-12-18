import importlib
import re
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np


class Frame:
    def __init__(self, *labels, blue=True):
        self.items = [SimpleNamespace(text=text, center=(x, y), score=.99) for text, x, y in labels]
        self.enabled = blue

    def find(self, pattern, roi, exact=False):
        match = re.fullmatch if exact else re.search
        left, top, right, bottom = roi
        return next((item for item in self.items if left <= item.center[0] <= right
                     and top <= item.center[1] <= bottom and match(pattern, item.text)), None)

    def blue_button(self, button):
        return self.enabled and button is not None


class UIError(RuntimeError):
    pass


class BaseTask:
    def __init__(self, robot):
        self.robot = robot

    def report_progress(self, _):
        pass


class VeryHardSweepTests(unittest.TestCase):
    def setUp(self):
        self.ui = Mock()
        self.ui.read_region.side_effect = lambda screen, *_args, **_kwargs: screen
        self.runner = SimpleNamespace(ui=self.ui, layout="map", log=Mock())
        self.hub = Frame(("活动关卡", 557, 202), ("讨伐证交换", 616, 334), ("首领挑战券", 750, 120))
        self.list = Frame(("活动关卡", 557, 202), ("讨伐证交换", 616, 334), ("首领挑战券", 750, 120),
                          ("高难", 739, 282), ("30张来挑战", 868, 282))
        self.map = Frame(("去前篇", 664, 109), ("高难", 865, 296), ("困难", 888, 83),
                         ("首领挑战券", 581, 446), ("讨伐证交换", 837, 461))
        self.detail = Frame(("BOSS详情", 120, 45), ("高难", 255, 45), ("击败1只", 755, 372),
                            ("首领挑战券数量", 650, 424), ("取消", 666, 462))
        self.preview = Frame(("扫荡券确认", 478, 142), ("确认", 592, 369), ("取消", 367, 369))
        self.result = Frame(("扫荡结果", 478, 42), ("确认", 477, 479))
        self.enter = Mock(return_value=self.runner)
        self.map_flow = Mock()
        self.map_flow.return_value.open_hard.return_value = self.map
        self.run_in_parts = Mock(side_effect=lambda _runner, action: {"当前活动": action("当前活动", {})})

        def is_hub(screen):
            return screen in (self.hub, self.list)

        self.enterContext(patch.dict(sys.modules, {
            "core.pcr_revival_sweep": SimpleNamespace(
                enter_active_revival=self.enter, MapHardSweep=self.map_flow, run_in_revival_parts=self.run_in_parts,
            ),
            "pcrscript.game_ui.event_layout": SimpleNamespace(
                legacy_hub=is_hub, event_layout=lambda s: "map" if is_hub(s) or s is self.map else None,
            ),
            "pcrscript.game_ui.screen": SimpleNamespace(EventUIError=UIError, normalized=lambda text: text),
            "pcrscript.tasks": SimpleNamespace(BaseTask=BaseTask),
        }))
        sys.modules.pop("core.pcr_vh_sweep", None)
        self.sweep = importlib.import_module("core.pcr_vh_sweep")
        self.task = self.sweep.SweepVeryHardBoss(object())

    def serve(self, captures, waiting, numbers):
        self.ui.capture.side_effect = captures
        self.ui.number.side_effect = numbers
        frames = iter(waiting)

        def wait(predicate, description, *, timeout, handle=None):
            frame = next(frames)
            if not predicate(frame):
                raise UIError(description)
            return frame

        self.ui.wait.side_effect = wait

    def clicks(self):
        return [getattr(record.args[0], "text", record.args[0]) for record in self.ui.click.call_args_list]

    def test_scrolls_to_vh_and_submits_once_with_confirmed_cost(self):
        self.serve([self.hub, self.list, self.detail],
                   [self.detail, self.preview, self.result, self.result, self.detail, self.hub],
                   [89, 59, 27])
        self.assertEqual(self.task.run(), {"status": "complete", "swept": 1})
        self.assertEqual(self.clicks(), ["高难", "击败1只", "确认", "确认", "取消"])
        self.ui.swipe.assert_called_once()
        self.map_flow.assert_not_called()

    def locked_map(self, x=865, y=296):
        self.map.items[1].center = (x, y)
        image = np.full((540, 960, 3), (170, 40, 110), dtype=np.uint8)
        gold = (100, 185, 230)
        image[y - 44:y - 26, x - 19:x + 19] = gold
        image[y - 26:y - 17, x - 9:x + 9] = gold
        image[y - 52:y - 44, x - 8:x + 8] = gold
        image[y - 49:y - 44, x - 5:x + 5] = (170, 40, 110)
        image[y - 36:y - 23, x - 4:x + 4] = (25, 40, 45)
        self.map.image = image
        return self.map

    def test_locked_map_boss_skips_without_spending_and_checks_other_part(self):
        locked = self.locked_map()
        self.serve([locked, self.list, self.detail],
                   [self.detail, self.preview, self.result, self.result, self.detail, self.hub],
                   [178, 148, 27])

        def run_both(_runner, action):
            reports = {"后篇": action("后篇", {})}
            self.assertEqual(reports["后篇"]["status"], "unavailable")
            self.assertIn("金锁", reports["后篇"]["reason"])
            self.ui.click.assert_not_called()
            self.ui.number.assert_not_called()
            reports["前篇"] = action("前篇", reports)
            return reports

        self.run_in_parts.side_effect = run_both
        report = self.task.run()
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["swept"], 1)
        self.assertEqual(self.clicks(), ["高难", "击败1只", "确认", "确认", "取消"])

    def test_lock_follows_shifted_badge_and_requires_a_keyhole(self):
        screen = self.locked_map(355, 273)
        self.assertTrue(self.sweep.locked_vh_node(screen))
        screen.image[237:250, 351:359] = (100, 185, 230)
        self.assertFalse(self.sweep.locked_vh_node(screen))

    def test_lock_drawn_during_detail_wait_is_not_a_timeout(self):
        self.ui.capture.return_value = self.map

        def wait(predicate, description, *, timeout, handle=None):
            frame = self.locked_map()
            self.assertTrue(predicate(frame))
            return frame

        self.ui.wait.side_effect = wait
        self.assertEqual(self.task.run()["status"], "unavailable")
        self.assertEqual(self.clicks(), [(865, 236)])
        self.ui.number.assert_not_called()

    def test_map_node_opens_vh_and_returns_to_map_after_receipt(self):
        self.serve([self.map, self.detail],
                   [self.detail, self.preview, self.result, self.result, self.detail, self.map],
                   [178, 148, 27])
        self.assertEqual(self.task.run(), {"status": "complete", "swept": 1})
        self.assertEqual(self.clicks(), [(865, 236), "击败1只", "确认", "确认", "取消"])
        self.ui.swipe.assert_not_called()

    def test_map_targets_vh_sprite_above_its_appearance_ribbon(self):
        self.map.items += [
            SimpleNamespace(text="第12只出现！", center=(335, 236), score=.99),
            SimpleNamespace(text="第4只出现！", center=(858, 244), score=.99),
        ]
        self.serve([self.map], [self.detail], [])
        self.assertIs(self.task.open_vh(self.runner), self.detail)
        self.assertEqual(self.clicks(), [(865, 189)])

    def test_stable_map_retries_once_only_before_entering_detail(self):
        self.ui.capture.return_value = self.map

        def wait(predicate, description, *, timeout, handle):
            for _ in range(8):
                self.assertFalse(predicate(self.map))
                handle(self.map)
            self.assertTrue(predicate(self.detail))
            return self.detail

        self.ui.wait.side_effect = wait
        self.assertIs(self.task.open_vh(self.runner), self.detail)
        self.assertEqual(self.clicks(), [(865, 236), (865, 211)])

    def test_map_timeout_with_modal_does_not_retry_or_assume_success(self):
        self.ui.capture.return_value = self.map

        def wait(predicate, description, *, timeout, handle):
            self.map.items.append(SimpleNamespace(text="取消", center=(365, 374), score=.99))
            for _ in range(5):
                handle(self.map)
            raise UIError(description)

        self.ui.wait.side_effect = wait
        self.assertEqual(self.task.run()["status"], "blocked")
        self.assertEqual(self.clicks(), [(865, 236)])

    def test_map_node_stops_when_detail_is_not_vh(self):
        wrong = Frame(("BOSS详情", 120, 45), ("困难", 255, 45), ("击败1只", 755, 372))
        self.ui.read_region.return_value = wrong
        self.serve([self.map], [wrong], [])
        self.assertEqual(self.task.run()["status"], "blocked")
        self.assertEqual(self.clicks(), [(865, 236)])

    def test_map_without_a_vh_node_checks_the_hub_list(self):
        self.map.items = [item for item in self.map.items if item.text != "高难"]
        self.map_flow.return_value.map.hub.return_value = self.list
        self.serve([self.map], [self.detail], [])
        self.assertIs(self.task.open_vh(self.runner), self.detail)
        self.map_flow.return_value.map.hub.assert_called_once_with()
        self.assertEqual(self.clicks(), ["高难"])

    def test_second_part_requires_a_verified_remaining_attempt(self):
        self.serve([self.map], [self.detail, self.detail, self.map], [])
        report = self.task.sweep_current_part(self.runner, require_daily_counter=True)
        self.assertEqual(report["status"], "unavailable")
        self.assertIn("独立剩余次数无法核实", report["reason"])
        self.assertEqual(self.clicks(), [(865, 236), "取消"])

    def test_second_part_recognizes_a_verified_exhausted_daily_attempt(self):
        self.detail.items.append(SimpleNamespace(text="剩余挑战次数0/1", center=(809, 62), score=.99))
        self.serve([self.map], [self.detail, self.map], [])
        report = self.task.sweep_current_part(self.runner, require_daily_counter=True)
        self.assertEqual(report, {"status": "already_complete"})
        self.assertEqual(self.clicks(), [(865, 236), "取消"])
        self.ui.number.assert_not_called()

    def test_second_part_sweeps_with_the_legacy_remaining_defeat_label(self):
        self.detail.items.extend([
            SimpleNamespace(text="合计讨伐数", center=(808, 28), score=.99),
            SimpleNamespace(text="剩余讨伐数", center=(651, 409), score=.99),
            SimpleNamespace(text="1/1", center=(929, 409), score=.99),
        ])
        self.serve([self.map, self.detail],
                   [self.detail, self.preview, self.result, self.result, self.detail, self.map],
                   [178, 148, 27])
        self.assertEqual(self.task.sweep_current_part(self.runner, require_daily_counter=True),
                         {"status": "complete", "swept": 1})
        self.assertEqual(self.clicks(), [(865, 236), "击败1只", "确认", "确认", "取消"])

    def starlight_detail(self):
        return Frame(("BOSS详情", 105, 45), ("高难", 236, 46), ("合计讨伐数3", 880, 44),
                     ("纠葛的盆栽宝宝", 337, 250), ("券", 629, 334), ("击破1只", 756, 376),
                     ("首领挑战券数量", 675, 427), ("取消", 666, 469))

    def test_distinct_starlight_boss_sweeps_using_both_verified_ticket_differences(self):
        self.runner.event = SimpleNamespace(extras={"event_id": 10175})
        detail = self.starlight_detail()
        self.serve([self.map, detail], [detail, self.preview, self.result, self.result, detail, self.map],
                   [102, 72, 282724, 282723])
        report = self.task.sweep_current_part(self.runner, part="后篇", require_daily_counter=True,
                                              previous_boss="喧闹巨兔")
        self.assertEqual(report, {"status": "complete", "swept": 1, "boss_name": "纠葛的盆栽宝宝"})
        self.assertEqual(self.clicks(), [(865, 236), "击破1只", "确认", "确认", "取消"])
        self.assertEqual([call.args[0] for call in self.runner.log.call_args_list], [
            "复刻高难首领（后篇）：纠葛的盆栽宝宝，未读取到剩余讨伐数，「击破1只」可用",
            "复刻高难首领（后篇）：预计消耗首领挑战券 30 张，扫荡券消耗 1 张，点击「击破1只」打开确认",
        ])

    def test_front_boss_after_back_boss_uses_separate_verified_identity(self):
        self.runner.event = SimpleNamespace(extras={"event_id": 10175})
        detail = self.starlight_detail()
        detail.items[3].text = "喧闹巨兔"
        self.serve([self.map, detail], [detail, self.preview, self.result, self.result, detail, self.map],
                   [72, 42, 282723, 282722])
        report = self.task.sweep_current_part(self.runner, part="前篇", require_daily_counter=True,
                                              previous_boss="纠葛的盆栽宝宝")
        self.assertEqual(report, {"status": "complete", "swept": 1, "boss_name": "喧闹巨兔"})
        self.assertEqual(self.clicks(), [(865, 236), "击破1只", "确认", "确认", "取消"])

    def test_missing_daily_count_still_blocks_same_boss_unverified_part_or_unknown_event(self):
        for event_id, part, previous_boss in ((10175, "后篇", "纠葛的盆栽宝宝"),
                                              (10175, "前篇", "喧闹巨兔"),
                                              (10500, "后篇", "喧闹巨兔")):
            with self.subTest(event_id=event_id, part=part, previous_boss=previous_boss):
                self.runner.event = SimpleNamespace(extras={"event_id": event_id})
                detail = self.starlight_detail()
                self.ui.click.reset_mock()
                self.serve([self.map], [detail, detail, self.map], [])
                report = self.task.sweep_current_part(self.runner, part=part, require_daily_counter=True,
                                                      previous_boss=previous_boss)
                self.assertEqual(report["status"], "unavailable")
                self.assertEqual(self.clicks(), [(865, 236), "取消"])

    def test_distinct_starlight_boss_does_not_sweep_with_an_unexpected_skip_ticket_spend(self):
        self.runner.event = SimpleNamespace(extras={"event_id": 10175})
        detail = self.starlight_detail()
        self.serve([self.map], [detail], [102, 72, 282724, 282722])
        report = self.task.sweep_current_part(self.runner, part="后篇", require_daily_counter=True,
                                              previous_boss="喧闹巨兔")
        self.assertEqual(report["status"], "blocked")
        self.assertIn("1 张扫荡券", report["reason"])
        self.assertEqual(self.clicks(), [(865, 236)])

    def test_rescans_the_boss_and_uses_focused_ocr_for_the_counter_and_button(self):
        loading = Frame(("BOSS详情", 120, 45), ("高难", 255, 45), ("取消", 666, 462))
        ready = Frame(("BOSS详情", 120, 45), ("高难", 255, 45),
                      ("首领挑战券数量", 650, 424), ("取消", 666, 462))
        counter = Frame(("剩余讨伐数:1/1", 680, 407))
        sweep = Frame(("扫荡", 762, 370))

        def crop(screen, roi, **_kwargs):
            if screen is ready and roi == self.sweep.DAILY_COUNTER_CROPS[0]:
                return counter
            if screen is ready and roi == self.sweep.SWEEP_CONTROL_CROP:
                return sweep
            return screen

        self.ui.read_region.side_effect = crop
        self.serve([self.map, ready],
                   [loading, ready, self.preview, self.result, self.result, ready, self.map],
                   [178, 148, 27])
        self.assertEqual(self.task.sweep_current_part(self.runner, require_daily_counter=True)["swept"], 1)
        self.assertEqual(self.clicks(), [(865, 236), "扫荡", "确认", "确认", "取消"])

    def test_split_task_requests_extra_counter_after_a_successful_sweep(self):
        def run_both(_runner, action):
            reports = {"后篇": action("后篇", {})}
            reports["前篇"] = action("前篇", reports)
            return reports

        self.run_in_parts.side_effect = run_both
        with patch.object(self.task, "sweep_current_part", side_effect=[
            {"status": "complete", "swept": 1, "boss_name": "纠葛的盆栽宝宝"},
            {"status": "unavailable", "reason": "首领今日无可用扫荡"},
        ]) as sweep:
            report = self.task.run()
        self.assertEqual([call.kwargs for call in sweep.call_args_list],
                         [{"part": "后篇", "require_daily_counter": False, "previous_boss": None},
                          {"part": "前篇", "require_daily_counter": True, "previous_boss": "纠葛的盆栽宝宝"}])
        self.assertEqual(report["swept"], 1)
        self.assertEqual(report["parts"]["前篇"]["status"], "unavailable")

    def test_unexpected_cost_blocks_before_spending(self):
        self.serve([self.list], [self.detail], [89, 29, 27])
        report = self.task.run()
        self.assertEqual(report["status"], "blocked")
        self.assertNotIn("pending_unreconciled", report)
        self.assertEqual(self.clicks(), ["高难"])

    def test_ticket_preview_splits_balances_at_the_observed_arrow(self):
        self.detail.image = np.zeros((540, 960, 3), dtype=np.uint8)
        for y, left, right in ((425, 863, 872), (449, 894, 901)):
            with self.subTest(y=y):
                self.detail.image.fill(0)
                self.detail.image[y - 2:y + 3, left:right] = (20, 141, 250)
                before, after = self.sweep.ticket_balance_regions(self.detail, y)
                self.assertEqual(before, (800, y - 13, left - 2, y + 14))
                self.assertEqual(after, (right + 1, y - 13, 950, y + 14))

    def test_late_receipt_over_boss_detail_is_confirmed_before_closing(self):
        background = (("BOSS详情", 106, 46), ("高难", 255, 45), ("击破1只", 755, 372))
        animation = Frame(*background, ("扫荡结果", 479, 42), ("跳过", 480, 478))
        receipt = Frame(*background, ("扫荡完成！", 480, 176), ("1只击破", 491, 214), ("确认", 478, 478))
        frames = iter([animation, animation, Frame(*background), receipt, Frame(*background), self.detail, self.map])

        def wait(predicate, description, *, timeout):
            for frame in frames:
                if predicate(frame):
                    return frame
            self.fail(description)

        self.ui.wait.side_effect = wait
        self.task.settle(self.ui)
        self.assertEqual(self.clicks(), ["跳过", "确认", "取消"])

    def test_stuck_receipt_is_bounded_without_resubmitting(self):
        self.ui.wait.return_value = self.result
        with self.assertRaisesRegex(UIError, "回执未关闭"):
            self.task.settle(self.ui)
        self.assertEqual(self.clicks(), ["确认"] * 6)

    def test_single_kill_receipt_requires_both_lines_when_title_is_missing(self):
        for line in (("扫荡完成！", 480, 176), ("1只击破", 491, 214)):
            self.assertFalse(self.sweep.result(Frame(line, ("确认", 478, 478))))

    def test_failed_receipt_keeps_the_submitted_sweep_pending(self):
        self.serve([self.list], [self.detail, self.preview], [89, 59, 27])
        with patch.object(self.task, "settle", side_effect=UIError("没有确认回执")):
            report = self.task.run()
        self.assertEqual(report["status"], "blocked")
        self.assertIn("没有确认回执", report["pending_unreconciled"])
        self.assertEqual(self.clicks(), ["高难", "击败1只", "确认"])

    def test_multi_sweep_dialog_is_cancelled(self):
        self.preview.items.append(SimpleNamespace(text="扫荡2次", center=(500, 244), score=.99))
        self.serve([self.list], [self.detail, self.preview], [89, 59, 27])
        self.assertEqual(self.task.run()["status"], "blocked")
        self.assertEqual(self.clicks(), ["高难", "击败1只", "取消"])

    def test_daily_counter_anchors_label_and_rejects_lifetime_count(self):
        self.assertIsNone(self.sweep.remaining_today(Frame(("讨伐次数0/1", 902, 47))))
        self.assertIsNone(self.sweep.remaining_today(Frame(("合计讨伐数", 748, 47), ("1/1", 902, 47))))
        self.assertIsNone(self.sweep.remaining_today(Frame(("剩余挑战次数10/1", 902, 47))))
        self.assertIsNone(self.sweep.remaining_today(Frame(("剩余挑战次数0/1其他", 902, 47))))
        self.assertEqual(self.sweep.remaining_today(Frame(("剩余挑战次数0/1", 902, 47))), 0)
        self.assertEqual(self.sweep.remaining_today(Frame(("剩余讨伐数0/1", 677, 419))), 0)
        self.assertEqual(self.sweep.remaining_today(Frame(("剩余挑战次数", 740, 47), ("1/1", 902, 47))), 1)
