"""Use daily sweeps for a verified two-part revival in the combined activity task."""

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
        if self.state.complete or not self.event_valid(event):
            return super().run()
        self.report_progress("进入复刻活动")
        self.enter()
        if self.layout != "map" or current_part(self.ui.last) is None:
            return super().run()

        vh = SweepVeryHardBoss(self.robot)

        def sweep_part(part, previous):
            self.report_progress(f"复刻{part} · 困难关卡扫荡")
            hard = sweep_map_part(self)
            self.report_progress(f"复刻{part} · 非常困难首领扫荡")
            swept = any(report["parts"]["高难"].get("swept") for report in previous.values())
            boss = vh.sweep_current_part(self, require_daily_counter=swept)
            if boss.get("reason"):
                self.log(f"复刻{part}高难首领：{boss['reason']}")
            return summarize_revival_parts({"困难": hard, "高难": boss})

        self.report.update(summarize_revival_parts(run_in_revival_parts(self, sweep_part)))
        return self.report


def install_revival_campaign():
    from pcrscript.tasks import task_revival_event

    task_revival_event.RevivalEventOnce = AutoMasRevivalEventOnce
