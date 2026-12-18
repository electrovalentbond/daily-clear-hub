import importlib
import re
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch


class EventUIError(RuntimeError):
    pass


class Frame:
    def __init__(self, *rows):
        self.items = [SimpleNamespace(text=text, center=(x, y), score=.99) for text, x, y in rows]

    def find(self, pattern, roi=(0, 0, 960, 540), exact=False):
        search = re.fullmatch if exact else re.search
        x1, y1, x2, y2 = roi
        return next(
            (item for item in self.items if x1 <= item.center[0] <= x2 and y1 <= item.center[1] <= y2
             and search(pattern, item.text)),
            None,
        )

    def text(self, roi):
        x1, y1, x2, y2 = roi
        return " ".join(item.text for item in self.items
                        if x1 <= item.center[0] <= x2 and y1 <= item.center[1] <= y2)

    def all(self, pattern, roi):
        x1, y1, x2, y2 = roi
        return [item for item in self.items if x1 <= item.center[0] <= x2 and y1 <= item.center[1] <= y2
                and re.search(pattern, item.text)]

    def blue_button(self, item):
        return item is not None


class PCRRevivalSweepTest(unittest.TestCase):
    def setUp(self):
        self.revival = Mock()
        modules = {
            "pcrscript.game_ui.abyss_subjugation": SimpleNamespace(sweep_cost=Mock()),
            "pcrscript.game_ui.event_layout": SimpleNamespace(event_layout=lambda _: None),
            "pcrscript.game_ui.screen": SimpleNamespace(EventUIError=EventUIError,
                                                       normalized=lambda text: "".join(text.split())),
            "pcrscript.run_session": SimpleNamespace(clock=SimpleNamespace(time=lambda: 50, sleep=Mock())),
            "pcrscript.tasks": SimpleNamespace(BaseTask=object),
            "pcrscript.tasks.event_sweep": SimpleNamespace(HardSweep=Mock()),
            "pcrscript.tasks.revival_map": SimpleNamespace(RevivalMap=Mock()),
            "pcrscript.tasks.task_home": SimpleNamespace(ToHomePage=Mock()),
            "pcrscript.tasks.task_revival_event": SimpleNamespace(RevivalEventOnce=self.revival),
            "pcrscript.templates": SimpleNamespace(ImageTemplate=Mock()),
        }
        self.enterContext(patch.dict(sys.modules, modules))
        self.sweep = importlib.import_module("core.pcr_revival_sweep")
        self.ui = Mock()
        self.runner = SimpleNamespace(ui=self.ui, check_deadline=Mock(), log=Mock(), report={}, report_progress=Mock())
        self.flow = self.sweep.MapHardSweep(self.runner)
        self.ui.number.side_effect = lambda frame, roi: (
            int(item.text) if (item := frame.find(r"\d+", roi, exact=True)) else None
        )
        self.ui.read_region.side_effect = lambda frame, _roi, *, classify=True: frame

    def detail(self, remaining, *, stage="1-3", tickets="120", stamina="90", after="70", count=1):
        return Frame((f"活动关卡{stage}", 196, 46), ("剩余挑战次数", 851, 388),
                     (f"{remaining}/3", 902, 414), (tickets, 860, 283),
                     (stamina, 683, 414), (after, 740, 414), (f"使用{count}张", 750, 333),
                     ("取消", 668, 455))

    def test_revival_entry_does_not_use_once_per_event_state(self):
        event = SimpleNamespace(startTimestamp=10, endTimestamp=90, name="复刻", extras={"event_id": 1})
        robot = SimpleNamespace(_event_news=SimpleNamespace(revival=event), _task_output="run/task")
        runner = self.revival.return_value
        runner.report = {}
        self.assertIs(self.sweep.enter_active_revival(robot), runner)
        self.revival.assert_called_once_with(robot, options={"collect_house_stamina": False, "output": "run/task"})
        runner.enter.assert_called_once_with()
        runner.run.assert_not_called()
        runner.set_event.assert_not_called()
        event.endTimestamp = 50
        self.assertIsNone(self.sweep.enter_active_revival(robot))

    def test_wrong_stage_and_inconsistent_preview_cannot_submit(self):
        for frame, reason in ((self.detail(1, stage="1-2"), "剩余次数"),
                              (self.detail(2, after="73", count=2), "预览")):
            with self.subTest(reason=reason), self.assertRaisesRegex(EventUIError, reason):
                self.flow.sweep_stage(frame, "1-3")
        self.ui.click.assert_not_called()

    def test_known_shortage_skips_without_a_click(self):
        self.assertEqual(self.flow.sweep_stage(self.detail(2, tickets="0"), "1-3"), 0)
        self.assertIn("不足", self.runner.report["sweep_skipped"]["1-3"])
        self.ui.click.assert_not_called()

    def test_half_stamina_sweep_confirms_once_and_waits_for_updated_attempts(self):
        confirm = Frame(("扫荡确认", 478, 141), ("要消耗扫荡券和体力通关关卡吗", 480, 227),
                        ("确认", 591, 370))
        result = Frame(("扫荡结果", 478, 40), ("跳过", 476, 475))
        self.ui.capture.side_effect = [self.detail(3, count=2, tickets="2", after="70"),
                                       confirm, confirm, result, self.detail(3), self.detail(1)]
        initial = self.detail(3, tickets="2", after="80")
        self.assertEqual(self.flow.sweep_stage(initial, "1-3"), 2)
        actions = [call.args[0] for call in self.ui.click.call_args_list]
        self.assertEqual([item if isinstance(item, tuple) else item.text for item in actions],
                         [(878, 333), "使用2张", "确认", "跳过"])
        self.assertIn("剩余 1 次", self.runner.report["sweep_skipped"]["1-3"])

    def test_legacy_cost_rows_confirm_only_the_planned_sweep(self):
        confirmation = Frame(("扫荡券确认", 478, 141), ("消耗体力", 330, 247), ("消耗券", 330, 281),
                             ("取消", 378, 370), ("确认", 591, 370))
        with patch.object(self.sweep, "sweep_cost") as cost:
            for actual_tickets, actual_stamina in ((1, 20), (2, 20), (1, 40), (1, None)):
                with self.subTest(tickets=actual_tickets, stamina=actual_stamina):
                    cost.reset_mock()
                    self.ui.click.reset_mock()
                    cost.side_effect = [actual_tickets, actual_stamina]
                    self.ui.capture.side_effect = [confirmation, confirmation, self.detail(1)]
                    if (actual_tickets, actual_stamina) == (1, 20):
                        self.flow.settle("1-3", 1, 1, 20)
                        self.ui.click.assert_called_once_with(confirmation.items[-1])
                    else:
                        with self.assertRaisesRegex(EventUIError, "扫荡确认与计划不符"):
                            self.flow.settle("1-3", 1, 1, 20)
                        self.ui.click.assert_not_called()
                    self.assertEqual(cost.call_args_list, [call(self.ui, confirmation, "消耗券"),
                                                           call(self.ui, confirmation, "消耗体力")])

    def test_sweep_result_covers_updated_counter_until_the_receipt_is_closed(self):
        confirm = Frame(("扫荡券确认", 478, 141), ("要消耗扫荡券和体力通关关卡吗", 480, 227),
                        ("确认", 591, 370))
        obscured = [("缪斯镇1-1", 113, 52), ("剩余挑战次数", 807, 415), ("0/3", 905, 414)]
        receipt = Frame(*obscured, ("扫荡完成！", 479, 204), ("合计获得报酬", 329, 267), ("确认", 478, 478))
        self.ui.capture.side_effect = [confirm, Frame(*obscured), receipt, self.detail(0, stage="1-1")]
        self.flow.settle("1-1", 0, 3, 24)
        self.assertEqual(self.ui.click.call_args_list, [call(confirm.items[-1]), call(receipt.items[-1])])

    def test_leaving_stage_also_closes_a_late_sweep_receipt(self):
        receipt = Frame(("扫荡结果", 479, 42), ("确认", 478, 478))
        detail = self.detail(0, stage="1-1")

        def wait(ready, _, *, timeout, handle):
            self.assertFalse(ready(receipt))
            handle(receipt)
            self.assertTrue(ready(detail))
            return detail

        self.ui.wait.side_effect = wait
        self.flow.leave_stage("1-1")
        self.assertEqual(self.ui.click.call_args_list, [call(receipt.items[-1]), call(detail.items[-1])])

    def test_replenish_prompt_never_confirms(self):
        self.ui.capture.return_value = Frame(("恢复挑战次数", 470, 144), ("取消", 370, 371),
                                             ("确认", 590, 371))
        with self.assertRaisesRegex(EventUIError, "停止消费"):
            self.flow.settle("1-3", 0, 1, 20)
        self.assertEqual([call.args[0].text for call in self.ui.click.call_args_list], ["取消"])

    def test_reads_map_number_in_a_tight_crop_anchored_to_attempt_badge(self):
        initial = Frame()
        enlarged = Frame(("3/3", 126, 190), ("1-5", 666, 357))
        self.ui.read_region.side_effect = [enlarged, Frame(("1-1", 71, 249))]
        label = self.sweep.map_stage_label(self.ui, initial, "1-1")
        self.assertEqual(label.center, (71, 249))
        self.assertEqual(self.ui.read_region.call_args_list, [
            call(initial, self.sweep.MAP_LABELS, classify=False),
            call(initial, (51, 238, 94, 268), classify=False),
        ])
        self.ui.click.assert_not_called()

    def test_missing_first_stage_label_can_use_the_previous_stage_in_detail(self):
        screen = Frame(("1-3", 396, 408), ("1-2", 181, 416))
        self.flow.open_hard = Mock(return_value=screen)
        neighbor = self.detail(3, stage="1-2")
        wanted = self.detail(3, stage="1-1")
        detail_frames = iter([neighbor, wanted])

        def wait(predicate, message, *, timeout):
            frame = next(detail_frames)
            if not predicate(frame):
                raise EventUIError(message)
            return frame

        self.ui.wait.side_effect = wait
        self.assertIs(self.flow.stage("1-1"), wanted)
        self.assertEqual(self.ui.click.call_args_list, [call((181, 361)), call(self.sweep.PREVIOUS_STAGE)])
        self.ui.swipe.assert_not_called()

    def test_obscured_final_stage_can_use_an_adjacent_number_read_below_its_badge(self):
        screen = Frame()
        enlarged = Frame(("3/3", 600, 246))
        adjacent = Frame(("1-4", 552, 302))
        self.flow.open_hard = Mock(return_value=screen)
        self.ui.read_region.side_effect = [enlarged, Frame(), Frame(), adjacent]
        details = iter([self.detail(3, stage="1-4"), self.detail(3, stage="1-5")])

        def wait(predicate, _, *, timeout):
            frame = next(details)
            self.assertTrue(predicate(frame))
            return frame

        self.ui.wait.side_effect = wait
        self.assertIsNotNone(self.flow.stage("1-5"))
        self.assertEqual(self.ui.click.call_args_list, [call((552, 247)), call(self.sweep.NEXT_STAGE)])
        self.ui.swipe.assert_not_called()

    def test_first_stage_still_requires_a_matching_detail_title(self):
        screen = Frame(("1-2", 181, 416))
        self.flow.open_hard = Mock(return_value=screen)
        wrong = self.detail(3, stage="1-2")

        def wait(predicate, message, *, timeout):
            if not predicate(wrong):
                raise EventUIError(message)
            return wrong

        self.ui.wait.side_effect = wait
        with self.assertRaisesRegex(EventUIError, "确认复刻困难 1-1 详情"):
            self.flow.stage("1-1")
        self.assertEqual(self.ui.click.call_args_list, [call((181, 361)), call(self.sweep.PREVIOUS_STAGE)])

    def bulk_screen(self, *, preview=False, extra=()):
        if preview:
            labels = [
                ("一键扫荡确认", 470, 45), ("挑战", 590, 482), ("取消", 340, 482), ("40", 245, 358),
            ]
            for number, y in enumerate(range(100, 301, 50), 1):
                labels.extend(((f"活动关卡H-{number}", 160, y), ("1", 860, y + 15)))
        else:
            labels = [
                ("关卡一览", 470, 45), ("全部勾选", 828, 102), ("一键扫荡", 814, 485), ("1", 803, 415),
            ]
            for number, y in enumerate(range(140, 341, 50), 1):
                labels.extend(((f"活动关卡H-{number}", 160, y), ("1/3", 460, y + 24)))
        return Frame(*labels, *extra)

    def bulk_setup(self, preview):
        self.flow.open_hard = Mock(return_value=Frame(("扫荡", 919, 151)))
        self.flow.bulk_list = Mock(return_value=self.bulk_screen())
        self.flow.settle_bulk = Mock()
        self.ui.wait.side_effect = lambda predicate, description, **kwargs: preview if predicate(preview) else None

    def test_map_bulk_uses_top_right_entry_and_confirms_verified_five_row_plan(self):
        preview = self.bulk_screen(preview=True)
        self.bulk_setup(preview)
        plan = dict.fromkeys(self.sweep.HARD_MAP_STAGES, 1)
        self.assertEqual(self.flow.try_bulk(), plan)
        self.flow.settle_bulk.assert_called_once_with(plan)
        self.assertEqual(self.ui.click.call_args_list, [
            call((919, 140)),
            *(call((851, y + 16), delay=.2) for y in range(140, 341, 50)),
            call(self.flow.bulk_list.return_value.items[2]), call(preview.items[1]),
        ])

    def test_bulk_entry_can_be_read_in_a_focused_crop(self):
        full_frame = Frame()
        self.ui.read_region.side_effect = None
        self.ui.read_region.return_value = Frame(("扫荡", 919, 151))
        self.assertTrue(self.flow.click_bulk_entry(full_frame))
        self.ui.read_region.assert_called_once_with(full_frame, self.sweep.BULK_ENTRANCE_LABEL, classify=False)
        self.ui.click.assert_called_once_with((919, 140))

    def test_bulk_entry_retries_only_while_the_hard_map_is_still_verified(self):
        map_frame = Frame(("扫荡", 919, 151))
        selector = self.bulk_screen()
        self.flow.open_hard = Mock(return_value=map_frame)
        self.flow.bulk_list = Mock(side_effect=[EventUIError("列表超时"), selector])
        self.flow.on_hard_tab = Mock(return_value=True)
        self.ui.capture.return_value = map_frame
        with patch.object(self.sweep, "event_layout", return_value="map"):
            self.assertIs(self.flow.open_bulk_from_hard(), selector)
        self.assertEqual(self.ui.click.call_args_list, [call((919, 140)), call((919, 130))])

        self.ui.click.reset_mock()
        self.flow.bulk_list.side_effect = EventUIError("列表超时")
        with self.assertRaisesRegex(EventUIError, "列表超时"):
            self.flow.open_bulk_from_hard()
        self.ui.click.assert_called_once_with((919, 140))

    def test_bulk_never_confirms_if_an_extra_normal_stage_is_in_preview(self):
        self.bulk_setup(self.bulk_screen(preview=True, extra=(("活动关卡N-1", 160, 345),)))
        self.assertIsNone(self.flow.try_bulk())
        self.flow.settle_bulk.assert_not_called()
        self.assertEqual(self.ui.click.call_args_list[-1], call(self.flow.bulk_list.return_value.items[2]))
        self.assertEqual(self.ui.expect_click.call_args_list, [
            call("取消", (160, 440, 715, 529), exact=True),
            call("取消", self.sweep.BULK_CANCEL, exact=True),
        ])

    def test_legacy_bulk_rows_use_the_separate_hard_badge_and_match_the_preview_names(self):
        selector = Frame(("关卡一览", 470, 45), ("全选", 828, 102), ("一键扫荡", 814, 485), ("1", 803, 415),
                         ("缪斯镇1-1", 165, 145), ("普通", 225, 173),
                         ("缪斯镇1-1", 165, 210), ("困难", 225, 238), ("1/3", 467, 238),
                         ("缪斯镇1-2", 165, 275), ("HARD", 225, 303), ("1/3", 467, 303))
        preview = Frame(("一键扫荡确认", 470, 45), ("挑战", 590, 482), ("16", 245, 358),
                        ("缪斯镇1-1", 165, 140), ("困难", 225, 162), ("1", 860, 160),
                        ("缪斯镇1-2", 165, 200), ("剩余挑战次数:1/3", 440, 228), ("1", 860, 220))
        self.bulk_setup(preview)
        self.flow.bulk_list.return_value = selector
        self.assertEqual(self.flow.try_bulk(), {"1-1": 1, "1-2": 1})
        self.assertEqual(self.ui.click.call_args_list, [call((919, 140)), call((851, 226), delay=.2),
                                                       call((851, 291), delay=.2), call(selector.items[2]),
                                                       call(preview.items[1])])
        self.flow.settle_bulk.assert_called_once_with({"1-1": 1, "1-2": 1})
        self.assertLess(self.ui.swipe.call_count, 5)

    def test_same_themed_title_with_normal_badge_is_rejected_in_the_preview(self):
        preview = Frame(("缪斯镇1-1", 165, 140), ("普通", 225, 164))
        self.assertIsNone(self.sweep.bulk_preview_rows(preview, {"缪斯镇1-1": "1-1"}))

    def test_selected_footer_allows_preview_if_a_checked_row_is_clipped(self):
        preview = Frame(("一键扫荡确认", 470, 45), ("挑战", 590, 482), ("132", 245, 358),
                        *[(f"活动关卡H-{i}", 160, 100 + (i - 1) * 50) for i in range(1, 6)],
                        *[("3", 860, 115 + (i - 1) * 50) for i in range(1, 6)])
        selector = Frame(("关卡一览", 481, 42), ("解除所有勾选", 851, 112),
                         ("体力", 66, 403), ("549", 311, 401), ("417", 421, 402),
                         ("券", 72, 432), ("282724", 300, 431), ("282709", 406, 430),
                         ("3", 807, 413), ("一键扫荡", 811, 478))
        counts = {f"1-{i}": (f"活动关卡H-{i}", 3) for i in range(1, 6)}
        self.bulk_setup(preview)
        self.flow.bulk_list.return_value = selector
        self.flow.bulk_counts = Mock(side_effect=[counts, {key: value for key, value in counts.items() if key != "1-2"}])
        expected = dict.fromkeys(counts, 3)
        self.assertEqual(self.flow.bulk_footer_cost(selector), (132, 15))
        self.assertEqual(self.flow.try_bulk(), expected)
        self.flow.settle_bulk.assert_called_once_with(expected)
        self.assertEqual(self.ui.click.call_args_list[-2:], [call(selector.items[-1]), call(preview.items[1])])

    def test_bulk_truncated_title_and_clipped_fourth_row_require_a_second_page(self):
        first = Frame(("键扫荡确认", 493, 42), ("缪斯镇1-2", 101, 312), ("15", 873, 381),
                      *[(f"缪斯镇1-{5-i}", 101, 118 + i * 65) for i in range(3)],
                      *[("困难", 224, 145 + i * 65) for i in range(3)],
                      *[("3", 879, 143 + i * 65) for i in range(3)])
        second = Frame(("键扫荡确认", 493, 42), ("缪斯镇1-2", 101, 204), ("困难", 224, 231),
                       ("3", 879, 229), ("缪斯镇1-1", 101, 269), ("困难", 224, 296), ("3", 879, 294),
                       ("挑战", 588, 478), ("132", 243, 360))
        selector = Frame(("全部勾选", 828, 102), ("键扫荡", 814, 485), ("3", 807, 413))
        counts = {f"1-{n}": (f"缪斯镇1-{n}", 3) for n in range(1, 6)}
        self.bulk_setup(first)
        self.flow.bulk_list.return_value = selector
        self.flow.bulk_counts = Mock(return_value=counts)
        self.flow.bulk_footer_cost = Mock(return_value=(132, 15))
        pages = iter((first, second))

        def wait(predicate, description, **kwargs):
            page = next(pages)
            self.assertTrue(predicate(page), description)
            return page

        self.ui.wait.side_effect = wait
        plan = dict.fromkeys(counts, 3)
        self.assertEqual(self.flow.try_bulk(), plan)
        self.ui.swipe.assert_called_once()
        self.flow.settle_bulk.assert_called_once_with(plan)
        self.assertEqual(self.ui.click.call_args_list[-1], call(second.items[-2]))
        self.assertTrue(self.sweep.sweep_result(Frame(("键扫荡结果", 493, 42))))

    def test_extra_sweeps_in_the_footer_block_submission(self):
        self.bulk_setup(self.bulk_screen(preview=True, extra=(("合计扫荡次数", 842, 351), ("6", 873, 381))))
        self.assertIsNone(self.flow.try_bulk())
        self.flow.settle_bulk.assert_not_called()
        self.assertEqual(self.ui.click.call_args_list[-1], call(self.flow.bulk_list.return_value.items[2]))

    def test_bulk_title_crop_never_accepts_a_receipt_or_body_as_confirmation(self):
        frame = Frame(("键扫荡结果", 493, 42), ("一键扫荡确认", 480, 145))
        self.assertFalse(self.flow.bulk_preview_visible(frame))
        self.ui.read_region.side_effect = None
        self.ui.read_region.return_value = Frame(("一键扫荡确认", 480, 42))
        self.assertTrue(self.flow.bulk_preview_visible(Frame()))

    def test_confirmation_reads_another_page_only_with_verified_selector_totals(self):
        first = Frame(("一键扫荡确认", 480, 40), ("活动关卡H-1", 160, 145), ("3", 861, 170))
        second = Frame(("一键扫荡确认", 480, 40), ("活动关卡H-2", 160, 145), ("3", 861, 170))
        self.ui.wait.return_value = second
        plan = {"1-1": 3, "1-2": 3}
        self.assertEqual(self.flow.bulk_confirmation_counts(first, plan, {}, can_scroll=False), (first, {"1-1": 3}))
        self.ui.swipe.assert_not_called()
        self.assertEqual(self.flow.bulk_confirmation_counts(first, plan, {}, can_scroll=True), (second, plan))
        self.ui.swipe.assert_called_once()

    def test_a_themed_row_without_hard_or_a_labelled_daily_limit_is_not_selected(self):
        list_frame = Frame(("缪斯镇1-1", 165, 145), ("1/3", 467, 172))
        self.flow.bulk_list = Mock(return_value=list_frame)
        self.assertEqual(self.flow.bulk_counts(list_frame), {})
        self.ui.click.assert_not_called()

    def test_bulk_results_are_only_followed_by_checks_for_unverified_stages(self):
        self.flow.try_bulk = Mock(return_value={"1-1": 3, "1-3": 0, "1-4": 1, "1-5": 0})
        self.flow.stage = Mock(return_value=None)
        self.assertTrue(self.flow.run())
        self.flow.stage.assert_called_once_with("1-2")
        self.assertEqual(self.runner.report["sweep_counts"], {"1-1": 3, "1-2": 0, "1-3": 0, "1-4": 1, "1-5": 0})

    def test_bulk_does_not_submit_again_when_counts_stay_nonzero(self):
        screen = self.bulk_screen()
        self.ui.capture.return_value = screen
        with self.assertRaisesRegex(EventUIError, "不再重复扫荡"):
            self.flow.settle_bulk({"1-1": 1})
        self.ui.click.assert_not_called()

    def test_late_receipt_interrupts_scroll_and_never_clicks_the_underlying_sweep(self):
        stale = Frame(("关卡一览", 470, 45), ("兰德索尔近郊1-2", 126, 180),
                      ("困难", 224, 206), ("0/3", 460, 206))
        receipt = Frame(("扫荡结果", 478, 42), ("扫荡完成！", 478, 203), ("合计获得报酬", 329, 266),
                        ("报酬一览", 608, 416), ("确认", 477, 477), ("键扫荡", 819, 478),
                        ("仅选择了今日无法挑战的", 148, 471), ("关卡一览", 470, 45))
        settled = Frame(("关卡一览", 470, 45), ("兰德索尔近郊1-1", 124, 242),
                        ("困难", 224, 270), ("0/3", 460, 270))
        self.ui.capture.side_effect = [stale] * 4
        self.flow.leave_bulk = Mock()

        def wait(predicate, description, *, timeout, handle):
            self.assertFalse(predicate(receipt))
            handle(receipt)
            self.assertTrue(predicate(settled))
            return settled

        self.ui.wait.side_effect = wait
        self.flow.settle_bulk({"1-1": 3, "1-2": 3})
        self.ui.click.assert_called_once_with(receipt.items[4])
        self.ui.swipe.assert_called_once()
        self.flow.leave_bulk.assert_called_once_with()

    def test_transient_list_before_receipt_is_not_scrolled_or_accepted(self):
        stale = Frame(("关卡一览", 470, 45), ("活动关卡H-1", 160, 160), ("0/3", 460, 181))
        receipt = Frame(("扫荡结果", 478, 42), ("确认", 477, 477))
        self.ui.capture.side_effect = [stale, receipt, stale]
        self.flow.leave_bulk = Mock()
        self.flow.settle_bulk({"1-1": 3})
        self.ui.click.assert_called_once_with(receipt.items[1])
        self.ui.swipe.assert_not_called()
        self.flow.leave_bulk.assert_called_once_with()

    def test_bulk_return_to_map_only_reopens_list_to_verify_counts(self):
        receipt = Frame(("扫荡结果", 475, 45), ("跳过", 485, 475))
        map_frame = Frame(("扫荡", 919, 151))
        settled = Frame(("关卡一览", 470, 45), ("活动关卡H-1", 160, 160), ("0/3", 460, 181))
        self.ui.capture.side_effect = [receipt, map_frame]
        self.flow.bulk_list = Mock(return_value=settled)
        self.flow.on_hard_tab = Mock(return_value=True)
        self.flow.leave_bulk = Mock()
        with patch.object(self.sweep, "event_layout", return_value="map"):
            self.flow.settle_bulk({"1-1": 1})
        self.assertEqual(self.ui.click.call_args_list, [call(receipt.items[1]), call((919, 140))])
        self.flow.leave_bulk.assert_called_once_with()

    def test_exhausted_legacy_row_is_verified_without_resubmitting_after_receipt(self):
        receipt = Frame(("扫荡结果", 475, 45), ("确认", 485, 475))
        selector = Frame(("关卡一览", 470, 45), ("今日无法挑战", 460, 181))
        self.ui.capture.side_effect = [receipt, selector]
        self.flow.bulk_counts = Mock(return_value={})
        self.flow.leave_bulk = Mock()
        self.flow.stage = Mock(return_value=self.detail(0, stage="1-1"))
        self.flow.leave_stage = Mock()
        self.flow.settle_bulk({"1-1": 3})
        self.assertEqual(self.ui.click.call_args_list, [call(receipt.items[1])])
        self.flow.stage.assert_called_once_with("1-1")
        self.flow.leave_stage.assert_called_once_with("1-1")

    def test_split_starts_on_visible_part_and_does_not_switch_after_block(self):
        screen = Frame()
        self.ui.last = self.ui.capture.return_value = screen
        complete = {"status": "complete", "swept": 1}
        blocked = {"status": "blocked", "reason": "未核实回执"}
        switch = Mock()
        module = SimpleNamespace(current_part=lambda frame, ui: "后篇", switch_part=switch)
        with patch.dict(sys.modules, {"core.pcr_revival_parts": module}):
            action = Mock(side_effect=[complete, blocked])
            parts = self.sweep.run_in_revival_parts(self.runner, action)
            self.assertEqual(parts, {"后篇": complete, "前篇": blocked})
            self.assertEqual(action.call_args_list, [call("后篇", {}), call("前篇", {"后篇": complete})])
            switch.assert_called_once_with(self.runner, screen, "前篇")
            self.assertEqual(self.sweep.summarize_revival_parts(parts)["pending"], ["前篇：未核实回执"])
            summary = self.sweep.summarize_revival_parts({
                "后篇": self.sweep.summarize_revival_parts({
                    "困难": complete, "高难": {"status": "unavailable", "reason": "金锁"},
                }),
                "前篇": self.sweep.summarize_revival_parts({
                    "困难": complete, "高难": {**blocked, "pending_unreconciled": "已提交扫荡，等待回执"},
                }),
            })
            self.assertEqual(summary["status"], "partial")
            self.assertEqual(summary["pending"], ["前篇：高难：未核实回执"])
            self.assertEqual(summary["pending_unreconciled"], "前篇：高难：已提交扫荡，等待回执")

            switch.reset_mock()
            self.assertEqual(self.sweep.run_in_revival_parts(self.runner, Mock(return_value=blocked)), {"后篇": blocked})
            switch.assert_not_called()

    def test_short_blue_preview_is_read_apart_from_arrow_and_counter(self):
        frame = self.detail(3, stage="1-4", stamina="46", after="19", count=3)
        number = self.ui.number.side_effect
        self.ui.number.side_effect = lambda frame, roi: None if roi[0] == 707 else number(frame, roi)
        self.flow.settle = Mock()
        self.ui.number_crop.return_value = None
        with self.assertRaisesRegex(EventUIError, "无法读取"):
            self.flow.sweep_stage(frame, "1-4")
        self.ui.click.assert_not_called()
        self.ui.number_crop.return_value = 19
        self.assertEqual(self.flow.sweep_stage(frame, "1-4"), 3)
        self.ui.number_crop.assert_called_with(frame, (712, 401, 752, 425))
        self.flow.settle.assert_called_once_with("1-4", 0, 3, 27)
        self.ui.click.assert_called_once()

    def test_named_revival_stage_reads_stamina_below_recovery_timer(self):
        screen = Frame(("缪斯镇1-2", 113, 52), ("剩余挑战次数", 807, 415), ("3/3", 905, 414),
                       ("282730张", 870, 286), ("681", 685, 414), ("657", 726, 414),
                       ("使用3张", 756, 334), ("00:00后回复体力", 668, 394))
        original_number = self.ui.number.side_effect
        self.ui.number.side_effect = lambda frame, roi: (
            None if roi == self.sweep.STAMINA_AFTER else original_number(frame, roi)
        )
        self.flow.settle = Mock()
        self.assertEqual(self.flow.sweep_stage(screen, "1-2"), 3)
        self.flow.settle.assert_called_once_with("1-2", 0, 3, 24)
        self.ui.click.assert_called_once_with(screen.find("使用3张", exact=True))
