"""Check the patch target in the Maa_bbb release before AUTO-MAS reimports it."""

from pathlib import Path, PurePosixPath

from core.maabbb_elysian import ACTION
from core.maintenance_mfw_archive import OfficialRelease, official_zip_release, prepare_zip_release


def official_release(metadata: dict) -> OfficialRelease:
    return official_zip_release(metadata, "Maa_bbb", "miaojiuqing/Maa_bbb")


def prepare_release(release: OfficialRelease, tools_root: Path, download, verify, log) -> Path:
    return prepare_zip_release(
        release, tools_root, download, verify, log, project="Maa_bbb", required=PurePosixPath(*ACTION.parts),
    )
