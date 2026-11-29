from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core import maintenance_bettergi as bettergi


def pe_file(machine: int = 0x8664) -> bytes:
    return b"MZ" + bytes(58) + (64).to_bytes(4, "little") + b"PE\0\0" + machine.to_bytes(2, "little")


class BetterGiMaintenanceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name).resolve()
        self.root = self.workspace / "BetterGI 原目录"
        self.root.mkdir()
        self.executable = self.root / "BetterGI.exe"
        self.executable.write_bytes(pe_file())
        self.user_config = self.root / "User" / "config.json"
        self.user_config.parent.mkdir()
        self.user_config.write_text("{\"keep\":true}", encoding="utf-8")
        self.name = "BetterGI.Install.0.67.0.exe"
        self.url = f"https://github.com/babalae/better-genshin-impact/releases/download/0.67.0/{self.name}"
        self.release = {
            "tag_name": "0.67.0",
            "assets": [{
                "name": self.name,
                "browser_download_url": self.url,
                "size": len(pe_file()),
                "digest": f"sha256:{hashlib.sha256(pe_file()).hexdigest()}",
            }],
        }
        self.stage = self.workspace / "stage"
        self.stage.mkdir()
        self.log = Mock()

    def test_reads_product_version_without_opening_bettergi(self):
        with patch.object(bettergi, "_powershell", return_value="0.67.0+abc") as powershell:
            self.assertEqual(bettergi.read_version(self.root), "0.67.0")
        self.assertIn("VersionInfo.ProductVersion", powershell.call_args.args[0])
        self.assertEqual(powershell.call_args.kwargs["env"]["DCH_BETTERGI_EXECUTABLE"], str(self.executable))

    def test_rejects_busy_selected_root_or_unknown_installer_target(self):
        other_install = self.workspace / "Other" / "BetterGI.exe"
        for process, blocked in [
            ({"Name": "BetterGI.exe", "ExecutablePath": str(self.executable)}, True),
            ({"Name": "BetterGI.exe", "ExecutablePath": str(other_install)}, False),
            ({"Name": self.name, "ExecutablePath": str(self.stage / self.name)}, True),
            ({"Name": "BetterGI.exe", "ExecutablePath": None}, True),
        ]:
            with self.subTest(process=process):
                with patch.object(bettergi, "_powershell", return_value=json.dumps([process])):
                    if blocked:
                        with self.assertRaisesRegex(RuntimeError, "仍在运行"):
                            bettergi._assert_idle(self.root)
                    else:
                        bettergi._assert_idle(self.root)

    def test_rejects_untrusted_release_before_download(self):
        self.release["assets"][0]["browser_download_url"] = "https://example.com/BetterGI.exe"
        download = Mock()
        with self.assertRaisesRegex(ValueError, "下载地址"):
            bettergi.apply_update(self.root, self.release, download, self.log)
        download.assert_not_called()

    def test_rejects_hash_mismatch_without_running_installer(self):
        with (
            patch.object(bettergi, "_assert_idle"),
            patch.object(bettergi, "mkdtemp", return_value=str(self.stage)),
            patch.object(bettergi, "read_version", return_value="0.66.0"),
            patch.object(bettergi.subprocess, "Popen") as popen,
        ):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                bettergi.apply_update(
                    self.root, self.release, lambda _url, path: path.write_bytes(pe_file(0x014C)), self.log,
                )
        popen.assert_not_called()
        self.assertFalse(self.stage.exists())

    def test_uses_official_silent_install_arguments_and_checks_new_version(self):
        process = Mock()
        process.wait.return_value = 0
        download = Mock(side_effect=lambda _url, path: path.write_bytes(pe_file()))
        with (
            patch.object(bettergi, "_assert_idle") as idle,
            patch.object(bettergi, "mkdtemp", return_value=str(self.stage)),
            patch.object(bettergi, "read_version", side_effect=["0.66.0", "0.66.0", "0.67.0"]),
            patch.object(bettergi.subprocess, "Popen", return_value=process) as popen,
        ):
            self.assertEqual(bettergi.apply_update(self.root, self.release, download, self.log), "0.67.0")
        installer = self.stage / self.name
        self.assertEqual(idle.call_count, 3)
        download.assert_called_once_with(self.url, installer)
        popen.assert_called_once_with([str(installer), "-S", "-D", str(self.root)], cwd=self.stage)
        self.assertFalse(self.stage.exists())
        self.assertEqual(self.user_config.read_text(encoding="utf-8"), "{\"keep\":true}")

    def test_preserves_running_installer_on_timeout(self):
        process = Mock()
        process.wait.side_effect = subprocess.TimeoutExpired("BetterGI installer", 1800)
        with (
            patch.object(bettergi, "_assert_idle"),
            patch.object(bettergi, "mkdtemp", return_value=str(self.stage)),
            patch.object(bettergi, "read_version", return_value="0.66.0"),
            patch.object(bettergi.subprocess, "Popen", return_value=process),
        ):
            with self.assertRaisesRegex(RuntimeError, "超时"):
                bettergi.apply_update(self.root, self.release, lambda _url, path: path.write_bytes(pe_file()), self.log)
        process.kill.assert_not_called()
        self.assertTrue((self.stage / self.name).is_file())

    def test_does_not_downgrade_an_installed_newer_prerelease(self):
        download = Mock()
        with patch.object(bettergi, "read_version", return_value="0.68.0-alpha.1"):
            self.assertEqual(bettergi.apply_update(self.root, self.release, download, self.log), "0.68.0-alpha.1")
        download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
