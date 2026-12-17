"""Expose only the Google Health browser callback through an existing ngrok hostname."""

import argparse
import re
import subprocess
import sys
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import BinaryIO

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
CALLBACK = "/google-health/oauth/callback"
MESSAGES = {
    200: "Google Health permissions saved. Return to Watch connection in Settings.",
    400: "No new permissions saved. Try connecting again from Watch connection in Settings.",
    409: "Google Health is disabled. Check your diary server settings.",
    503: "Google Health is unavailable. Try connecting again later.",
}


def ngrok_failure(code: str | None, exit_status: int) -> str:
    if code is None:
        return (
            f"ngrok exited with status {exit_status} without an error code. "
            "Check 'ngrok version' and 'ngrok config check' locally."
        )
    if code == "ERR_NGROK_121":
        hint = "Update ngrok with the package manager that installed it, then retry."
    elif code in {"ERR_NGROK_105", "ERR_NGROK_106", "ERR_NGROK_107", "ERR_NGROK_4018"}:
        hint = "Check the agent authtoken in the ngrok dashboard. Never share the token."
    elif code == "ERR_NGROK_108":
        hint = "The account has reached its agent session limit. Check active ngrok agents."
    elif code in {"ERR_NGROK_313", "ERR_NGROK_314"}:
        hint = (
            "Use the assigned dev domain from https://dashboard.ngrok.com/domains in both "
            "Google's redirect URI and GOOGLE_HEALTH_REDIRECT_URI. Restart the diary server."
        )
    elif code == "ERR_NGROK_334":
        hint = "This endpoint is already online. Check the existing tunnel before retrying."
    elif code == "ERR_NGROK_320":
        hint = "This hostname belongs to a different account. Check the ngrok domain reservation."
    else:
        hint = "Look up this code at https://ngrok.com/docs/errors/reference."
    return f"ngrok stopped ({code}). {hint}"


def drain_diagnostics(stream: BinaryIO, codes: list[str]) -> None:
    # Drain continuously so a full pipe cannot stall the relay. Errors can contain credentials,
    # URLs and account details. Keep only the first public error identifier.
    with stream:
        while chunk := stream.readline(8192):
            if not codes and (match := re.search(rb"\bERR_NGROK_[0-9]{1,7}\b", chunk)):
                codes.append(match[0].decode("ascii"))


def ngrok_origin() -> str:
    values = []
    with ENV_FILE.open(encoding="utf-8-sig") as stream:
        for line in stream:
            name, _, value = line.partition("=")
            if name.strip() == "GOOGLE_HEALTH_REDIRECT_URI":
                values.append(value.strip())
    if len(values) == 1:
        match = re.fullmatch(
            r"""(['"]?)(https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"""
            r"\.(?:ngrok\.app|ngrok-free\.(?:app|dev)))" + re.escape(CALLBACK) + r"\1",
            values[0],
        )
        if match:
            return match[2]
    raise ValueError(
        f"Set GOOGLE_HEALTH_REDIRECT_URI to https://<your-ngrok-host>{CALLBACK}. "
        "Use your assigned ngrok-free.app or ngrok-free.dev domain, or a reserved ngrok.app name."
    )


def callback_status(path: str) -> int:
    # Fixed upstream. Never forward browser headers, follow redirects or pass through HTML.
    try:
        with closing(HTTPConnection("127.0.0.1", 8000, timeout=10)) as api:
            api.request("GET", path)
            with api.getresponse() as response:
                if response.getheader("Cache-Control") != "no-store":
                    return 502
                if response.status in (200, 400):
                    if b"<title>Watch connection</title>" not in response.read(2048):
                        return 502
                return response.status
    except (OSError, HTTPException):
        return 502


class Callback(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, format: str, *args: object) -> None:
        # The standard access and error logs include the request target.
        pass

    def send_error(self, code: int, message: str = "", explain: str = "") -> None:
        # Never reflect a malformed request line, headers or unsupported method.
        self._reply(404, "Not found.")

    def _reply(self, status: int, message: str, *, forwarded: bool = False) -> None:
        self.close_connection = True
        body = message.encode()
        self.send_response_only(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        if forwarded:
            self.send_header("X-Mood-Callback", "1")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self) -> None:
        # Check the original target too. BaseHTTPRequestHandler normalizes leading slashes.
        if (
            self.requestline != f"GET {self.path} {self.request_version}"
            or self.path.partition("?")[0] != CALLBACK
            or not self.path.isascii()
            or not self.path.isprintable()
            or "#" in self.path
            or "Transfer-Encoding" in self.headers
            or self.headers.get_all("Content-Length") not in (None, ["0"])
        ):
            self.send_error(404)
            return
        status = callback_status(self.path)
        if status in MESSAGES:
            self._reply(status, MESSAGES[status], forwarded=True)
        else:
            self._reply(502, "Could not reach the diary callback. Check the local server.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--confirm-metadata-only",
        action="store_true",
        help="Confirm ngrok Cloud Traffic Inspector has Full Capture off and no query exports.",
    )
    if not parser.parse_args().confirm_metadata_only:
        parser.error(
            "Check that ngrok Full Capture and query exports are off, then run again with "
            "--confirm-metadata-only."
        )
    origin = ngrok_origin()
    if callback_status(CALLBACK) != 400:
        raise RuntimeError(
            "Could not verify the local callback. Run python scripts/start_local.py "
            "--check-google-health before starting ngrok."
        )
    with ThreadingHTTPServer(("127.0.0.1", 0), Callback) as relay:
        relay.timeout = 0.5
        tunnel = subprocess.Popen(
            [
                "ngrok",
                "http",
                f"http://127.0.0.1:{relay.server_port}",
                f"--url={origin}",
                "--inspect=false",
                "--log=false",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            codes: list[str] = []
            assert tunnel.stdout is not None
            reader = Thread(target=drain_diagnostics, args=(tunnel.stdout, codes), daemon=True)
            reader.start()
            print("Starting the callback tunnel. Press Ctrl+C here to stop it.", flush=True)
            while (status := tunnel.poll()) is None:
                relay.handle_request()
            reader.join(timeout=2)
            raise RuntimeError(ngrok_failure(codes[0] if codes else None, status))
        finally:
            if tunnel.poll() is None:
                tunnel.terminate()
                try:
                    tunnel.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    tunnel.kill()
                    tunnel.wait()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, UnicodeError, subprocess.SubprocessError):
        sys.exit("Could not start the callback. Check .env and the ngrok installation.")
    except (ValueError, RuntimeError) as error:
        sys.exit(str(error))
