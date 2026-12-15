"""Exercise the pilot reader without a live diary, environment key or file."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, call, patch

from research.measurement_pilot import VERSION
from scripts import review_pilot as review

SECRET = "synthetic-key-for-testing-only-" + "z" * 12
ID = "aaaaaaaa-0000-0000-0000-bbbbbbbbbbbb"
CURRENT = {"id": ID, "status": "finished"}
EXPORT = {
    **VERSION,
    "status": "finished",
    "elapsed_days": 14,
    "schedule_deviations": 0,
    "rows": [
        {
            "day": 1,
            "window": 1,
            "status": "completed",
            "delivered": False,
            "timely": True,
            "time_to_start_seconds": 60,
            "delivery_to_start_seconds": None,
            "completion_seconds": 11,
            "ratings": {"pleasantness": 1, "activation": 2, "energy": 3, "stress": 4},
        }
    ],
}


def response(value, status=200):
    return Mock(status=status, read=Mock(return_value=json.dumps(value).encode()))


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(review.os, "environ", {"OWNER_API_KEY": SECRET}))
        self.file = self.enterContext(patch.object(Path, "read_text", return_value=""))
        self.http = self.enterContext(patch.object(review, "HTTPConnection"))
        self.api = self.http.return_value
        self.api.getresponse.side_effect = [response(CURRENT), response(EXPORT)]

    def invoke(self, argv=(), expected=0):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            self.assertEqual(review.main(list(argv)), expected)
        text = out.getvalue() + err.getvalue()
        for private in (SECRET, ID, '"rows"', "Traceback"):
            self.assertNotIn(private, text)
        self.assertFalse(out.getvalue() if expected else err.getvalue())
        return text

    def test_local_read_only_summary(self):
        text = self.invoke()
        for fragment in ("14 of 14", "Window 1", "Week 2", "11.0", "Spearman", "coverage"):
            self.assertIn(fragment, text)
        auth = {"Authorization": "Bearer " + SECRET}
        self.file.assert_not_called()
        self.assertEqual(self.http.call_args_list, [call("127.0.0.1", 8000, timeout=10)] * 2)
        self.assertEqual(
            self.api.request.call_args_list,
            [
                call("GET", "/diary/pilot/current", headers=auth),
                call("GET", f"/diary/pilot/{ID}/export", headers=auth),
            ],
        )
        self.assertEqual(self.api.close.call_count, 2)

    def test_private_file_and_json(self):
        review.os.environ.clear()
        self.file.return_value = f'# synthetic\nexport OWNER_API_KEY = "{SECRET}" # test\n'
        summary = json.loads(self.invoke(["--json"]))
        self.assertEqual(summary["overall"]["completed"], 1)
        self.assertTrue(summary["human_review_required"])
        self.assertTrue(summary["private_review_only"])

    def test_never_reads_export_before_opt_in_or_after_withdrawal(self):
        for current, expected in [(None, "not_started"), ({"status": "stopped"}, "stopped")]:
            self.api.getresponse.side_effect = [response(current)]
            self.assertEqual(json.loads(self.invoke(["--json"])), {"status": expected})

    def test_no_requests_for_missing_invalid_or_command_line_keys(self):
        self.invoke(["--key", SECRET], expected=2)
        review.os.environ.clear()
        self.invoke(expected=1)
        review.os.environ["OWNER_API_KEY"] = SECRET + "\n"
        self.invoke(expected=1)
        self.http.assert_not_called()

    def test_refuses_redirects_and_hides_private_errors_and_malformed_payloads(self):
        for replies in [
            [response(SECRET, 302)],
            [response(SECRET, 401)],
            [response({"status": "active", "id": "//another-host/" + SECRET})],
            [response(CURRENT), response(EXPORT | {"private_note": SECRET})],
            [OSError(SECRET)],
        ]:
            self.api.getresponse.side_effect = replies
            self.invoke(expected=1)


if __name__ == "__main__":
    unittest.main()
