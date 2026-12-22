"""Verify and stage official Windows release archives for AUTO-MAS."""

from __future__ import annotations

import ntpath
import re
import stat
from contextlib import ExitStack
from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path, PurePosixPath, PureWindowsPath
from shutil import copyfileobj, rmtree
from tempfile import TemporaryDirectory, mkdtemp
from zipfile import BadZipFile, ZipFile


@dataclass(frozen=True)
class OfficialRelease:
    tag: str
    url: str
    name: str
    digest: str
    size: int


def official_zip_release(metadata: dict, project: str, repository: str, *, name: str = "") -> OfficialRelease:
    if not isinstance(metadata, dict):
        raise ValueError(f"{project} GitHub 发布信息格式无效")
    tag = metadata.get("tag_name")
    if (not isinstance(tag, str) or not re.fullmatch(r"v\d+\.\d+\.\d+", tag)
            or metadata.get("draft") or metadata.get("prerelease")):
        raise ValueError(f"{project} GitHub 发布信息未提供可识别的正式版标签")
    name = name or f"{project}-win-x86_64-{tag}.zip"
    url = f"https://github.com/{repository}/releases/download/{tag}/{name}"
    assets = metadata.get("assets")
    if not isinstance(assets, list):
        raise ValueError(f"{project} {tag} 的官方发布包列表格式无效")
    expected = [item for item in assets if isinstance(item, dict) and item.get("name") == name]
    if len(expected) != 1:
        raise ValueError(f"{project} {tag} 未找到唯一的 Windows x64 正式版压缩包 {name}")
    asset = expected[0]
    digest, size = asset.get("digest"), asset.get("size")
    if asset.get("browser_download_url") != url:
        raise ValueError(f"{project} {tag} 的 Windows x64 下载地址与官方发布路径不符")
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
        raise ValueError(f"{project} {tag} 的 Windows x64 压缩包缺少 SHA-256 校验值")
    if type(size) is not int or size <= 0:
        raise ValueError(f"{project} {tag} 的 Windows x64 压缩包没有有效大小")
    return OfficialRelease(tag, url, name, digest[7:].lower(), size)


def _invalid_windows_part(part: str) -> bool:
    if part in {"", ".", ".."} or part.endswith((".", " ")) or re.search(r'[\\:*?"<>|\x00-\x1f]', part):
        return True
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(part)
    return PureWindowsPath(part).is_reserved()


def _inspect_archive(archive: ZipFile, label: str, required: PurePosixPath, entrypoint: str = "interface.json"):
    entries = {}
    positions = {}
    for info in archive.infolist():
        name = info.orig_filename
        parts = name.removesuffix("/").split("/")
        if any(_invalid_windows_part(part) for part in parts):
            raise ValueError(f"{label} 压缩包含无效路径 {name!r}")
        kind = stat.S_IFMT(info.external_attr >> 16)
        if kind not in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG):
            raise ValueError(f"{label} 压缩包不支持链接或特殊文件 {name!r}")
        path = PurePosixPath(*parts)
        if path in entries:
            raise ValueError(f"{label} 压缩包含重复路径 {name!r}")
        entries[path] = info
        for position in (path, *path.parents):
            key = position.as_posix().casefold()
            if positions.setdefault(key, position) != position:
                raise ValueError(f"{label} 压缩包含 Windows 大小写冲突 {name!r}")

    for path in entries:
        if any(parent in entries and not entries[parent].is_dir() for parent in path.parents):
            raise ValueError(f"{label} 压缩包同时用 {path.as_posix()!r} 的父路径作为文件和目录")

    roots = [path.parent for path, info in entries.items() if (path.name == entrypoint
             and not info.is_dir() and path.parent / required in entries and not entries[path.parent / required].is_dir())]
    if len(roots) != 1:
        files = entrypoint if required.as_posix() == entrypoint else f"{entrypoint} 与 {required}"
        raise ValueError(f"{label} 压缩包中未找到唯一含 {files} 的项目")
    root = roots[0]
    return root, entries[root / required], entries


def prepare_zip_release(
    release: OfficialRelease, tools_root: Path, download, verify, log, *, project: str, required: PurePosixPath,
    entrypoint: str = "interface.json",
) -> Path:
    """Publish a durable source directory after checking the required archive entry."""
    label = f"{project} {release.tag}"
    tools_root.mkdir(parents=True, exist_ok=True)
    with ExitStack() as rollback, TemporaryDirectory(
        prefix=f".{project.lower().replace('_', '-')}-", dir=tools_root
    ) as temporary:
        staging = Path(temporary)
        package = staging / release.name
        log(f"{label} · 下载官方 Windows x64 发布包 {release.name}")
        download(release.url, package)
        size = package.stat().st_size
        if size != release.size:
            raise ValueError(f"{label} 压缩包大小不符（预期 {release.size}，实际 {size} 字节）")
        with package.open("rb") as stream:
            actual = file_digest(stream, "sha256").hexdigest()
        if actual != release.digest:
            raise ValueError(f"{label} 压缩包 SHA-256 不符（预期 {release.digest}，实际 {actual}）")

        try:
            with ZipFile(package) as archive:
                root, entry, entries = _inspect_archive(archive, label, required, entrypoint)
                if entry.file_size > 4 * 1024 * 1024:
                    raise ValueError(f"{label} 文件 {required} 大小异常")
                incoming = staging / required.name
                incoming.write_bytes(archive.read(entry))
                verify(incoming)

                log(f"{label} · 校验通过，解压官方发布包")
                # Windows can deny renaming a populated directory while any
                # extracted file is open. Reserve a fresh path and write the
                # AUTO-MAS entry point last so partial projects stay undiscoverable.
                payload = Path(mkdtemp(prefix=f"{project}-{release.tag}-hub-", dir=tools_root))
                rollback.callback(rmtree, payload, ignore_errors=True)
                entry_path = root / entrypoint
                entries[entry_path] = entries.pop(entry_path)
                for path, info in entries.items():
                    if not path.is_relative_to(root):
                        continue
                    destination = payload.joinpath(*path.relative_to(root).parts)
                    if info.is_dir():
                        destination.mkdir(parents=True, exist_ok=True)
                    else:
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        with archive.open(info) as source, destination.open("xb") as target:
                            copyfileobj(source, target)
        except BadZipFile as exc:
            raise ValueError(f"{label} 无法读取官方压缩包（{exc}）") from exc

        destination = payload.resolve()
        rollback.pop_all()
        return destination
