import hashlib
import io
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile, ZipInfo

from core.maabbb_elysian import ACTION
from core.maintenance_maabbb import official_release, prepare_release


TAG = "v1.13.24"
NAME = f"Maa_bbb-win-x86_64-{TAG}.zip"
URL = f"https://github.com/miaojiuqing/Maa_bbb/releases/download/{TAG}/{NAME}"


def metadata(package):
    return {
        "tag_name": TAG,
        "assets": [{"name": NAME, "browser_download_url": URL, "size": len(package),
                    "digest": "sha256:" + hashlib.sha256(package).hexdigest()}],
    }


def zip_package(*extra):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("Windows-x86_64/interface.json", '{}')
        archive.writestr(f"Windows-x86_64/{ACTION.as_posix()}", "# incoming\r\n")
        archive.writestr("Windows-x86_64/assets/data.json", '{}')
        for name, content in extra:
            archive.writestr(name, content)
    return stream.getvalue()


class MaaBbbReleaseTest(unittest.TestCase):
    def setUp(self):
        self.tools = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.log = Mock()

    def prepare(self, package, verify, *, declared=None):
        release = official_release(metadata(package if declared is None else declared))

        def download(url, destination):
            self.assertEqual(url, URL)
            destination.write_bytes(package)

        return prepare_release(release, self.tools, download, verify, self.log)

    def test_selects_verified_official_x64_stable_asset(self):
        data = metadata(b"official package")
        data["assets"].insert(0, {"name": f"Maa_bbb-win-aarch64-{TAG}.zip"})
        release = official_release(data)
        self.assertEqual((release.tag, release.name, release.url, release.size),
                         (TAG, NAME, URL, len(b"official package")))
        for fields in ({"digest": None}, {"size": True}, {"browser_download_url": "https://example.com/file.zip"}):
            with self.subTest(fields=fields):
                invalid = metadata(b"official package")
                invalid["assets"][0].update(fields)
                with self.assertRaises(ValueError):
                    official_release(invalid)
        with self.assertRaises(ValueError):
            official_release({**data, "prerelease": True})

    def test_verifies_only_action_before_extracting_and_returns_durable_root(self):
        reads = []

        def verify(incoming):
            self.assertEqual({path.name for path in incoming.parent.iterdir()}, {NAME, ACTION.name})
            reads.append(incoming.read_bytes())

        source = self.prepare(zip_package(), verify)
        self.assertEqual(reads, [b"# incoming\r\n"])
        self.assertEqual((source / ACTION).read_bytes(), b"# incoming\r\n")
        self.assertTrue((source / "interface.json").is_file())
        self.assertTrue((source / "assets/data.json").is_file())
        self.assertTrue(source.name.startswith(f"Maa_bbb-{TAG}-hub-"))
        self.assertEqual(set(self.tools.iterdir()), {source})

    def test_windows_directory_rename_denied_does_not_block_install_or_replace_previous(self):
        package = zip_package()
        previous = self.prepare(package, Mock())
        (previous / ACTION).write_bytes(b"local copy")
        with patch("os.rename", side_effect=PermissionError("[WinError 5] Access is denied")):
            current = self.prepare(package, Mock())
        self.assertNotEqual(previous, current)
        self.assertEqual((previous / ACTION).read_bytes(), b"local copy")
        self.assertEqual((current / ACTION).read_bytes(), b"# incoming\r\n")
        self.assertEqual(set(self.tools.iterdir()), {previous, current})

    def test_failed_extraction_never_exposes_interface_and_removes_only_new_project(self):
        previous = self.prepare(zip_package(), Mock())

        def fail_on_asset(source, target):
            if source.name.endswith("assets/data.json"):
                self.assertEqual(list(self.tools.glob("Maa_bbb-*/interface.json")), [previous / "interface.json"])
                raise PermissionError("locked asset")
            target.write(source.read())

        with patch("core.maintenance_mfw_archive.copyfileobj", side_effect=fail_on_asset):
            with self.assertRaisesRegex(PermissionError, "locked asset"):
                self.prepare(zip_package(), Mock())
        self.assertEqual(list(self.tools.iterdir()), [previous])

    def test_conflicts_or_failed_downloads_leave_existing_source_unchanged(self):
        existing = self.tools / "Maa_bbb-v1.13.22"
        existing.mkdir()
        (existing / "interface.json").write_bytes(b"previous")
        verify = Mock(side_effect=ValueError("conflicting patch"))
        with self.assertRaisesRegex(ValueError, "conflicting patch"):
            self.prepare(zip_package(), verify)
        verify.reset_mock()
        for content, message in ((b"bad", "大小不符"), (b"12345678", "SHA-256 不符")):
            with self.assertRaisesRegex(ValueError, message):
                self.prepare(content, verify, declared=b"official")
        verify.assert_not_called()
        self.assertEqual((existing / "interface.json").read_bytes(), b"previous")
        self.assertEqual(set(self.tools.iterdir()), {existing})

    def test_rejects_windows_archive_conflicts_before_verification(self):
        link = ZipInfo("Windows-x86_64/link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for path in ("../outside", "Windows-x86_64/assets/file:stream", "Windows-x86_64/ASSETS/more.json", link):
            with self.subTest(path=path):
                verify = Mock()
                with self.assertRaisesRegex(ValueError, "压缩包"):
                    self.prepare(zip_package((path, "unsafe")), verify)
                verify.assert_not_called()
                self.assertEqual(list(self.tools.iterdir()), [])
