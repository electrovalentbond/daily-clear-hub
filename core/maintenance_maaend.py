"""Check the MaaEnd project identity before AUTO-MAS reimports its release."""

import json
from pathlib import Path, PurePosixPath

from core.maintenance_mfw_archive import OfficialRelease, official_zip_release, prepare_zip_release


REPOSITORY = "MaaEnd/MaaEnd"


def is_stock_project(project: object) -> bool:
    return isinstance(project, dict) and (
        project.get("name"), str(project.get("github") or "").rstrip("/").casefold(),
    ) == ("MaaEnd", f"https://github.com/{REPOSITORY.casefold()}")


def official_release(metadata: dict) -> OfficialRelease:
    return official_zip_release(metadata, "MaaEnd", REPOSITORY)


def prepare_release(release: OfficialRelease, tools_root: Path, download, log) -> Path:
    def verify(interface: Path) -> None:
        try:
            project = json.loads(interface.read_text(encoding="utf-8-sig"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"MaaEnd {release.tag} 发布包的 interface.json 无法解析") from exc
        if not is_stock_project(project):
            raise ValueError(f"MaaEnd {release.tag} 发布包中的项目标识有误")
        version = str(project.get("version") or "").strip()
        if version.removeprefix("v") != release.tag.removeprefix("v"):
            raise ValueError(f"MaaEnd {release.tag} 发布包中声明的版本为 {version or '未知'}")

    return prepare_zip_release(
        release, tools_root, download, verify, log, project="MaaEnd", required=PurePosixPath("interface.json"),
    )
