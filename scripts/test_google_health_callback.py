"""Synthetic browser requests without a network, tunnel or local credentials."""

import io
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import MagicMock, Mock, mock_open, patch

from scripts import google_health_callback as callback

ORIGIN = "https://synthetic-test.ngrok.app"
PATH = "/google-health/oauth/callback"
TARGET = PATH + "?code=private%2F%2B%3D&state=synthetic+state&scope=a&scope=b"
FIELD = "GOOGLE_HEALTH_REDIRECT_URI="


class RelayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.connection = self.enterContext(patch.object(callback, "HTTPConnection"))
        self.api = self.connection.return_value
        self.response = self.api.getresponse.return_value.__enter__.return_value
        self.response.getheader.return_value = "no-store"
        self.response.read.return_value = b"<title>Watch connection</title>private"

    def request(self, target: str, method: str = "GET", extra: str = "") -> str:
        raw = f"{method} {target} HTTP/1.1\r\nHost: example.test\r\n{extra}\r\n"
        socket = Mock()
        socket.makefile.return_value = io.BytesIO(raw.encode())
        output = io.BytesIO()
        socket.sendall.side_effect = output.write
        logs = io.StringIO()
        with redirect_stderr(logs), redirect_stdout(logs):
            callback.Callback(socket, ("127.0.0.1", 12345), Mock())
        self.assertEqual(logs.getvalue(), "")
        response = output.getvalue().decode()
        self.assertNotIn("private", response)
        self.assertNotIn("synthetic", response)
        return response

    def test_only_the_literal_query_reaches_the_local_callback(self) -> None:
        self.response.status = 400
        result = self.request(TARGET, extra="Authorization: Bearer private\r\nCookie: private\r\n")
        self.connection.assert_called_once_with("127.0.0.1", 8000, timeout=10)
        self.api.request.assert_called_once_with("GET", TARGET)
        self.assertIn("400 Bad Request", result)
        self.assertIn("X-Mood-Callback: 1", result)
        self.assertIn("Cache-Control: no-store", result)
        self.assertIn("Referrer-Policy: no-referrer", result)
        self.assertIn("Content-Security-Policy: default-src 'none'", result)
        self.assertIn("No new permissions saved", result)

    def test_private_routes_alternate_spellings_methods_and_bodies_never_reach_api(self) -> None:
        for path in (
            "/diary",
            "/google-health/oauth/start",
            "/google-health/oauth/unlink",
            "https://other.test" + TARGET,
            "/" + TARGET,
            PATH + "/",
            PATH + "/../start",
            PATH + "%2F",
            PATH + "#private",
        ):
            with self.subTest(path=path):
                self.assertIn("404 Not Found", self.request(path))
        for method in ("POST", "HEAD", "OPTIONS"):
            self.assertIn("404 Not Found", self.request(TARGET, method))
        for extra in ("Content-Length: 1\r\n", "Transfer-Encoding: chunked\r\n"):
            self.assertIn("404 Not Found", self.request(TARGET, extra=extra))
        self.connection.assert_not_called()

    def test_no_redirect_upstream_content_or_error_details_escape(self) -> None:
        self.response.status = 200
        self.assertIn("Return to Watch connection in Settings", self.request(TARGET))
        self.response.read.return_value = b"private: another app"
        self.assertIn("502 Bad Gateway", self.request(TARGET))
        self.response.read.reset_mock()
        self.response.status = 307
        self.assertIn("502 Bad Gateway", self.request(TARGET))
        self.response.read.assert_not_called()
        self.api.request.side_effect = TimeoutError("private")
        self.assertIn("502 Bad Gateway", self.request(TARGET))


class TunnelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.file = self.enterContext(patch.object(callback, "ENV_FILE"))
        self.server = self.enterContext(patch.object(callback, "ThreadingHTTPServer"))
        self.launch = self.enterContext(patch.object(subprocess, "Popen"))
        self.launch.return_value.stdout = io.BytesIO()
        self.probe = self.enterContext(patch.object(callback, "callback_status", return_value=400))
        self.enterContext(patch.object(sys, "argv", ["relay", "--confirm-metadata-only"]))

    def test_requires_explicit_confirmation_before_reading_settings(self) -> None:
        with patch.object(sys, "argv", ["relay"]), redirect_stderr(io.StringIO()) as output:
            with self.assertRaises(SystemExit):
                callback.main()
        self.assertIn("Full Capture", output.getvalue())
        self.file.open.assert_not_called()
        self.launch.assert_not_called()

    def test_requires_one_exact_https_callback(self) -> None:
        for value in (
            "",
            "http://example.ngrok.app" + PATH,
            "https://example.ngrok.app.other.test" + PATH,
            "https://example.ngrok-free.dev.other.test" + PATH,
            "https://example.ngrok-free.app@other.test" + PATH,
            "https://name.example.ngrok-free.dev" + PATH,
            "https://-example.ngrok-free.app" + PATH,
            "https://example.ngrok-free.dev:443" + PATH,
            "http://example.ngrok-free.app" + PATH,
            "https://example.ngrok-free.dev" + PATH + "/",
            "https://example.ngrok-free.app" + PATH + "#fragment",
            ORIGIN + ":8443" + PATH,
            ORIGIN + PATH + "?private",
            ORIGIN + PATH + "\n" + FIELD + ORIGIN + PATH,
        ):
            self.file.open = mock_open(read_data=FIELD + value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                callback.main()
        self.launch.assert_not_called()

    def test_free_domains_pin_the_exact_registered_origin(self) -> None:
        for suffix in ("ngrok-free.dev", "ngrok-free.app"):
            origin = f"https://assigned-test.{suffix}"
            self.file.open = mock_open(read_data=f'{FIELD}"{origin}{PATH}"\n')
            self.launch.side_effect = KeyboardInterrupt
            with self.subTest(suffix=suffix), self.assertRaises(KeyboardInterrupt):
                callback.main()
            command = self.launch.call_args.args[0]
            self.assertIn(f"--url={origin}", command)
            self.assertIn("--inspect=false", command)
            self.assertIn("--log=false", command)

    def test_disabled_or_unrecognized_server_prevents_tunnel_startup(self) -> None:
        self.file.open = mock_open(read_data=FIELD + ORIGIN + PATH)
        for status in (200, 409, 502):
            self.probe.return_value = status
            with self.assertRaisesRegex(RuntimeError, "--check-google-health"):
                callback.main()
            self.probe.assert_called_with(PATH)
        self.launch.assert_not_called()

    def test_exit_only_reports_the_public_error_code_and_a_fixed_hint(self) -> None:
        self.file.open = mock_open(read_data=FIELD + ORIGIN + PATH)
        tunnel = self.launch.return_value
        tunnel.poll.return_value = 1
        for code, hint in (
            ("ERR_NGROK_121", "Update ngrok"),
            ("ERR_NGROK_108", "session limit"),
            ("ERR_NGROK_334", "already online"),
            ("ERR_NGROK_107", "authtoken"),
            ("ERR_NGROK_320", "different account"),
            ("ERR_NGROK_313", "assigned dev domain"),
            ("ERR_NGROK_314", "assigned dev domain"),
            ("ERR_NGROK_99999", "errors/reference"),
        ):
            with self.subTest(code=code):
                data = f"ERROR: private {ORIGIN}{TARGET}\nERROR: {code}\nprivate other details"
                tunnel.stdout = io.BytesIO(data.encode())
                output = io.StringIO()
                with (
                    redirect_stdout(output),
                    redirect_stderr(output),
                    self.assertRaises(RuntimeError) as failure,
                ):
                    callback.main()
                self.assertIn(code, str(failure.exception))
                self.assertIn(hint, str(failure.exception))
                for private in ("private", "synthetic", "state=", "code="):
                    self.assertNotIn(private, output.getvalue() + str(failure.exception))
                self.assertTrue(tunnel.stdout.closed)

    def test_no_code_never_echoes_process_output(self) -> None:
        self.file.open = mock_open(read_data=FIELD + ORIGIN + PATH)
        tunnel = self.launch.return_value
        tunnel.poll.return_value = 2
        tunnel.stdout = io.BytesIO(b"private ERR_NGROK_123abc ERR_NGROK_12345678\n" * 3000)
        with (
            redirect_stdout(io.StringIO()),
            self.assertRaisesRegex(RuntimeError, "status 2") as err,
        ):
            callback.main()
        self.assertNotIn("private", str(err.exception))
        self.assertNotIn("ERR_NGROK", str(err.exception))
        self.assertTrue(tunnel.stdout.closed)

    def test_local_relay_is_the_only_tunnel_target_and_interrupt_stops_its_child(self) -> None:
        self.file.open = mock_open(read_data=f"OWNER_API_KEY=private\n{FIELD}{ORIGIN}{PATH}\n")
        relay = MagicMock(server_port=45678)
        self.server.return_value.__enter__.return_value = relay
        relay.handle_request.side_effect = KeyboardInterrupt
        tunnel = self.launch.return_value
        tunnel.poll.return_value = None
        with redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            callback.main()
        self.server.assert_called_once_with(("127.0.0.1", 0), callback.Callback)
        self.launch.assert_called_once_with(
            [
                "ngrok",
                "http",
                "http://127.0.0.1:45678",
                f"--url={ORIGIN}",
                "--inspect=false",
                "--log=false",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        tunnel.terminate.assert_called_once()
        tunnel.wait.assert_called_once_with(timeout=5)
