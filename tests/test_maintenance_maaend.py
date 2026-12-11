import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

from core.maintenance_maaend import official_release, prepare_release


TAG = "v3.5.0"
NAME = f"MaaEnd-win-x86_64-{TAG}.zip"
GITHUB = "https://github.com/MaaEnd/MaaEnd"
URL = f"{GITHUB}/releases/download/{TAG}/{NAME}"


class MaaEndReleaseTest(unittest.TestCase):
    def setUp(self):
        self.tools = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def prepare(self, **interface):
        stream = io.BytesIO()
        with ZipFile(stream, "w") as archive:
            archive.writestr("Windows-x86_64/interface.json", json.dumps({
                "name": "MaaEnd", "github": GITHUB, "version": TAG, **interface,
            }))
            archive.writestr("Windows-x86_64/resource/game.json", "{}")
        package = stream.getvalue()
        release = official_release({"tag_name": TAG, "assets": [
            {"name": f"MaaEnd-win-aarch64-{TAG}.zip"},
            {"name": NAME, "browser_download_url": URL, "size": len(package),
             "digest": "sha256:" + hashlib.sha256(package).hexdigest()},
        ]})

        def download(url, destination):
            self.assertEqual(url, URL)
            destination.write_bytes(package)

        return prepare_release(release, self.tools, download, Mock())

    def test_extracts_verified_official_release_into_durable_source(self):
        source = self.prepare(version="3.5.0")
        self.assertTrue((source / "interface.json").is_file())
        self.assertTrue((source / "resource/game.json").is_file())
        self.assertTrue(source.name.startswith(f"MaaEnd-{TAG}-hub-"))
        self.assertEqual(list(self.tools.iterdir()), [source])

    def test_mismatched_identity_or_version_does_not_publish_source(self):
        for interface, reason in (({"name": "Other"}, "项目标识"),
                                  ({"github": "https://github.com/other/MaaEnd"}, "项目标识"),
                                  ({"version": "3.4.0"}, "声明的版本")):
            with self.subTest(interface=interface), self.assertRaisesRegex(ValueError, reason):
                self.prepare(**interface)
            self.assertEqual(list(self.tools.iterdir()), [])
