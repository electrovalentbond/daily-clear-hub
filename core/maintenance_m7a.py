"""Fallback for rate-limited AUTO-MAS March7th Assistant GitHub updates."""

import re
import shutil
import subprocess
from contextlib import ExitStack
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory, mkdtemp

from core.maintenance_mas import UpdateReport
from core.maintenance_mfw_archive import official_zip_release, prepare_zip_release

M7A_REPO = "moesnow/March7thAssistant"
M7A_ZIP = "March7thAssistant_full.zip"
_EXE = "March7th Assistant.exe"
_MARKER = PurePosixPath("assets/config/version.txt")


def _version(marker: Path) -> tuple[int, ...]:
    value = marker.read_text(encoding="utf-8-sig").strip()
    if not re.fullmatch(r"v?\d{4}\.\d{1,2}\.\d{1,2}", value):
        raise ValueError(f"三月七版本标记无效：{marker}")
    return tuple(map(int, value.removeprefix("v").split(".")))


def _check_idle(root: Path, idle) -> None:
    idle()
    if (root / ".automas_update/journal.json").exists():
        raise ValueError("三月七存在未完成的 AUTO-MAS 更新，请先恢复")
    tasks = subprocess.run(["tasklist.exe", "/FO", "CSV", "/NH"], capture_output=True, check=True, timeout=20)
    if any(name in tasks.stdout.lower() for name in (
        b'"march7th assistant.exe"', b'"march7th launcher.exe"', b'"march7th updater.exe"', b'"m7a.exe"',
    )):
        raise ValueError("请先退出三月七和启动器再更新")


def _install(root: Path, stage: Path, verify) -> None:
    # Keep local files outside the package. Commit the version marker last.
    files = [p.relative_to(stage) for p in stage.rglob("*") if p.is_file()]
    files.remove(Path(_MARKER))
    files.append(Path(_MARKER))
    backup = Path(mkdtemp(prefix=".m7a-backup-", dir=root.parent))
    with ExitStack() as rollback:
        for relative in files:
            target = root / relative
            if not target.resolve().is_relative_to(root) or target.is_symlink() or target.is_dir():
                raise ValueError(f"三月七目标路径异常：{relative}")
            if relative.as_posix().casefold() == "config.yaml" and target.exists():
                continue
            if target.exists():
                old = backup / relative
                old.parent.mkdir(parents=True, exist_ok=True)
                target.replace(old)
                rollback.callback(old.replace, target)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                rollback.callback(target.unlink, missing_ok=True)
            (stage / relative).replace(target)
        verify(root / _MARKER)
        rollback.pop_all()
    shutil.rmtree(backup, ignore_errors=True)


def maintain_m7a(root: Path, metadata: dict, apply: bool, download, idle, log) -> UpdateReport:
    release = official_zip_release(metadata, "March7thAssistant", M7A_REPO, name=M7A_ZIP)
    if not root or not (root / _EXE).is_file():
        raise ValueError("找不到三月七安装目录")
    root = root.resolve()
    current = _version(root / _MARKER)
    candidate = tuple(map(int, release.tag[1:].split(".")))
    available = candidate > current
    if not apply or not available:
        return UpdateReport(".".join(map(str, current)), release.tag, available, False)

    def verify(marker):
        if _version(marker) != candidate:
            raise ValueError(f"三月七版本与发布标签 {release.tag} 不符")

    _check_idle(root, idle)
    with TemporaryDirectory(prefix=".m7a-", dir=root.parent) as work:
        stage = prepare_zip_release(release, Path(work), download, verify, log,
                                    project="March7thAssistant", required=_MARKER, entrypoint=_EXE)
        _check_idle(root, idle)
        if _version(root / _MARKER) != current:
            raise ValueError("下载期间三月七版本发生变化，请重新检查")
        _install(root, stage, verify)
    return UpdateReport(release.tag, release.tag, False, True)
