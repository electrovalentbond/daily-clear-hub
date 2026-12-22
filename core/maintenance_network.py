"""Download update metadata and assets with shareable HTTP diagnostics."""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit


_METADATA_LIMIT = 4 * 1024 * 1024
_CURL = "curl.exe"


def _final_headers(raw: bytes) -> dict[str, str]:
    for block in reversed(re.split(rb"\r?\n\r?\n", raw)):
        lines = block.splitlines()
        if lines and lines[0].startswith(b"HTTP/"):
            headers = {}
            for line in lines[1:]:
                key, separator, value = line.partition(b":")
                if separator:
                    name = key.decode("ascii", errors="ignore").lower()
                    headers[name] = value.strip().decode("ascii", errors="ignore")
            return headers
    return {}


class UpdateHttpError(ValueError):
    def __init__(self, url: str, code: int, status: int, connect: int, headers: dict[str, str]):
        self.status = status
        self.connect = connect
        parsed = urlsplit(url)
        self.rate_limited = parsed.hostname == "api.github.com" and (
            status == 429 or (status == 403 and (
                headers.get("x-ratelimit-remaining") == "0" or "retry-after" in headers
            ))
        )
        # Only the requested host/path and selected response fields are logged.
        # stderr and effective redirect URLs may expose proxy secrets or signed URLs.
        details = [f"curl {code}", f"HTTP {status}" if status else "未收到 HTTP 响应"]
        if connect >= 400:
            details.append(f"代理 CONNECT {connect}")
        if status == 407 or connect == 407:
            details.append("代理需要认证")
        if self.rate_limited:
            details.append("GitHub REST API 限流")
        for key in ("retry-after", "x-ratelimit-remaining", "x-ratelimit-reset"):
            value = headers.get(key, "")
            if re.fullmatch(r"[0-9]{1,12}", value):
                details.append(f"{key}={value}")
        if re.fullmatch(r"[A-Fa-f0-9:]{8,64}", headers.get("x-github-request-id", "")):
            details.append(f"请求 ID {headers['x-github-request-id']}")
        path = f"{parsed.hostname or '未知主机'}{parsed.path}"
        super().__init__(f"网络请求失败（{', '.join(details)}）· {path}")


def curl(url: str, env: dict, *, destination: Path | None = None, head: bool = False) -> bytes:
    with TemporaryDirectory(prefix=".dch-curl-", dir=destination.parent if destination is not None else None) as temporary:
        body = Path(temporary) / "response"
        headers = Path(temporary) / "headers"
        arguments = [
            _CURL, "--fail", "--silent", "--show-error", "--location",
            "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "12",
            "--dump-header", str(headers), "--output", str(body),
            "--write-out", "%{http_code} %{http_connect}",
        ]
        # Let GitHub API limit responses reach the caller without immediate retries.
        if urlsplit(url).hostname == "api.github.com":
            arguments += ["--header", "Accept: application/vnd.github+json"]
        else:
            arguments += ["--retry", "2"]
        if destination is None:
            arguments += ["--max-time", "30", "--retry-max-time", "60"]
            if head:
                arguments += ["--head"]
            else:
                arguments += ["--max-filesize", str(_METADATA_LIMIT)]
        else:
            arguments += ["--max-time", "1800"]
        deadline = time.monotonic() + (2000 if destination is not None else 95)
        for attempt in range(3):
            try:
                reply = subprocess.run([*arguments, url], env=env, stdin=subprocess.DEVNULL, capture_output=True,
                                       timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired as exc:
                raise UpdateHttpError(url, 28, 0, 0, {}) from exc
            # curl --retry can miss partial transfers and receive errors after HTTP 200.
            if destination is None or reply.returncode not in (18, 56) or attempt == 2:
                break
            body.unlink(missing_ok=True)
            headers.unlink(missing_ok=True)
            time.sleep(2 ** attempt)
        response = re.fullmatch(rb"([0-9]{3}) ([0-9]{3})", reply.stdout.strip())
        status, connect = map(int, response.groups()) if response is not None else (0, 0)
        raw_headers = headers.read_bytes() if headers.exists() else b""
        if reply.returncode or not 200 <= status < 300:
            raise UpdateHttpError(url, reply.returncode, status, connect, _final_headers(raw_headers))
        if head:
            return raw_headers
        if destination is not None:
            body.replace(destination)
            return b""
        if body.stat().st_size > _METADATA_LIMIT:
            raise ValueError(f"更新元数据超过 {_METADATA_LIMIT} 字节 · {urlsplit(url).hostname}{urlsplit(url).path}")
        return body.read_bytes()
