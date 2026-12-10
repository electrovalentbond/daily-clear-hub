from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from core import maintenance_network as network


class UpdateNetworkTest(TestCase):
    def reply(self, code, status, *, headers=b"", body=b"", stderr=b""):
        def run(command, **_kwargs):
            Path(command[command.index("--dump-header") + 1]).write_bytes(headers)
            Path(command[command.index("--output") + 1]).write_bytes(body)
            return CompletedProcess(command, code, status, stderr)
        return patch.object(network.subprocess, "run", side_effect=run)

    def test_reports_final_http_rate_limit_without_signed_urls_or_raw_headers(self):
        url = "https://alice:password@api.github.com/repos/example/game/releases/latest?sig=secret"
        headers = (b"HTTP/1.1 200 Connection established\r\nProxy-Authorization: proxy-secret\r\n\r\n"
                   b"HTTP/2 302\r\nLocation: https://example.com/signed?secret\r\nX-RateLimit-Remaining: 9\r\n\r\n"
                   b"HTTP/2 403\r\nX-RateLimit-Remaining: 0\r\nX-RateLimit-Reset: 1765434000\r\n"
                   b"X-GitHub-Request-Id: E1A2:A000:BBBB\r\n\r\n")
        with self.reply(22, b"403 200", headers=headers, stderr=b"proxy-user:proxy-password"), self.assertRaises(network.UpdateHttpError) as error:
            network.curl(url, {})
        exc = error.exception
        self.assertTrue(exc.rate_limited)
        message = str(exc)
        for expected in ("curl 22", "HTTP 403", "api.github.com/repos/example/game/releases/latest",
                         "x-ratelimit-remaining=0", "x-ratelimit-reset=1765434000", "E1A2:A000:BBBB"):
            self.assertIn(expected, message)
        for secret in ("alice", "password", "sig=", "secret", "Location", "x-ratelimit-remaining=9"):
            self.assertNotIn(secret, message)

    def test_http_errors_never_return_a_body_even_if_curl_exits_successfully(self):
        for code, response, reason in [(0, b"407 000", "代理需要认证"), (56, b"000 407", "代理 CONNECT 407"),
                                       (22, b"404 200", "HTTP 404"), (22, b"429 200", "HTTP 429")]:
            with self.subTest(response=response), self.reply(code, response, body=b"not a release"):
                with self.assertRaisesRegex(network.UpdateHttpError, reason):
                    network.curl("https://api.github.com/repos/example/game/releases/latest", {})

    def test_keeps_old_download_on_failure_and_publishes_only_complete_download(self):
        with TemporaryDirectory() as temporary:
            file = Path(temporary) / "setup.exe"
            file.write_bytes(b"previous verified package")
            with self.reply(22, b"403 000", body=b"blocked"), self.assertRaises(network.UpdateHttpError):
                network.curl("https://github.com/example/game/releases/download/v1/setup.exe", {}, destination=file)
            self.assertEqual(file.read_bytes(), b"previous verified package")
            with self.reply(0, b"200 000", body=b"new package"):
                network.curl("https://github.com/example/game/releases/download/v1/setup.exe", {}, destination=file)
            self.assertEqual(file.read_bytes(), b"new package")

    def test_returns_headers_for_head_and_body_for_get(self):
        headers = b"HTTP/2 200\r\nContent-Length: 8\r\n\r\n"
        with self.reply(0, b"200 000", headers=headers, body=b"\x00\xaa") as run:
            self.assertEqual(network.curl("https://github.com/asset", {}, head=True), headers)
            self.assertIn("--head", run.call_args.args[0])
            self.assertEqual(network.curl("https://github.com/asset", {}), b"\x00\xaa")
