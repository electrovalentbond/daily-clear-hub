"""Remove successful pcr-script diagnostics without touching game state."""

import json
import re
import shutil
from pathlib import Path


VERIFIED_TASK_STATUSES = {"complete", "already_complete", "unavailable"}
UNVERIFIED_INDIVIDUAL_TASKS = frozenset({
    "free_gacha", "normal_gacha", "arena", "princess_arena", "research",
    "adventure_daily", "quick_clean", "shop_buy",
})
_RUN_NAME = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9]+-[0-9a-f]{6}")


def _successful(run: Path) -> bool:
    status = json.loads((run / "status.json").read_text(encoding="utf-8-sig"))
    if not (isinstance(status, dict) and status.get("name") == "daily"
            and status.get("state") == "finished" and status.get("errors") == 0):
        return False
    report = json.loads((run / "summary.json").read_text(encoding="utf-8-sig"))
    tasks = report.get("tasks") if isinstance(report, dict) else None
    if not isinstance(tasks, list) or not tasks or not all(
        isinstance(task, dict) and isinstance(task.get("task"), str) and isinstance(task.get("status"), str)
        for task in tasks
    ):
        return False
    if report.get("status") == "complete" and report.get("verified") is True:
        return all(task["status"] in VERIFIED_TASK_STATUSES for task in tasks)
    # AUTO-MAS treats a clean execution of these single legacy tasks as success.
    return (report.get("status") == "finished" and report.get("verified") is False
            and len(tasks) == 1 and tasks[0]["task"] in UNVERIFIED_INDIVIDUAL_TASKS
            and tasks[0]["status"] == "finished")


def clean_daily_runs(project: Path, log=print) -> None:
    removed = 0
    try:
        root = project.resolve()
        runs = root / "cache" / "daily" / "runs"
        if not runs.is_dir() or runs.resolve() != runs:
            return
        for run in runs.iterdir():
            if not _RUN_NAME.fullmatch(run.name):
                continue
            try:
                if not run.is_dir() or run.resolve() != run or not _successful(run):
                    continue
                if any(item.name.startswith("incident-") for item in run.iterdir()):
                    continue
                shutil.rmtree(run)
                removed += 1
            except (FileNotFoundError, ValueError):
                continue  # Incomplete, unreadable or already cleaned by another worker.
            except (OSError, RuntimeError) as exc:
                log(f"跳过清理 PCR 运行记录 {run.name}（{exc}）")
    except (OSError, RuntimeError) as exc:
        log(f"无法检查 PCR 运行记录（{exc}）")
    if removed:
        log(f"已清理 {removed} 条 PCR 成功运行记录")
