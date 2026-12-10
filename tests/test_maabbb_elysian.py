from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from core.maabbb_elysian import ACTION, _EDITS, UnsupportedElysianSource, check_update, patch_view, pristine_source


def source_fixture() -> str:
    prompt, merchant, gates, target, fallback, frames = (old for old, _ in _EDITS)
    return (
        "class Example:\n"
        "    def navigate(self):\n"
        f"{prompt}{merchant}            pass\n{gates}{target} if r]\n"
        f"{fallback}                pass\n{frames}                pass\n"
        "    def gate_prompt(self):\n"
        "        return []\n"
    )


class ElysianUpdateCheckTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.previous = self.root / "installed" / ACTION
        self.incoming = self.root / "candidate" / ACTION
        for file in (self.previous, self.incoming):
            file.parent.mkdir(parents=True)
            file.write_text(source_fixture(), encoding="utf-8")

    def test_known_overlay_does_not_cause_a_false_conflict(self):
        original = source_fixture()
        self.previous.write_bytes(original.replace("\n", "\r\n").encode("utf-8-sig"))
        self.assertTrue(patch_view(self.root / "installed"))
        self.assertFalse(patch_view(self.root / "installed"))
        patched = self.previous.read_bytes()
        self.assertTrue(patched.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", patched)
        self.assertEqual(pristine_source(self.previous), original)
        check_update(self.previous, self.incoming)
        self.assertEqual(self.previous.read_bytes(), patched)

    def test_even_a_change_outside_the_patch_region_reports_hashes_and_diff(self):
        self.incoming.write_text(source_fixture() + "# changed by upstream\n", encoding="utf-8")
        with self.assertRaises(UnsupportedElysianSource) as caught:
            check_update(self.previous, self.incoming)
        message = str(caught.exception)
        self.assertIn(ACTION.as_posix(), message)
        self.assertEqual(message.count("SHA-256"), 2)
        self.assertIn(str(self.previous), message)
        self.assertIn(str(self.incoming), message)
        self.assertIn("@@", message)
        self.assertIn("+# changed by upstream", message)

    def test_anchor_mismatch_reports_the_exact_unmatched_anchor(self):
        self.incoming.write_text(source_fixture().replace("not visible", "not visible_gates"), encoding="utf-8")
        with self.assertRaises(UnsupportedElysianSource) as caught:
            check_update(self.previous, self.incoming)
        message = str(caught.exception)
        self.assertIn("补丁锚点检查失败", message)
        self.assertIn("匹配 0 次，应为 1 次", message)
        self.assertIn("if frames and not visible", message)
        self.assertIn("SHA-256", message)

    def test_missing_candidate_reports_the_path(self):
        self.incoming.unlink()
        with self.assertRaises(UnsupportedElysianSource) as caught:
            check_update(self.previous, self.incoming)
        self.assertIn(str(self.incoming), str(caught.exception))

    def test_partially_installed_overlay_does_not_pass_as_original(self):
        old, new = _EDITS[0]
        self.previous.write_text(source_fixture().replace(old, new), encoding="utf-8")
        with self.assertRaisesRegex(UnsupportedElysianSource, "补丁不完整"):
            check_update(self.previous, self.incoming)

    def test_review_uses_exact_pristine_hash_and_still_checks_patch_anchors(self):
        compatible = source_fixture() + "# reviewed update\n"
        incompatible = compatible.replace("not visible", "not visible_gates")
        approved = {sha256(source.encode("utf-8")).hexdigest() for source in (compatible, incompatible)}
        with patch("core.maabbb_elysian.REVIEWED_SOURCE_HASHES", approved):
            self.incoming.write_bytes(compatible.replace("\n", "\r\n").encode("utf-8-sig"))
            check_update(self.previous, self.incoming)
            self.incoming.write_text(incompatible, encoding="utf-8")
            with self.assertRaisesRegex(UnsupportedElysianSource, "锚点检查失败"):
                check_update(self.previous, self.incoming)
