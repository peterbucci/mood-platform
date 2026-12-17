"""Android launcher checks without Docker, npm, a network or a connected device."""

import hashlib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

from scripts import start_local as local

PHONE = ("adb", "-s", "test-phone")
EMULATOR = ("adb", "-s", "emulator-5554")
CLI = Path("node_modules/expo/bin/cli")
PACKAGE = f"package:{local.EXPO_PACKAGE}"


class GoogleHealthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch.object(sys, "argv", ["start_local.py", "--check-google-health"]))
        self.start = self.enterContext(patch.object(local, "start_backend"))
        self.run = self.enterContext(patch.object(local, "run"))
        self.logs = self.enterContext(patch.object(subprocess, "run"))
        self.output = self.enterContext(patch.object(sys, "stdout", new_callable=io.StringIO))

    def test_starts_and_checks_both_services_without_launching_mobile_or_consent(self) -> None:
        self.logs.return_value.stdout = b'api | "GET /google-health/oauth/callback HTTP/1.1" 400'
        local.main()
        self.start.assert_called_once_with(wait_for_worker=True)
        command = (*local.COMPOSE, "exec", "-T")
        check = ("python", "-m", "app.check_google_health")
        self.assertEqual(
            self.run.call_args_list,
            [
                call(*command, "worker", *check, "--worker"),
                call(*command, "api", *check),
            ],
        )
        self.assertTrue(self.logs.call_args.kwargs["capture_output"])
        self.assertIn("Ready for the phone check", self.output.getvalue())

    def test_missing_or_unsafe_access_logs_stop_without_printing_them(self) -> None:
        for logs in (
            b"",
            b'GET /google-health/oauth/callback?code=private HTTP/1.1" 400',
            b'GET /google-health/oauth/callback HTTP/1.1" 400\ninvalid-probe',
        ):
            self.logs.return_value.stdout = logs
            with self.assertRaisesRegex(RuntimeError, "Stop before consent") as failure:
                local.main()
            for value in ("private", "invalid-probe"):
                self.assertNotIn(value, str(failure.exception) + self.output.getvalue())


class FrontendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(local, "ROOT", self.root))
        self.enterContext(patch.object(local.shutil, "which", return_value="npm"))
        self.npm = self.enterContext(patch.object(local, "run"))
        frontend = self.root / "apps/frontend"
        frontend.mkdir(parents=True)
        self.manifest = {"dependencies": {"expo": "~58.1.3"}}
        (frontend / "package.json").write_text(json.dumps(self.manifest))
        self.lock = self.root / "package-lock.json"

    def install(self, version: str) -> None:
        cli = self.root / CLI
        cli.parent.mkdir(parents=True, exist_ok=True)
        cli.touch()
        (cli.parents[1] / "package.json").write_text(json.dumps({"version": version}))

    def test_matching_workspace_lock_installs_once(self) -> None:
        self.lock.write_text(json.dumps({"packages": {"apps/frontend": self.manifest}}))
        self.npm.side_effect = lambda *_: self.install("58.1.3")
        self.assertEqual(local.prepare_frontend(), (self.root / CLI, "58"))
        self.assertEqual(local.prepare_frontend(), (self.root / CLI, "58"))
        self.npm.assert_called_once_with("npm", "ci", "--no-audit", "--no-fund")

    def test_refreshes_an_older_patch_on_the_computer(self) -> None:
        self.install("58.0.1")
        packages = {"apps/frontend": self.manifest, "node_modules/expo": {"version": "58.1.3"}}
        self.lock.write_text(json.dumps({"packages": packages}))
        self.npm.side_effect = lambda *_: self.install("58.1.3")
        self.assertEqual(local.prepare_frontend(), (self.root / CLI, "58"))
        self.npm.assert_called_once_with("npm", "ci", "--no-audit", "--no-fund")

    def require_notifications(self, *, workspace: bool = False) -> Path:
        self.install("58.1.3")
        self.manifest["dependencies"]["expo-notifications"] = "~58.1.11"
        (self.root / "apps/frontend/package.json").write_text(json.dumps(self.manifest))
        module = "node_modules/expo-notifications"
        packages = {"apps/frontend": self.manifest, module: {"version": "58.1.11"}}
        if workspace:
            module = f"apps/frontend/{module}"
            packages[module] = {"version": "58.1.12"}
        self.lock.write_text(json.dumps({"packages": packages}))
        path = self.root / module / "package.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def test_adds_missing_notifications_once_without_reinstalling_expo(self) -> None:
        path = self.require_notifications()
        self.npm.side_effect = lambda *_: path.write_text('{"version": "58.1.11"}')
        self.assertEqual(local.prepare_frontend(), (self.root / CLI, "58"))
        self.assertEqual(local.prepare_frontend(), (self.root / CLI, "58"))
        self.npm.assert_called_once_with("npm", "install", "--no-audit", "--no-fund")

    def test_workspace_notifications_take_precedence_over_hoisted_copy(self) -> None:
        path = self.require_notifications(workspace=True)
        hoisted = self.root / "node_modules/expo-notifications/package.json"
        hoisted.parent.mkdir(parents=True)
        hoisted.write_text('{"version": "58.1.11"}')
        path.write_text('{"version": "58.1.10"}')
        self.npm.side_effect = lambda *_: path.write_text('{"version": "58.1.12"}')
        self.assertEqual(local.prepare_frontend(), (self.root / CLI, "58"))
        self.assertEqual(local.prepare_frontend(), (self.root / CLI, "58"))
        self.npm.assert_called_once_with("npm", "install", "--no-audit", "--no-fund")

    def test_never_launches_with_incorrect_notifications_after_install(self) -> None:
        path = self.require_notifications()
        path.write_text('{"version": "58.1.10"}')
        with self.assertRaisesRegex(RuntimeError, "expo-notifications"):
            local.prepare_frontend()
        self.npm.assert_called_once_with("npm", "install", "--no-audit", "--no-fund")

    def test_stale_workspace_updates_computer_dependencies(self) -> None:
        self.install("51.0.39")
        old = {"dependencies": {"expo": "~51.0.39"}}
        self.lock.write_text(json.dumps({"packages": {"apps/frontend": old}}))
        self.npm.side_effect = lambda *_: self.install("58.1.3")
        self.assertEqual(local.prepare_frontend(), (self.root / CLI, "58"))
        self.npm.assert_called_once_with("npm", "install", "--no-audit", "--no-fund")

    def test_never_launches_a_stale_sdk(self) -> None:
        self.install("51.0.39")
        with self.assertRaisesRegex(RuntimeError, "did not install Expo SDK 58"):
            local.prepare_frontend()


class AndroidTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch.object(local, "find_adb", return_value="adb"))
        self.enterContext(patch.object(local, "prepare_frontend", return_value=(CLI, "58")))

    def test_phone_accepts_58_without_changing_apps_or_prompting(self) -> None:
        replies = ["", "device", PHONE[-1], "0", PACKAGE, "versionName=58.0.7"]
        with (
            patch.object(sys, "argv", ["start_local.py", "--phone"]),
            patch.object(local, "adb_command", side_effect=replies) as adb,
            patch("builtins.input") as prompt,
            patch.object(local, "start_backend"),
            patch.object(local, "start_android") as start,
        ):
            local.main()
        prompt.assert_not_called()
        start.assert_called_once_with(PHONE, CLI, phone=True)
        self.assertEqual(
            adb.call_args_list,
            [
                call(("adb", "-d"), "wait-for-usb-device", timeout=90),
                call(("adb", "-d"), "get-state"),
                call(("adb", "-d"), "get-serialno"),
                call(PHONE, "shell", "am", "get-current-user"),
                call(PHONE, "shell", "pm", "list", "packages", "--user", "0", local.EXPO_PACKAGE),
                call(PHONE, "shell", "dumpsys", "package", local.EXPO_PACKAGE),
            ],
        )

    def test_newer_or_unreadable_version_is_never_replaced(self) -> None:
        for device in (PHONE, EMULATOR):
            for info in ("versionName=59.0.1", ""):
                with (
                    self.subTest(device=device, info=info),
                    patch.object(local, "adb_command", side_effect=["0", PACKAGE, info]) as adb,
                    patch.object(local, "verified_expo_apk") as download,
                    self.assertRaises(RuntimeError),
                ):
                    local.ensure_expo_go(device, "58")
                download.assert_not_called()
                self.assertEqual(adb.call_count, 3)

    def test_installs_missing_or_older_expo_go_then_continues_launch(self) -> None:
        for existing in ([""], [PACKAGE, "versionName=2.31.2"], [PACKAGE, "versionName=54.0.6"]):
            replies = [
                "",
                "device",
                PHONE[-1],
                "10",
                *existing,
                "Success",
                PACKAGE,
                "versionName=58.0.7",
            ]
            with (
                self.subTest(existing=existing),
                patch.object(sys, "argv", ["start_local.py", "--phone"]),
                patch.object(local, "adb_command", side_effect=replies) as adb,
                patch.object(local, "verified_expo_apk", return_value=Path("go.apk")),
                patch.object(local, "start_backend"),
                patch.object(local, "start_android") as start,
            ):
                local.main()
                adb.assert_any_call(PHONE, "install", "-r", "--user", "10", "go.apk", timeout=240)
                self.assertFalse(any("uninstall" in c.args for c in adb.call_args_list))
                start.assert_called_once_with(PHONE, CLI, phone=True)

    def test_download_verifies_and_reuses_only_matching_apk(self) -> None:
        apk = Path(self.enterContext(TemporaryDirectory())) / "go.apk"
        self.enterContext(patch.object(local, "EXPO_APK", apk))
        self.enterContext(
            patch.object(local, "EXPO_APK_SHA256", hashlib.sha256(b"verified").hexdigest())
        )
        with patch.object(local.urllib.request, "urlopen", return_value=io.BytesIO(b"bad")):
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                local.verified_expo_apk()
            self.assertFalse(apk.exists())
        apk.write_bytes(b"damaged cache")
        with patch.object(
            local.urllib.request, "urlopen", return_value=io.BytesIO(b"verified")
        ) as get:
            self.assertEqual(local.verified_expo_apk().read_bytes(), b"verified")
            self.assertEqual(local.verified_expo_apk(), apk)
            get.assert_called_once_with(local.EXPO_APK_URL, timeout=90)

    def test_store_fallback_waits_for_update_without_removing_app(self) -> None:
        old = [PACKAGE, "versionName=54.0.6"]
        replies = [
            "0",
            *old,
            RuntimeError("INSTALL_FAILED_UPDATE_INCOMPATIBLE"),
            "Starting",
            *old,
            PACKAGE,
            "versionName=58.0.7",
        ]
        with (
            patch.object(local, "verified_expo_apk", return_value=Path("go.apk")),
            patch.object(local, "adb_command", side_effect=replies) as adb,
            patch.object(local.time, "sleep") as delay,
        ):
            local.ensure_expo_go(PHONE, "58")
        self.assertIn("market://details?id=host.exp.exponent", adb.call_args_list[4].args)
        delay.assert_called_once()
        self.assertTrue(
            all(c.args[0] == PHONE and "uninstall" not in c.args for c in adb.call_args_list)
        )

    def test_wrong_version_after_install_does_not_launch(self) -> None:
        replies = ["0", "", "Success", PACKAGE, "versionName=54.0.6"]
        with (
            patch.object(local, "verified_expo_apk", return_value=Path("go.apk")),
            patch.object(local, "adb_command", side_effect=replies),
            self.assertRaisesRegex(RuntimeError, "Could not confirm"),
        ):
            local.ensure_expo_go(PHONE, "58")

    def test_missing_or_unapproved_phone_stops_before_backend(self) -> None:
        with (
            patch.object(sys, "argv", ["start_local.py", "--phone"]),
            patch.object(local, "start_backend") as backend,
            patch.object(local.subprocess, "run") as run,
        ):
            run.side_effect = subprocess.TimeoutExpired("adb", 90)
            with self.assertRaisesRegex(RuntimeError, "90 seconds"):
                local.main()
            run.side_effect = None
            run.return_value = subprocess.CompletedProcess([], 1, "", "error: device unauthorized")
            with self.assertRaisesRegex(RuntimeError, "Allow USB debugging"):
                local.main()
            backend.assert_not_called()

    def test_default_target_ignores_usb_and_boots_emulator(self) -> None:
        devices = "test-phone\tdevice\n"
        replies = [devices, devices + "emulator-5554\tdevice\n", "1"]
        with (
            patch.object(local, "find_adb", return_value="sdk/platform-tools/adb"),
            patch.object(local, "adb_command", side_effect=replies) as adb,
            patch.object(Path, "is_file", return_value=True),
            patch.object(local.subprocess, "check_output", return_value="Medium_Phone_API_36\n"),
            patch.object(local.subprocess, "Popen") as boot,
            patch.object(local.time, "sleep"),
        ):
            emulator = local.prepare_emulator()
        self.assertEqual(emulator[-2:], EMULATOR[-2:])
        self.assertEqual(boot.call_args.args[0][1:], ["-avd", "Medium_Phone_API_36"])
        adb.assert_called_with(emulator, "shell", "getprop", "sys.boot_completed")

    def test_metro_probe_uses_read_only_expo_go_endpoint(self) -> None:
        process = Mock()
        process.poll.return_value = None
        with patch.object(
            local.urllib.request, "urlopen", return_value=io.BytesIO(b'{"runtime":"expo"}')
        ) as get:
            local.wait_for_metro(process, 8082)
        get.assert_called_once_with(
            "http://127.0.0.1:8082/_expo/open?platform=android&runtime=expo", timeout=2
        )

    def test_launch_targets_one_device_and_preserves_existing_forwards_on_interrupt(self) -> None:
        self.enterContext(patch.object(local.socket, "socket"))
        self.enterContext(patch.object(local, "wait_for_metro"))
        for device, port, api in (
            (PHONE, "8082", "http://127.0.0.1:8000"),
            (EMULATOR, "8081", local.EMULATOR_API),
        ):
            metro = Mock()
            metro.poll.return_value = None
            metro.wait.side_effect = [KeyboardInterrupt(), 0]
            with (
                self.subTest(device=device),
                patch.object(local, "adb_command", return_value="UsbFfs tcp:8000 tcp:8000") as adb,
                patch.object(local.subprocess, "Popen", return_value=metro) as launch,
                self.assertRaises(KeyboardInterrupt),
            ):
                local.start_android(device, CLI, phone=device == PHONE)
            self.assertEqual(
                launch.call_args.args[0],
                ["node", str(CLI), "start", "--go", "--localhost", "--port", port],
            )
            env = launch.call_args.kwargs["env"]
            self.assertEqual(env["EXPO_PUBLIC_API_BASE_URL"], api)
            self.assertEqual(env["EXPO_OFFLINE"], "1")
            self.assertIn(f"exp://127.0.0.1:{port}", adb.call_args_list[2].args)
            self.assertTrue(all(c.args[0] == device for c in adb.call_args_list))
            adb.assert_any_call(device, "reverse", "--no-rebind", f"tcp:{port}", f"tcp:{port}")
            adb.assert_called_with(device, "reverse", "--remove", f"tcp:{port}", timeout=5)
            self.assertEqual(adb.call_count, 4)
            metro.terminate.assert_called_once()
