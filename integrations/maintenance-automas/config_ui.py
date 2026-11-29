"""Serve the AUTO-MAS component maintenance settings on the local computer."""

import secrets
import sys
import webbrowser
from collections.abc import Callable
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import parse_qs, urlsplit


PROXY_SCHEMES = {"http", "https", "socks5", "socks5h"}
PROXY_MAX_LENGTH = 1024
FORM_MAX_LENGTH = 16384


def validate_proxy(address: str) -> str:
    message = "代理地址需包含受支持的协议、主机和有效端口，例如 http://127.0.0.1:7890。"
    if not isinstance(address, str):
        raise ValueError(message)
    address = address.strip()
    if not address:
        return ""
    if len(address) > PROXY_MAX_LENGTH or any(
        char.isspace() or ord(char) < 32 or char in "\\?#" for char in address
    ):
        raise ValueError(message)
    try:
        parsed = urlsplit(address)
        valid = (
            parsed.scheme in PROXY_SCHEMES
            and parsed.hostname
            and parsed.port is not None
            and 1 <= parsed.port <= 65535
            and parsed.path in ("", "/")
        )
    except ValueError:
        raise ValueError(message) from None
    if not valid:
        raise ValueError(message)
    return address


def _render(config: dict, targets: list[dict], token: str, notice: str) -> bytes:
    rows = []
    for target in targets:
        target_id = target["id"]
        state = ""
        if not target["selectable"]:
            state = " disabled"
        elif target_id in config["selected"]:
            state = " checked"
        rows.append(
            f'<label><input type="checkbox" name="selected" value="{escape(target_id)}"{state}> '
            f'{escape(target["label"])} <small>{escape(target["mode"])}</small></label>'
        )
    proxy_status = "已配置覆盖代理，留空保留。" if config["proxy"] else "当前使用 AUTO-MAS 或系统的代理设置。"
    confirmation = f'<p role="status">{escape(notice)}</p>' if notice else ""
    return f"""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>组件维护配置</title>
<style>
  body {{ max-width: 40rem; margin: 2rem auto; padding: 0 1rem; font: 1rem/1.5 system-ui, sans-serif; }}
  h1 {{ font-size: 1.5rem; }}
  fieldset {{ margin: 1.25rem 0; }}
  label {{ display: block; padding: .25rem 0; }}
  small {{ color: #545454; }}
  #proxy {{ width: 100%; box-sizing: border-box; padding: .35rem; }}
  button {{ padding: .375rem .875rem; }}
</style>
<main>
<h1>组件维护配置</h1>
<p>选中的项目会在 AUTO-MAS 执行「开始更新」时更新。</p>
{confirmation}
<form method="post" autocomplete="off">
<input type="hidden" name="token" value="{escape(token)}">
<fieldset><legend>项目</legend>{''.join(rows)}</fieldset>
<fieldset><legend>下载代理</legend>
<p>{proxy_status}运行更新时，覆盖地址也会保存到对应的 AUTO-MAS 原生更新设置。</p>
<label for="proxy">覆盖代理地址</label>
<input id="proxy" name="proxy" type="password" autocomplete="off" maxlength="{PROXY_MAX_LENGTH}"
 placeholder="http://127.0.0.1:7890" aria-describedby="proxy-help">
<small id="proxy-help">支持 http://、https://、socks5://、socks5h://，地址需包含端口。</small>
<label><input type="checkbox" name="clear_proxy" value="1"> 清除覆盖代理</label>
</fieldset>
<button type="submit">保存配置</button>
</form>
</main>
</html>
""".encode("utf-8")


def serve(config: dict, targets: list[dict], save: Callable[[dict], None]) -> int:
    """Block in the settings session until AUTO-MAS stops the process."""
    token = secrets.token_urlsafe(32)
    path = f"/{token}"
    selectable = [item["id"] for item in targets if item["selectable"]]
    current = {"selected": config.get("selected", []), "proxy": config.get("proxy", "")}
    lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *_args):
            # Requests contain the private URL and may contain proxy credentials.
            pass

        def _matches_session(self) -> bool:
            return self.path == path and self.headers.get_all("Host") == [address]

        def _reply(self, status: HTTPStatus, notice: str = ""):
            body = _render(current, targets, token, notice)
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self._matches_session():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            with lock:
                self._reply(HTTPStatus.OK)

        def _read_form(self) -> dict[str, list[str]]:
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
                raise ValueError
            length = int(lengths[0])
            if (
                not 0 < length <= FORM_MAX_LENGTH
                or self.headers.get("Transfer-Encoding")
                or self.headers.get_content_type() != "application/x-www-form-urlencoded"
            ):
                raise ValueError
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError
            return parse_qs(
                body.decode("ascii"), keep_blank_values=True, strict_parsing=True,
                errors="strict", max_num_fields=len(targets) + 3,
            )

        def do_POST(self):
            if not self._matches_session() or self.headers.get_all("Origin") != [origin]:
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            try:
                form = self._read_form()
            except (OSError, ValueError):
                self.send_error(HTTPStatus.BAD_REQUEST)
                return
            if form.get("token") != [token]:
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            selected = form.get("selected", [])
            proxy_values = form.get("proxy", [])
            clear_proxy = form.get("clear_proxy", [])
            if (
                form.keys() - {"token", "selected", "proxy", "clear_proxy"}
                or len(selected) != len(set(selected))
                or set(selected) - set(selectable)
                or len(proxy_values) != 1
                or clear_proxy not in ([], ["1"])
            ):
                self.send_error(HTTPStatus.BAD_REQUEST)
                return
            with lock:
                address_input = proxy_values[0].strip()
                if address_input and clear_proxy:
                    self._reply(HTTPStatus.BAD_REQUEST, "请在填写代理地址和清除覆盖代理中选择一项。")
                    return
                try:
                    proxy = validate_proxy("" if clear_proxy else address_input or current["proxy"])
                except ValueError as exc:
                    self._reply(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                updated = {"selected": [item for item in selectable if item in selected], "proxy": proxy}
                try:
                    save(updated)
                except (OSError, ValueError):
                    self._reply(HTTPStatus.INTERNAL_SERVER_ERROR, "保存失败，请检查配置目录权限后重试。")
                    return
                current.update(updated)
                self._reply(HTTPStatus.OK, "配置已保存。可以关闭此页，回到 AUTO-MAS。")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        address = f"127.0.0.1:{server.server_port}"
        origin = f"http://{address}"
        try:
            opened = webbrowser.open(f"{origin}{path}")
        except (OSError, webbrowser.Error):
            opened = False
        if not opened:
            print("无法打开组件维护配置页，请检查 Windows 默认浏览器。", file=sys.stderr, flush=True)
            return 1
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
