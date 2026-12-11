import unittest
from unittest.mock import Mock, call

from core.maintenance_github_release import public_latest_release, public_latest_tag


REPO = "miaojiuqing/Maa_bbb"
TAG = "v1.13.24"
NAME = f"Maa_bbb-win-x86_64-{TAG}.zip"
PREFIX = f"/{REPO}/releases"
ASSET = f"{PREFIX}/download/{TAG}/{NAME}"
DIGEST = "sha256:" + "A9" * 32


def release_page(tag=TAG, fragment=None):
    return (
        f'<meta property="og:url" content="{PREFIX}/tag/{tag}">'
        f'<include-fragment src="{fragment or f"https://github.com{PREFIX}/expanded_assets/{tag}"}"></include-fragment>'
    ).encode()


def asset_page(asset=ASSET, digest=DIGEST):
    return (
        f'<a href="{asset}">{NAME}</a>'
        f'<clipboard-copy aria-label="Copy to clipboard digest for {NAME}" value="{digest}"></clipboard-copy>'
        '<span>209 MB</span>'
    ).encode()


def latest_headers(*locations, status="200"):
    hop = "".join(f"Location: {location}\r\n" for location in locations)
    return f"HTTP/2 302\r\n{hop}\r\nHTTP/2 {status}\r\n\r\n".encode()


class GithubPublicReleaseTest(unittest.TestCase):
    def test_returns_official_latest_tag_from_headers_without_assets(self):
        head = Mock(return_value=(b"HTTP/1.1 200 Connection established\r\n\r\n"
                                  + latest_headers(f"https://github.com{PREFIX}/tag/{TAG}")))
        self.assertEqual(public_latest_tag(REPO, head), TAG)
        head.assert_called_once_with(f"https://github.com{PREFIX}/latest")

    def test_rejects_unrelated_ambiguous_or_unstable_latest_redirects(self):
        tag_url = f"https://github.com{PREFIX}/tag/{TAG}"
        for headers in (
            b"HTTP/2 200\r\n\r\n",
            latest_headers(tag_url, status="404"),
            latest_headers(tag_url.replace("github.com", "example.com")),
            latest_headers(tag_url.replace(REPO, "another/project")),
            latest_headers(f"{tag_url}-beta.1"),
            latest_headers(tag_url, tag_url),
        ):
            with self.subTest(headers=headers), self.assertRaisesRegex(ValueError, "最新发布页"):
                public_latest_tag(REPO, Mock(return_value=headers))

    def test_returns_official_digest_url_and_exact_redirected_size(self):
        fetch = Mock(side_effect=[release_page(), asset_page()])
        head = Mock(return_value=(b"HTTP/1.1 200 Connection established\r\n\r\n"
                                  b"HTTP/2 302\r\nContent-Length: 0\r\n\r\n"
                                  b"HTTP/2 200\r\ncontent-length: 218897846\r\n\r\n"))
        self.assertEqual(public_latest_release(REPO, lambda _: NAME, fetch, head), {
            "tag_name": TAG, "draft": False, "prerelease": False, "assets": [{
                "name": NAME, "browser_download_url": f"https://github.com{ASSET}",
                "digest": DIGEST.lower(), "size": 218897846,
            }],
        })
        self.assertEqual(fetch.call_args_list, [call(f"https://github.com{PREFIX}/latest"),
                                                call(f"https://github.com{PREFIX}/expanded_assets/{TAG}")])
        head.assert_called_once_with(f"https://github.com{ASSET}")

    def test_rejects_nonstable_tags_and_mismatched_official_list(self):
        for page in (release_page("v1.14.0-beta.1"), release_page(fragment="https://example.com/assets")):
            with self.subTest(page=page), self.assertRaisesRegex(ValueError, "正式版标签|官方资源列表"):
                public_latest_release(REPO, lambda _: NAME, Mock(return_value=page), Mock())

    def test_rejects_missing_duplicate_and_nonofficial_assets(self):
        for page in (asset_page(asset=f"https://example.com{ASSET}"), asset_page(digest="short"),
                     asset_page() + asset_page()):
            with self.subTest(page=page), self.assertRaisesRegex(ValueError, "官方发布文件|唯一 SHA-256"):
                head = Mock()
                public_latest_release(REPO, lambda _: NAME, Mock(side_effect=[release_page(), page]), head)
                head.assert_not_called()

    def test_rejects_unverified_exact_head_sizes(self):
        for headers in (b"HTTP/2 403\ndata: 123", b"HTTP/2 302\nContent-Length: 218897846\n\nHTTP/2 200\n",
                        b"HTTP/2 200\ncontent-length: 5\ncontent-length: 218897846\n"):
            with self.subTest(headers=headers), self.assertRaisesRegex(ValueError, "HEAD 响应|Content-Length"):
                public_latest_release(REPO, lambda _: NAME, Mock(side_effect=[release_page(), asset_page()]),
                                      Mock(return_value=headers))
