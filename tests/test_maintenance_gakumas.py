import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import maintenance_gakumas as comparison


class GakumasComparisonRegistrationTests(unittest.TestCase):
    uid = "a398e0d1-fd26-4e3c-805a-db33d74e4df8"

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.source = Path(root.name)
        self.name, self.label = comparison.PROJECTS[True]
        (self.source / "interface.json").write_text(json.dumps({
            "name": self.name, "version": comparison.VERSION,
        }), encoding="utf-8")

    def test_creates_an_independent_profile_with_updates_off(self):
        with (
            patch.object(comparison, "sync_source") as sync,
            patch.object(comparison, "_request", side_effect=[
                {"code": 200, "status": "success", "scriptId": self.uid},
                {"code": 200, "status": "success"},
            ]) as request,
        ):
            self.assertEqual(comparison.register_comparison(36163, self.source, True, [
                ("MaaFWConfig", "regular", {"Info": {"Name": "学偶", "Path": "/tools/MaaGakumasu-v1.6.0"}}),
            ]), self.uid)
        self.assertEqual(request.call_args_list[0].args, (36163, "/api/scripts/add", {"type": "MaaFW"}))
        data = request.call_args_list[1].args[2]
        self.assertEqual(data["scriptId"], self.uid)
        self.assertEqual(data["data"]["Game"]["LaunchMode"], "AttachOnly")
        self.assertEqual(data["data"]["Update"]["AutoUpdateMode"], "Off")
        sync.assert_called_once_with(36163, self.uid, self.source)

    def test_resyncs_the_same_source_without_resetting_user_settings(self):
        profiles = [("MaaFWConfig", self.uid, {"Info": {"Name": "我的对照", "Path": str(self.source)}})]
        with patch.object(comparison, "sync_source") as sync, patch.object(comparison, "_request") as request:
            self.assertEqual(comparison.register_comparison(36163, self.source, True, profiles), self.uid)
        request.assert_not_called()
        sync.assert_called_once_with(36163, self.uid, self.source)

    def test_refuses_a_same_named_profile_using_another_source(self):
        profiles = [("MaaFWConfig", self.uid, {"Info": {"Name": self.label, "Path": "/tools/MaaGakumasu-v1.6.0"}})]
        with patch.object(comparison, "_request") as request, self.assertRaisesRegex(ValueError, "同名托管"):
            comparison.register_comparison(36163, self.source, True, profiles)
        request.assert_not_called()
