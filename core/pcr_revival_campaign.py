"""Use daily sweeps for map-style revivals in the combined activity task."""

from pcrscript.run_session import atomic_json
from pcrscript.tasks.task_revival_event import RevivalEventOnce

from core.pcr_revival_parts import current_part
from core.pcr_revival_sweep import run_in_revival_parts, summarize_revival_parts, sweep_map_part
from core.pcr_vh_sweep import SweepVeryHardBoss


class AutoMasRevivalEventOnce(RevivalEventOnce):
    # Reuse the entry observation if the event will be handled by the upstream
    # one-time flow. A daily split sweep must not write its once-per-event receipt.
    _entry_observed = False

    def enter(self):
        if not self._entry_observed:
            self._entry_observed = super().enter()
        return self._entry_observed

    def run(self, event=None):
        if event is None:
            return super().run()
        self.set_event(event)
        if not self.event_valid(event):
            return super().run()
        self.report_progress("进入复刻活动")
        self.enter()
        if self.layout != "map" or (not self.state.complete and current_part(self.ui.last, self.ui) is None):
            return super().run()

        vh = SweepVeryHardBoss(self.robot)

        def sweep_part(part, previous):
            self.report_progress(f"复刻{part} · 困难关卡扫荡")
            self.log(f"复刻批量扫荡：开始核对{part}困难关卡")
            hard = sweep_map_part(self)
            if hard["status"] == "already_complete":
                self.log(f"复刻批量扫荡：{part}困难关卡今日次数已用完")
            self.report_progress(f"复刻{part} · 非常困难首领扫荡")
            earlier = next((report["parts"]["高难"] for report in previous.values()
                            if report["parts"]["高难"].get("swept")), None)
            boss = vh.sweep_current_part(
                self, part=part, require_daily_counter=earlier is not None,
                previous_boss=earlier.get("boss_name") if earlier else None,
            )
            outcome = boss.get("reason") or {
                "already_complete": "当日剩余讨伐数为 0/1",
                "complete": "已核实扫荡 1 只",
            }.get(boss["status"])
            if outcome:
                self.log(f"复刻高难首领（{part}）：{outcome}")
            return summarize_revival_parts({"困难": hard, "高难": boss})

        try:
            self.report.update(summarize_revival_parts(run_in_revival_parts(self, sweep_part)))
            return self.report
        except Exception as error:
            self.report["status"] = "error"
            self.report["pending"].append(str(error))
            self.report["pending_unreconciled"] = f"复刻扫荡中断，消费结果未核实：{error}"
            self.ui.save("error")
            raise
        finally:
            atomic_json(self.ui.output / "report.json", self.report)


def install_revival_campaign():
    from pcrscript.tasks import task_revival_event

    task_revival_event.RevivalEventOnce = AutoMasRevivalEventOnce
