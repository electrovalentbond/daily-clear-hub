"""Carry pcr-script state and its public game database across revisions."""

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.pcr_history import clean_daily_runs


def migrate_masterdata(previous: Path, project: Path) -> None:
    source = previous / "cache" / "redive_cn.db"
    destination = project / "cache" / source.name
    if not source.is_file() or destination.exists():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".pcr-db-", dir=destination.parent) as temporary:
        staged = Path(temporary) / source.name
        try:
            with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original, \
                 closing(sqlite3.connect(staged)) as snapshot:
                original.backup(snapshot)
        except sqlite3.Error as error:
            print(f"PCR 静态数据库缓存迁移失败，将由 pcr-script 重新下载：{error}", flush=True)
            return
        # pcr-script validates the schema and freshness when it opens this snapshot.
        staged.rename(destination)
    print(f"PCR 静态数据库缓存已迁移：{destination}", flush=True)


def migrate(tools_root: Path, project: Path) -> None:
    tools_root, project = tools_root.resolve(), project.resolve()
    receipt = tools_root / "pcr-automas" / "local.json"
    legacy_root = tools_root / "pcr-script"
    legacy = legacy_root
    if not (legacy / "daily_task.py").is_file():
        candidates = [path for path in legacy.glob("pcr-script-*") if (path / "daily_task.py").is_file()]
        if len(candidates) == 1:
            legacy = candidates[0]
    previous = legacy
    if receipt.is_file():
        try:
            state = json.loads(receipt.read_text(encoding="utf-8-sig"))
            previous = Path(state["pcr_root"])
        except (OSError, KeyError, TypeError, ValueError):
            pass
    previous = previous.resolve()
    if previous == legacy_root:
        previous = legacy.resolve()
    # A previous update may already have switched the receipt to the new install.
    for candidate in dict.fromkeys((previous, legacy.resolve())):
        if candidate != project and candidate.is_relative_to(tools_root) and (candidate / "daily_task.py").is_file():
            migrate_masterdata(candidate, project)
    if project == previous or not previous.is_relative_to(tools_root) or not (previous / "daily_task.py").is_file():
        return

    clean_daily_runs(previous)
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
