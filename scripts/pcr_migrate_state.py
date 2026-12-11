"""Carry pcr-script task state to a newly installed revision."""

import argparse
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory


def migrate(tools_root: Path, project: Path) -> None:
    tools_root, project = tools_root.resolve(), project.resolve()
    receipt = tools_root / "pcr-automas" / "local.json"
    legacy = tools_root / "pcr-script"
    previous = legacy
    if receipt.is_file():
        try:
            state = json.loads(receipt.read_text(encoding="utf-8-sig"))
            previous = Path(state["pcr_root"])
        except (OSError, KeyError, TypeError, ValueError):
            pass
    if previous == legacy and not (legacy / "daily_task.py").is_file():
        candidates = [path for path in legacy.glob("pcr-script-*") if (path / "daily_task.py").is_file()]
        if len(candidates) == 1:
            previous = candidates[0]
    previous = previous.resolve()
    if project == previous or not previous.is_relative_to(tools_root):
        return
    if not (previous / "daily_task.py").is_file():
        return

    daily = previous / "cache" / "daily"
    stadium = previous / "cache" / "game" / "battle_stadium"
    for source in (*daily.glob("*_state"), stadium):
        destination = project / source.relative_to(previous)
        if not source.is_dir() or destination.exists():
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".pcr-state-", dir=destination.parent) as temporary:
            staged = Path(temporary) / "state"
            copytree(source, staged)
            staged.rename(destination)
        print(f"PCR task state: {destination}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tools_root", type=Path)
    parser.add_argument("project", type=Path)
    args = parser.parse_args()
    migrate(args.tools_root, args.project)
