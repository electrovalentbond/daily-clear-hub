"""Read version and asset metadata published on GitHub's public release pages."""

from __future__ import annotations

import re
from collections.abc import Callable
from html.parser import HTMLParser


_GITHUB = "https://github.com"
_REPO = re.compile(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+")
_STABLE = re.compile(r"v?[0-9]+\.[0-9]+\.[0-9]+")
_ASSET = re.compile(r"[A-Za-z0-9_.+-]+")
_DIGEST = re.compile(r"sha256:[0-9a-fA-F]{64}")
_STATUS = re.compile(rb"HTTP/\S+ ([0-9]{3})(?:\s|$)")


class _Elements(HTMLParser):
    def __init__(self, html: bytes, *tags: str):
        super().__init__()
        self.values: dict[str, list[dict[str, str]]] = {tag: [] for tag in tags}
        self.feed(html.decode("utf-8"))
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.values:
            self.values[tag].append({key: value for key, value in attrs if value is not None})


def _latest_tag(html: bytes, prefix: str) -> str:
    elements = _Elements(html, "meta", "include-fragment").values
    canonical = [element.get("content", "").removeprefix(_GITHUB)
                 for element in elements["meta"] if element.get("property") == "og:url"]
    base = f"{prefix}/tag/"
    tags = [path[len(base):] for path in canonical if path.casefold().startswith(base.casefold())]
    if len(canonical) != 1 or len(tags) != 1 or not _STABLE.fullmatch(tags[0]):
        raise ValueError("GitHub 发布页未确认唯一的正式版标签")
    tag = tags[0]
    fragment = f"{prefix}/expanded_assets/{tag}".casefold()
    sources = [element.get("src", "").removeprefix(_GITHUB).casefold()
               for element in elements["include-fragment"]]
    if sources.count(fragment) != 1:
        raise ValueError(f"GitHub 发布页未确认 {tag} 的官方资源列表")
    return tag


def _asset_digest(html: bytes, path: str, name: str) -> str:
    elements = _Elements(html, "a", "clipboard-copy").values
    links = [element.get("href", "").removeprefix(_GITHUB) for element in elements["a"]]
    if links.count(path) != 1:
        raise ValueError(f"GitHub 资源列表未确认唯一的官方发布文件 {name}")
    label = f"Copy to clipboard digest for {name}"
    values = [element.get("value", "") for element in elements["clipboard-copy"]
              if element.get("aria-label") == label]
    if len(values) != 1 or not _DIGEST.fullmatch(values[0]):
        raise ValueError(f"GitHub 资源列表未提供 {name} 的唯一 SHA-256")
    return values[0].lower()


def _responses(headers: bytes) -> list[tuple[bytes, bytes]]:
    return [(status[1], block) for block in re.split(rb"\r?\n\r?\n", headers.strip())
            if (status := _STATUS.match(block))]


def _asset_size(headers: bytes, name: str) -> int:
    responses = _responses(headers)
    if not responses or responses[-1][0] != b"200":
        raise ValueError(f"GitHub 发布文件 {name} 未返回成功的 HEAD 响应")
    sizes = [value.strip() for line in responses[-1][1].splitlines()[1:]
             for key, _, value in (line.partition(b":"),) if key.lower() == b"content-length"]
    if len(sizes) != 1 or not re.fullmatch(rb"[1-9][0-9]*", sizes[0]):
        raise ValueError(f"GitHub 发布文件 {name} 未提供唯一的精确 Content-Length")
    return int(sizes[0])


def _release_prefix(repo: str) -> str:
    if not _REPO.fullmatch(repo) or any(part in {".", ".."} for part in repo.split("/")):
        raise ValueError("GitHub 仓库路径格式无效")
    return f"/{repo}/releases"


def public_latest_tag(repo: str, head: Callable[[str], bytes]) -> str:
    """Read the tag from GitHub's public latest-release redirect."""
    prefix = f"{_GITHUB}{_release_prefix(repo)}"
    responses = _responses(head(f"{prefix}/latest"))
    redirects = {b"301", b"302", b"303", b"307", b"308"}
    if len(responses) < 2 or responses[-2][0] not in redirects or responses[-1][0] != b"200":
        raise ValueError("GitHub 最新发布页未返回可核对的正式版跳转")
    locations = [value.strip() for line in responses[-2][1].splitlines()[1:]
                 for key, _, value in (line.partition(b":"),) if key.lower() == b"location"]
    location = locations[0].decode("ascii", errors="replace") if len(locations) == 1 else ""
    base = f"{prefix}/tag/"
    tag = location[len(base):]
    if not location.casefold().startswith(base.casefold()) or not _STABLE.fullmatch(tag):
        raise ValueError("GitHub 最新发布页未跳转到该仓库的唯一正式版标签")
    return tag


def public_latest_release(
    repo: str, asset_name: Callable[[str], str], fetch: Callable[[str], bytes], head: Callable[[str], bytes],
) -> dict:
    """Return the required release API fields using public GitHub pages and asset headers."""
    prefix = _release_prefix(repo)
    tag = _latest_tag(fetch(f"{_GITHUB}{prefix}/latest"), prefix)
    name = asset_name(tag)
    if not _ASSET.fullmatch(name) or name in {".", ".."}:
        raise ValueError("GitHub 发布文件名格式无效")
    path = f"{prefix}/download/{tag}/{name}"
    url = f"{_GITHUB}{path}"
    digest = _asset_digest(fetch(f"{_GITHUB}{prefix}/expanded_assets/{tag}"), path, name)
    size = _asset_size(head(url), name)
    return {"tag_name": tag, "draft": False, "prerelease": False,
            "assets": [{"name": name, "browser_download_url": url, "digest": digest, "size": size}]}
