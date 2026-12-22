import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core import maintenance


class DesktopShortcutTests(unittest.TestCase):
    def test_nkas_uses_pre_install_receipt_after_verified_upgrade(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            adapter = root / "nikke-automas"
            adapter.mkdir()
            receipt = adapter / "local.json"
            old = root / "NKAS-v1.2.0"
            new = root / "NKAS-v1.2.1"
            receipt.write_text(json.dumps({"nkas_root": str(old)}))
            target = maintenance.Target("nikke", "n", "NKAS", "hub", "v1.2.0", adapter)

            def install(*args):
                receipt.write_text(json.dumps({"nkas_root": str(new)}))
                return {"source": str(adapter)}

            log = Mock()
            with (
                patch.object(maintenance, "ensure_profiles_idle"),
                patch.object(maintenance, "install_hub_game", side_effect=install),
                patch.object(maintenance, "update_shortcuts") as update,
            ):
                maintenance.apply_hub(root, root, 36163, [target], {}, log, ("v1.2.1", "a" * 64))
                update.assert_called_once_with(root, old, new, log)
                update.reset_mock()
                with self.assertRaises(ValueError):
                    maintenance.apply_hub(root, root, 36163, [target], {}, log, ("v1.2.2", "b" * 64))
                update.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows Shell shortcuts")
    def test_only_matching_shortcuts_change_and_keep_arguments(self):
        script = Path(__file__).resolve().parents[1] / "scripts" / "update_desktop_shortcuts.ps1"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            old, new, other = (root / name for name in ["Old", "New Version", "Old-Other"])
            for version in (old, new, other):
                version.mkdir()
                (version / "nkas.exe").touch()
            test = root / "test.ps1"
            test.write_text(r"""
$ErrorActionPreference = 'Stop'
$Shell = New-Object -ComObject WScript.Shell
foreach ($Dir in 'Old','Old-Other') {
    $Link = $Shell.CreateShortcut("$PSScriptRoot\$Dir.lnk")
    $Link.TargetPath = "$PSScriptRoot\$Dir\nkas.exe"
    $Link.WorkingDirectory = "$PSScriptRoot\$Dir"
    $Link.Arguments = '--profile test'
    $Link.IconLocation = "$PSScriptRoot\$Dir\nkas.exe,0"
    $Link.Save()
}
& $args[0] -Previous "$PSScriptRoot\Old" -Current "$PSScriptRoot\New Version" -Desktop $PSScriptRoot
$Link = $Shell.CreateShortcut("$PSScriptRoot\Old.lnk")
if ($Link.TargetPath -ne "$PSScriptRoot\New Version\nkas.exe" -or
    $Link.WorkingDirectory -ne "$PSScriptRoot\New Version" -or
    $Link.Arguments -ne '--profile test' -or
    $Link.IconLocation -ne "$PSScriptRoot\New Version\nkas.exe,0") { throw 'Incorrect shortcut' }
if ($Shell.CreateShortcut("$PSScriptRoot\Old-Other.lnk").TargetPath -ne
    "$PSScriptRoot\Old-Other\nkas.exe") { throw 'Unrelated shortcut changed' }
""")
            result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                                     "Bypass", "-File", str(test), str(script)], capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), b"UPDATED")
