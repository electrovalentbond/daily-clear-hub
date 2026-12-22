import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from core import maintenance
from core.maintenance_m7a import M7A_REPO, M7A_ZIP, _install, maintain_m7a
from core.maintenance_mas import UpdateReport


class M7AUpdateTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(maintenance, "_check_health"))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "assistant"
        self.marker = self.root / "assets/config/version.txt"
        self.marker.parent.mkdir(parents=True)
        self.marker.write_text("v2026.11.22")
        self.exe = self.root / "March7th Assistant.exe"
        self.exe.write_bytes(b"old")
        self.config = self.root / "config.yaml"
        self.config.write_bytes(b"local")
        package = self.root.parent / M7A_ZIP
        with ZipFile(package, "w") as archive:
            archive.writestr("full/March7th Assistant.exe", b"new")
            archive.writestr("full/assets/config/version.txt", "v2026.12.20")
            archive.writestr("full/config.yaml", b"default")
        self.data = package.read_bytes()
        self.release = {"tag_name": "v2026.12.20", "assets": [{
            "name": M7A_ZIP, "digest": "sha256:" + hashlib.sha256(self.data).hexdigest(),
            "size": len(self.data),
            "browser_download_url": f"https://github.com/{M7A_REPO}/releases/download/v2026.12.20/{M7A_ZIP}",
        }]}

    def test_rate_limited_apply_uses_verified_public_zip_in_existing_profile(self):
        profile = {"Info": {"M7APath": str(self.root)}, "Update": {"M7ASource": "GitHub", "Channel": "stable"}}
        config = {"selected": ["starrail:hsr:M7A"]}
        with (
            patch.object(maintenance, "read_profiles", return_value=[("HSRConfig", "hsr", profile)]),
            patch.object(maintenance, "default_proxy", return_value=""),
            patch.object(maintenance, "hsr_update", return_value=UpdateReport(
                "", "", False, False, "Client error '403 rate limit exceeded' for url '[地址已隐藏]'")),
            patch.object(maintenance, "public_latest_release", return_value=self.release),
            patch.object(maintenance, "curl", side_effect=lambda url, env, destination: destination.write_bytes(self.data)),
            patch.object(maintenance, "ensure_profiles_idle") as idle,
            patch("core.maintenance_m7a.subprocess.run", return_value=Mock(stdout=b"")),
        ):
            self.assertTrue(maintenance.operate("apply", 36163, self.root, self.root, config, Mock()))
        self.assertEqual(idle.call_count, 2)
        self.assertEqual(self.exe.read_bytes(), b"new")
        self.assertEqual(self.marker.read_text(), "v2026.12.20")
        self.assertEqual(self.config.read_bytes(), b"local")

    def test_no_fallback_for_beta_mirror_or_sra(self):
        for engine, settings in [("M7A", {"Channel": "beta"}), ("M7A", {"M7ASource": "MirrorChyan"}), ("SRA", {})]:
            profile = {"Info": {engine + "Path": str(self.root)}, "Update": settings}
            report = UpdateReport("", "", False, False, "403 rate limit exceeded")
            with (
                patch.object(maintenance, "read_profiles", return_value=[("HSRConfig", "hsr", profile)]),
                patch.object(maintenance, "hsr_update", return_value=report),
            ):
                target, = maintenance.discover(36163, self.root)
                self.assertEqual(maintenance.native_update("apply", 36163, target, Mock()), (report, ""))

    def test_check_and_current_install_do_not_download(self):
        download = Mock()
        self.assertTrue(maintain_m7a(self.root, self.release, False, download, Mock(), Mock()).available)
        self.marker.write_text("v2026.12.20")
        self.assertFalse(maintain_m7a(self.root, self.release, True, download, Mock(), Mock()).available)
        download.assert_not_called()

    def test_rollback_restores_files_on_failed_verification(self):
        stage = self.root.parent / "stage"
        (stage / "assets/config").mkdir(parents=True)
        (stage / "assets/config/version.txt").write_text("v2026.12.20")
        (stage / self.exe.name).write_bytes(b"new")
        (stage / "extra").touch()
        with self.assertRaises(ValueError):
            _install(self.root, stage, Mock(side_effect=ValueError))
        self.assertFalse((self.root / "extra").exists())
        self.assertEqual(self.exe.read_bytes(), b"old")
        self.assertEqual(self.marker.read_text(), "v2026.11.22")
