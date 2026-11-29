import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, call, patch

from core.automas_backend import _ApiUnavailable
from core.maintenance_mas import UpdateReport, hsr_update, mfw_update, source_status, sync_source


SCRIPT = "11111111-1111-4111-8111-111111111111"
PORT = 36163
MFW_UPDATE = "/api/scripts/maafw/update"
MFW_JOB = f"{MFW_UPDATE}/job"
EMBEDDED = "/api/scripts/maafw/embedded"


def _reply(data):
    return {"code": 200, "status": "success", "data": data}


def _mfw_data(**changes):
    return {
        "checked": True,
        "updated": False,
        "updateAvailable": True,
        "installable": True,
        "currentVersion": "v1",
        "latestVersion": "v2",
        **changes,
    }


class MaintenanceMasTests(unittest.TestCase):
    @patch("core.maintenance_mas._request")
    def test_mfw_check_distinguishes_available_blocked_and_unchecked(self, request):
        request.side_effect = [
            _reply(_mfw_data()),
            _reply(_mfw_data(installable=False, cdkStatus="expired")),
            _reply(_mfw_data(checked=False, updateAvailable=False, latestVersion=None,
                             skippedReason="未找到可用发布包")),
            {"code": 400, "status": "error", "message": "已开启「跟随来源目录」，不做项目更新"},
        ]
        logger = Mock()
        self.assertEqual(mfw_update(PORT, SCRIPT, False, logger), UpdateReport("v1", "v2", True, False))
        self.assertEqual(mfw_update(PORT, SCRIPT, False, logger).reason, "Mirror 酱 CDK 已过期")
        self.assertIn("未找到可用发布包", mfw_update(PORT, SCRIPT, False, logger).reason)
        self.assertIn("跟随来源目录", mfw_update(PORT, SCRIPT, False, logger).reason)
        self.assertEqual([item.args for item in request.call_args_list], [
            (PORT, MFW_UPDATE, {"scriptId": SCRIPT, "action": "check"}),
        ] * 4)
        self.assertGreater(request.call_args.kwargs["timeout"], 5)
        logger.assert_not_called()

    @patch("core.maintenance_mas._request")
    def test_mfw_rejects_malformed_body_and_propagates_busy(self, request):
        request.side_effect = [
            _reply(_mfw_data(checked="true")),
            _reply({"state": "idle"}),
            {"code": 409, "status": "error", "message": "该项目正在更新，请稍后重试"},
        ]
        with self.assertRaisesRegex(ValueError, "无法识别"):
            mfw_update(PORT, SCRIPT, False, Mock())
        with self.assertRaisesRegex(ValueError, "该项目正在更新"):
            mfw_update(PORT, SCRIPT, True, Mock())

    @patch("core.maintenance_mas._POLL_INTERVAL", 0.01)
    @patch("core.maintenance_mas._request")
    def test_mfw_apply_uses_one_install_request_and_never_relays_raw_progress(self, request):
        ready = Event()
        polled = False

        def request_mas(_port, path, payload, **options):
            nonlocal polled
            if path == MFW_UPDATE:
                self.assertEqual(payload, {"scriptId": SCRIPT, "action": "apply"})
                self.assertGreater(options["timeout"], 60)
                self.assertTrue(ready.wait(2))
                return _reply(_mfw_data(updated=True))
            self.assertEqual((path, payload), (MFW_JOB, {"scriptId": SCRIPT, "wait": False}))
            if not polled:
                polled = True
                return _reply({"state": "idle"})
            return _reply({"state": "running", "jobId": "live", "events": [
                {"stage": "downloading", "percent": 49.2, "message": "password=do-not-print"},
                {"stage": "log", "log": "Bearer do-not-print"},
            ]})

        request.side_effect = request_mas
        messages = []

        def log(message):
            messages.append(message)
            ready.set()

        self.assertEqual(mfw_update(PORT, SCRIPT, True, log), UpdateReport("v1", "v2", True, True))
        self.assertEqual(messages, ["AUTO-MAS 下载更新包 49%"])
        self.assertEqual(sum(args.args[1] == MFW_UPDATE for args in request.call_args_list), 1)

    @patch("core.maintenance_mas._request")
    def test_apply_recovers_finished_new_job_after_a_connection_failure(self, request):
        request.side_effect = [
            _reply({"state": "finished", "jobId": "old"}),
            _ApiUnavailable("连接中断"),
            _reply({"state": "finished", "jobId": "new", "result": {
                "code": 200, "message": "已更新", "data": _mfw_data(updated=True),
            }}),
        ]
        self.assertTrue(mfw_update(PORT, SCRIPT, True, Mock()).updated)
        self.assertEqual([item.args[1] for item in request.call_args_list], [MFW_JOB, MFW_UPDATE, MFW_JOB])

    @patch("core.maintenance_mas._request")
    def test_apply_does_not_treat_old_status_as_success_or_resubmit(self, request):
        old = _reply({"state": "finished", "jobId": "old", "result": {
            "code": 200, "data": _mfw_data(updated=True),
        }})
        request.side_effect = [old, _ApiUnavailable("连接中断"), old]
        with self.assertRaisesRegex(_ApiUnavailable, "无法确认"):
            mfw_update(PORT, SCRIPT, True, Mock())
        self.assertEqual([item.args[1] for item in request.call_args_list], [MFW_JOB, MFW_UPDATE, MFW_JOB])

    @patch("core.maintenance_mas._request")
    def test_hsr_uses_its_engine_and_reply_schema(self, request):
        data = {"checked": True, "updated": False, "update_available": True, "installable": False,
                "current_version": "1", "latest_version": "2",
                "message": "CDK=secret blocked https://alice:secret@example.test/?key=secret"}
        request.side_effect = [_reply(data), _reply({**data, "updated": True, "installable": True})]
        logger = Mock()
        blocked = hsr_update(PORT, SCRIPT, "SRA", False, logger)
        self.assertTrue(blocked.available)
        self.assertIn("blocked", blocked.reason)
        self.assertNotIn("secret", blocked.reason)
        self.assertEqual(hsr_update(PORT, SCRIPT, "M7A", True, logger), UpdateReport("1", "2", True, True))
        self.assertEqual([item.args for item in request.call_args_list], [
            (PORT, "/api/scripts/hsr/update", {"scriptId": SCRIPT, "engine": "SRA", "action": "check"}),
            (PORT, "/api/scripts/hsr/update", {"scriptId": SCRIPT, "engine": "M7A", "action": "apply"}),
        ])
        with self.assertRaisesRegex(ValueError, "M7A 或 SRA"):
            hsr_update(PORT, SCRIPT, "unknown", False, logger)
        logger.assert_called_once_with("AUTO-MAS 正在更新 M7A")

    @patch("core.maintenance_mas._request")
    def test_sync_preserves_saved_source_unless_a_new_path_was_explicit(self, request):
        data = {"copyPath": "copy", "copyHealthy": True, "sourcePath": "source", "sourceExists": True}
        request.return_value = _reply(data)
        replacement = Path("other/source")
        self.assertEqual(source_status(PORT, SCRIPT), data)
        sync_source(PORT, SCRIPT)
        sync_source(PORT, SCRIPT, replacement)
        self.assertEqual([item.args for item in request.call_args_list], [
            (PORT, f"{EMBEDDED}/status", {"scriptId": SCRIPT}),
            (PORT, f"{EMBEDDED}/sync", {"scriptId": SCRIPT}),
            (PORT, f"{EMBEDDED}/reimport", {"scriptId": SCRIPT, "sourcePath": str(replacement)}),
        ])
        self.assertEqual(request.call_args_list[0], call(PORT, f"{EMBEDDED}/status", {"scriptId": SCRIPT}))
        self.assertGreater(request.call_args.kwargs["timeout"], 5)


if __name__ == "__main__":
    unittest.main()
