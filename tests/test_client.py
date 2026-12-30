"""Runs the client against a local fake API, so no key or credits are needed."""

import contextlib
import io
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

import sosfinder
from sosfinder import cli, client as client_module

CREDITS = {"x-credits-charged": "1", "x-credits-remaining": "49"}


class FakeAPI(BaseHTTPRequestHandler):
    replies: list = []
    seen: list = []

    def _answer(self):
        length = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        self.seen.append((self.command, self.path, dict(self.headers), body))
        status, headers, payload = self.replies.pop(0)
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = _answer

    def log_message(self, *args):
        pass


class ClientTest(unittest.TestCase):
    def setUp(self):
        FakeAPI.replies, FakeAPI.seen = [], []
        self.server = HTTPServer(("127.0.0.1", 0), FakeAPI)
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.client = sosfinder.SOSfinder("test-key", base_url=self.url)
        sleep = mock.patch.object(client_module.time, "sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def reply(self, payload, status=200, headers=None):
        FakeAPI.replies.append((status, headers or {}, payload))

    def test_search_sends_key_and_reads_credits(self):
        self.reply({"success": True, "bestMatch": {"name": "ACME & CO"}}, headers=CREDITS)
        result = self.client.search("CO", "Acme & Co")
        method, path, headers, _ = FakeAPI.seen[0]
        self.assertEqual((method, path), ("GET", "/search?state=CO&business_name=Acme+%26+Co"))
        self.assertEqual({k.lower(): v for k, v in headers.items()}["x-api-key"], "test-key")
        self.assertEqual(result["bestMatch"]["name"], "ACME & CO")
        self.assertEqual((result.credits_charged, result.credits_remaining), (1, 49))

    def test_search_by_id(self):
        self.reply({"success": True})
        self.client.search("FL", "L19000123456", by="documentNumber")
        self.assertIn("by=documentNumber", FakeAPI.seen[0][1])

    def test_ucc_parameters(self):
        self.reply({"success": True, "results": []})
        self.client.search_ucc("CO", "Acme", by="securedParty", include_lapsed=True, limit=5)
        path = FakeAPI.seen[0][1]
        for part in ("by=securedParty", "include_lapsed=true", "limit=5"):
            self.assertIn(part, path)

    def test_post_bodies_leave_out_what_was_not_given(self):
        self.reply({"success": True})
        self.reply({"success": True})
        self.client.screen_sanctions("Acme", lists=("ofac", "un"), min_score=0.9)
        self.client.verify_business("Acme", "CO", people=["Jane Doe"])
        self.assertEqual(
            FakeAPI.seen[0][3], {"name": "Acme", "lists": ["ofac", "un"], "minScore": 0.9}
        )
        self.assertEqual(
            FakeAPI.seen[1][3], {"name": "Acme", "state": "CO", "people": ["Jane Doe"]}
        )

    def test_free_calls_need_no_key(self):
        self.reply({"count": 0, "states": []})
        with mock.patch.dict("os.environ", {}, clear=True):
            anonymous = sosfinder.SOSfinder(base_url=self.url)
        anonymous.ucc_states()
        self.assertNotIn("x-api-key", {k.lower() for k in FakeAPI.seen[0][2]})
        with self.assertRaises(sosfinder.AuthenticationError):
            anonymous.search("CO", "Acme")

    def test_errors_map_to_exceptions(self):
        cases = [
            (401, {"error": "Missing API key in the header"}, sosfinder.AuthenticationError),
            (402, {"error": "No credits remaining"}, sosfinder.PaymentRequiredError),
            (400, {"success": False, "error": "minScore is wrong"}, sosfinder.InvalidRequestError),
            (200, {"ErrorMessage": "Unsupported state: 'ZZ'"}, sosfinder.InvalidRequestError),
            (200, b"<html>", sosfinder.APIError),
        ]
        for status, payload, expected in cases:
            with self.subTest(status=status, payload=payload):
                self.reply(payload, status)
                with self.assertRaises(expected):
                    self.client.search("CO", "Acme")
        self.sleep.assert_not_called()

    def test_validation_error_names_the_field(self):
        detail = [{"loc": ["query", "business_name"], "msg": "Field required"}]
        self.reply({"detail": detail}, 422)
        with self.assertRaisesRegex(sosfinder.InvalidRequestError, "business_name: Field required"):
            self.client.search("CO", "")

    def test_retries_server_errors_and_rate_limits(self):
        self.reply({"error": "Rate limit exceeded"}, 402)
        self.reply({"error": "Unavailable"}, 503)
        self.reply({"success": True})
        self.assertTrue(self.client.search("CO", "Acme")["success"])
        self.assertEqual(self.sleep.call_count, 2)

    def test_gives_up_after_max_retries(self):
        for _ in range(3):
            self.reply({"error": "Rate limit exceeded"}, 402)
        with self.assertRaises(sosfinder.RateLimitError):
            self.client.search("CO", "Acme")
        self.assertEqual(len(FakeAPI.seen), 3)

    def test_timeouts_are_not_retried(self):
        with mock.patch.object(
            client_module.urllib.request, "urlopen", side_effect=TimeoutError("timed out")
        ) as urlopen:
            with self.assertRaises(sosfinder.APIError):
                self.client.verify_business("Acme", "CO")
        self.assertEqual(urlopen.call_count, 1)

    def test_repr_hides_the_key(self):
        self.assertNotIn("test-key", repr(self.client))

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        env = {"SOS_API_KEY": "test-key", "SOS_BASE_URL": self.url}
        with mock.patch.dict("os.environ", env), contextlib.redirect_stdout(
            out
        ), contextlib.redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_cli_search(self):
        best = {"name": "ACME LLC", "status": "Good Standing", "entityId": "1"}
        self.reply({"success": True, "bestMatch": best, "results": [best, {"name": "ACME TWO"}]})
        code, out, _ = self.run_cli("search", "CO", "Acme")
        self.assertEqual(code, 0)
        self.assertIn("Good Standing", out)
        self.assertIn("ACME TWO", out)

    def test_cli_says_when_a_screen_is_incomplete(self):
        self.reply({"success": True, "complete": False, "unavailableLists": ["SDN"], "results": []})
        _, out, _ = self.run_cli("screen", "Acme")
        self.assertIn("INCOMPLETE", out)
        self.assertIn("SDN", out)

    def test_cli_reports_errors(self):
        self.reply({"error": "No credits remaining"}, 402)
        code, _, err = self.run_cli("usage")
        self.assertEqual(code, 1)
        self.assertIn("No credits remaining", err)


if __name__ == "__main__":
    unittest.main()
