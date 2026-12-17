"""Start the local development backend and Expo on Android (emulator or USB phone)."""

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
READY_URL = "http://127.0.0.1:8000/health/ready"
EMULATOR_API = "http://10.0.2.2:8000"
PHONE_PORT = 8082  # Keep the emulator's Metro session on 8081 separate.
EXPO_PACKAGE = "host.exp.exponent"
# Android asset and SHA-256 published by expo/expo-go-releases for SDK 58.
EXPO_GO_VERSION = "58.0.7"
EXPO_RELEASE = f"Expo-Go-{EXPO_GO_VERSION}"
EXPO_APK_URL = (
    f"https://github.com/expo/expo-go-releases/releases/download/{EXPO_RELEASE}/{EXPO_RELEASE}.apk"
)
EXPO_APK_SHA256 = "9bc02e54e7a5e55f8b1286dd0ee9dcfe184537343d55f1a290065f6d889b8e56"
EXPO_APK = Path.home() / ".expo" / "android-apk-cache" / f"{EXPO_RELEASE}.apk"
COMPOSE = (
    "docker",
    "compose",
    "-p",
    "mood-platform-diary",
    "-f",
    "docker-compose.yml",
    "-f",
    "compose.diary.yml",
)


def run(*command: str) -> None:
    print(" ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def ensure_docker() -> None:
    deadline = time.monotonic() + 120
    starting = False
    while True:
        probe = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=20,
        )
        if probe.returncode == 0:
            return
        if "access is denied" in probe.stderr.lower():
            raise RuntimeError(
                "Windows denied access to Docker. Open Docker Desktop and run 'docker info' "
                "in your regular PowerShell window before retrying."
            )
        if os.name != "nt" or time.monotonic() >= deadline:
            raise RuntimeError(f"Docker is unavailable. Check Docker Desktop.\n{probe.stderr}")
        if not starting:
            print("Starting Docker Desktop and waiting for the Linux engine...", flush=True)
            subprocess.run(["docker", "desktop", "start", "--detach"], cwd=ROOT, check=True)
            starting = True
        time.sleep(2)


def start_backend(*, wait_for_worker: bool = False) -> None:
    if not (ROOT / ".env").is_file():
        raise RuntimeError(
            "Missing .env. Complete the first-time setup in docs/getting-started.md."
        )
    ensure_docker()
    run(*COMPOSE, "up", "-d", "--wait", "--wait-timeout", "90", "postgres", "redis")
    # Both services use the same Dockerfile. Build once, bypassing Compose Bake (#13243).
    run("docker", "build", "-t", "mood-platform-diary-backend:local", "./apps/backend")
    run(
        *COMPOSE,
        "run",
        "--rm",
        "--no-deps",
        "--pull",
        "never",
        "api",
        "python",
        "-m",
        "alembic",
        "-c",
        "alembic.ini",
        "upgrade",
        "head",
    )
    wait = ("--wait", "--wait-timeout", "90") if wait_for_worker else ()
    run(*COMPOSE, "up", "-d", *wait, "--no-deps", "--no-build", "--pull", "never", "api", "worker")

    print("Waiting for the API...", flush=True)
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(READY_URL, timeout=3) as response:
                if json.load(response).get("status") == "ready":
                    print(f"API ready at {READY_URL}", flush=True)
                    return
        except (OSError, ValueError):
            pass  # A connection refusal or HTTP 503 is normal during startup.
        time.sleep(2)
    raise RuntimeError(f"API did not become ready. Check '{' '.join(COMPOSE)} logs --tail 40 api'.")


def check_google_health() -> None:
    start_backend(wait_for_worker=True)
    for service, flags in (("worker", ("--worker",)), ("api", ())):
        run(*COMPOSE, "exec", "-T", service, "python", "-m", "app.check_google_health", *flags)

    # Keep raw logs in memory. A silent or unexpected log format is inconclusive.
    logs = subprocess.run(
        [*COMPOSE, "logs", "--no-color", "--since", "2m", "--tail", "200", "api"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        timeout=15,
    ).stdout
    if b"invalid-probe" in logs or b"/google-health/oauth/callback?" in logs:
        raise RuntimeError("Callback parameters appeared in API logs. Stop before consent.")
    if not re.search(rb'GET /google-health/oauth/callback HTTP/1\.[01]" 400', logs):
        raise RuntimeError("Could not verify the callback in API logs. Stop before consent.")
    print("Callback rejected without logging the query. Ready for the phone check.")


def installed_package(name: str) -> tuple[Path, str] | None:
    # Match Node's resolution order. A workspace copy shadows a hoisted version.
    for base in (ROOT / "apps/frontend", ROOT):
        package = base / "node_modules" / name
        manifest = package / "package.json"
        if manifest.is_file():
            return package, json.loads(manifest.read_text(encoding="utf-8")).get("version", "")
    return None


def installed_cli(sdk: str, expected_version: str | None = None) -> Path | None:
    installed = installed_package("expo")
    if not installed:
        return None
    expo, version = installed
    if expected_version and version != expected_version:
        return None
    cli = expo / "bin/cli"
    return cli if version.startswith(f"{sdk}.") and cli.is_file() else None


def prepare_frontend() -> tuple[Path, str]:
    manifest = json.loads((ROOT / "apps/frontend/package.json").read_text(encoding="utf-8"))
    sdk = manifest["dependencies"]["expo"].lstrip("~^").split(".")[0]
    lock = ROOT / "package-lock.json"

    def check_installation() -> tuple[Path | None, bool, bool]:
        packages = json.loads(lock.read_text(encoding="utf-8"))["packages"] if lock.exists() else {}
        locked = packages.get("apps/frontend", {})
        matches = all(manifest.get(k) == locked.get(k) for k in ("dependencies", "devDependencies"))

        def version(name: str) -> str | None:
            package = packages.get(f"apps/frontend/node_modules/{name}") or packages.get(
                f"node_modules/{name}", {}
            )
            return package.get("version")

        cli = installed_cli(sdk, version("expo") if matches else None)
        if "expo-notifications" not in manifest["dependencies"]:
            return cli, matches, True
        expected = version("expo-notifications")
        installed = installed_package("expo-notifications")
        return cli, matches and bool(expected), bool(installed and installed[1] == expected)

    cli, matches, notifications_ready = check_installation()
    if not cli or not matches or not notifications_ready:
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        if not npm:
            raise RuntimeError("Install Node.js with npm to launch Expo.")
        print(f"Setting up Expo SDK {sdk} on this computer...", flush=True)
        # Avoid clearing a working Expo installation just to add the reminders module.
        run(npm, "ci" if matches and not cli else "install", "--no-audit", "--no-fund")
        cli, _, notifications_ready = check_installation()
        if not cli:
            raise RuntimeError(f"npm did not install Expo SDK {sdk}. Check the output above.")
        if not notifications_ready:
            raise RuntimeError("npm did not install the locked expo-notifications version.")
    return cli, sdk


def find_adb() -> str:
    for key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if sdk := os.getenv(key):
            path = Path(sdk) / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
            if path.is_file():
                return str(path)
    if adb := shutil.which("adb"):
        return adb
    raise RuntimeError("Install Android SDK Platform-Tools and set ANDROID_HOME to the SDK folder.")


def adb_command(device: tuple[str, ...], *args: str, timeout: int = 30) -> str:
    result = subprocess.run(
        [*device, *args], capture_output=True, text=True, errors="replace", timeout=timeout
    )
    if result.returncode or "Error:" in result.stderr or result.stdout.startswith("Error:"):
        detail = (result.stderr or result.stdout).strip()
        if "unauthorized" in detail.lower():
            raise RuntimeError("Unlock the phone, tap Allow USB debugging, then retry.")
        if "more than one" in detail.lower():
            raise RuntimeError("Connect only one Android phone by USB, then retry.")
        if "no devices" in detail.lower() or "offline" in detail.lower():
            raise RuntimeError(
                "No Android phone ready. Use a USB data cable, enable USB debugging "
                "and accept the prompt on your unlocked phone."
            )
        raise RuntimeError(f"Android command failed. {detail}")
    return result.stdout.strip()


def prepare_phone() -> tuple[str, ...]:
    # -d selects USB even when an emulator is running. Pin subsequent calls to this phone.
    usb = (find_adb(), "-d")
    print("Connect your unlocked Android phone by USB and allow USB debugging.", flush=True)
    try:
        adb_command(usb, "wait-for-usb-device", timeout=90)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            "No authorized USB phone after 90 seconds. Check your data cable, "
            "Developer options and the debugging prompt on the phone."
        ) from exc
    if adb_command(usb, "get-state") != "device":
        raise RuntimeError("Unlock the phone and allow USB debugging on this computer.")
    return (usb[0], "-s", adb_command(usb, "get-serialno"))


def prepare_emulator() -> tuple[str, ...]:
    adb = find_adb()
    # Expo's --android switch can select a plugged-in phone instead of the emulator.
    deadline = time.monotonic() + 150
    started = False
    while time.monotonic() < deadline:
        devices = adb_command((adb,), "devices")
        match = re.search(r"^(emulator-\d+)\s+(\w+)", devices, re.MULTILINE)
        if match:
            device = (adb, "-s", match[1])
            if (
                match[2] == "device"
                and adb_command(device, "shell", "getprop", "sys.boot_completed") == "1"
            ):
                return device
        elif not started:
            exe = "emulator.exe" if os.name == "nt" else "emulator"
            emulator = Path(adb).parents[1] / "emulator" / exe
            if not emulator.is_file():
                raise RuntimeError("Start an Android emulator in Android Studio and retry.")
            avds = subprocess.check_output([emulator, "-list-avds"], text=True, timeout=15)
            name = next((v for v in avds.splitlines() if re.fullmatch(r"[\w.-]+", v)), None)
            if not name:
                raise RuntimeError("Create an Android emulator in Android Studio first.")
            print(f"Starting emulator {name}...", flush=True)
            subprocess.Popen(
                [emulator, "-avd", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            started = True
        time.sleep(1)
    raise RuntimeError("Android emulator did not finish booting. Check Android Studio.")


def verified_expo_apk() -> Path:
    def verified(path: Path) -> bool:
        with path.open("rb") as apk:
            return hashlib.file_digest(apk, "sha256").hexdigest() == EXPO_APK_SHA256

    if EXPO_APK.is_file() and verified(EXPO_APK):
        return EXPO_APK
    print(f"Downloading Expo Go {EXPO_GO_VERSION} from Expo (224 MB)...", flush=True)
    EXPO_APK.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=EXPO_APK.parent) as folder:
        download = Path(folder) / EXPO_APK.name
        with urllib.request.urlopen(EXPO_APK_URL, timeout=90) as response, download.open("wb") as f:
            shutil.copyfileobj(response, f)
        if not verified(download):
            raise RuntimeError("Expo Go download failed SHA-256 verification.")
        download.replace(EXPO_APK)
    return EXPO_APK


def expo_go_version(device: tuple[str, ...], user: str) -> str | None:
    packages = adb_command(device, "shell", "pm", "list", "packages", "--user", user, EXPO_PACKAGE)
    if f"package:{EXPO_PACKAGE}" not in packages.splitlines():
        return None
    info = adb_command(device, "shell", "dumpsys", "package", EXPO_PACKAGE)
    version = re.search(r"\bversionName=(\d+\.\S+)", info)
    if not version:
        raise RuntimeError("Could not read the installed Expo Go version.")
    return version[1]


def ensure_expo_go(device: tuple[str, ...], sdk: str) -> None:
    user = adb_command(device, "shell", "am", "get-current-user")
    if not user.isdecimal():
        raise RuntimeError("Unlock Android and retry. Could not identify the active profile.")
    installed = expo_go_version(device, user)
    if installed and installed.startswith(f"{sdk}."):
        return
    if installed and int(installed.split(".")[0]) > int(sdk):
        raise RuntimeError(
            f"Expo Go {installed} is newer than SDK {sdk}. No downgrade was attempted."
        )
    if not EXPO_GO_VERSION.startswith(f"{sdk}."):
        raise RuntimeError(f"No verified Expo Go installer configured for SDK {sdk}.")

    try:
        apk = verified_expo_apk()
        print(f"Installing Expo Go {EXPO_GO_VERSION}. Approve on Android if prompted.", flush=True)
        # -r keeps app data. Never uninstall or request a downgrade.
        result = adb_command(device, "install", "-r", "--user", user, str(apk), timeout=240)
        if "Success" not in result:
            raise RuntimeError(result or "Android did not confirm installation.")
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        # Some phones only accept updates signed by the original store.
        print(f"{error}\nOpening Expo Go in Google Play. Tap Install or Update.", flush=True)
        store = adb_command(
            device,
            "shell",
            "am",
            "start",
            "--user",
            user,
            "-a",
            "android.intent.action.VIEW",
            "-d",
            f"market://details?id={EXPO_PACKAGE}",
            "-p",
            "com.android.vending",
        )
        if "Error:" in store:
            raise RuntimeError(
                f"Google Play is unavailable. Install Expo Go for SDK {sdk}."
            ) from error
        deadline = time.monotonic() + 240
        current = installed
        while time.monotonic() < deadline:
            current = expo_go_version(device, user)
            if current and current.startswith(f"{sdk}."):
                break
            time.sleep(3)
    else:
        current = expo_go_version(device, user)
    if not current or not current.startswith(f"{sdk}."):
        raise RuntimeError(
            f"Could not confirm Expo Go {sdk}.x on Android. Found {current or 'no Expo Go'}."
        )
    print(f"Expo Go {current} is ready.", flush=True)


def wait_for_metro(process: subprocess.Popen, port: int) -> None:
    deadline = time.monotonic() + 90
    endpoint = f"http://127.0.0.1:{port}/_expo/open?platform=android&runtime=expo"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Expo exited before Metro became ready. See the output above.")
        try:
            with urllib.request.urlopen(endpoint, timeout=2) as r:
                if json.load(r).get("runtime") == "expo":
                    return
        except (OSError, ValueError):
            pass
        time.sleep(0.5)
    raise RuntimeError(f"Metro did not start on port {port}. Check the Expo output above.")


def start_android(device: tuple[str, ...], cli: Path, *, phone: bool) -> None:
    target = "USB phone" if phone else "emulator"
    metro_port = PHONE_PORT if phone else 8081
    ports = ["tcp:8000"] if phone else []
    ports.append(f"tcp:{metro_port}")
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", metro_port))
        except OSError as exc:
            raise RuntimeError(
                f"Port {metro_port} is busy. Stop the previous {target} run."
            ) from exc
    env = {
        **os.environ,
        "EXPO_PUBLIC_API_BASE_URL": "http://127.0.0.1:8000" if phone else EMULATOR_API,
        "REACT_NATIVE_PACKAGER_HOSTNAME": "127.0.0.1",
        "EXPO_OFFLINE": "1",
    }
    env.pop("EXPO_PACKAGER_PROXY_URL", None)
    created = []
    process = None
    try:
        current = adb_command(device, "reverse", "--list")
        mappings = [line.split()[-2:] for line in current.splitlines()]
        for port in ports:
            if [port, port] not in mappings:
                adb_command(device, "reverse", "--no-rebind", port, port)
                created.append(port)
        print(f"Starting Expo for your {target}. Keep this terminal open.", flush=True)
        # Start the CLI directly so Ctrl+C only needs to stop one Metro process.
        process = subprocess.Popen(
            ["node", str(cli), "start", "--go", "--localhost", "--port", str(metro_port)],
            cwd=ROOT / "apps" / "frontend",
            env=env,
        )
        wait_for_metro(process, metro_port)
        result = adb_command(
            device,
            "shell",
            "am",
            "start",
            "-a",
            "android.intent.action.VIEW",
            "-d",
            f"exp://127.0.0.1:{metro_port}",
            "-p",
            EXPO_PACKAGE,
        )
        if "Error:" in result:
            raise RuntimeError(result)
        print(f"Opened Expo Go on your {target}. Press Ctrl+C here when finished.", flush=True)
        if process.wait():
            raise RuntimeError("Expo stopped unexpectedly. Check the terminal output above.")
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        for port in created:
            try:
                adb_command(device, "reverse", "--remove", port, timeout=5)
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                pass  # Unplugging also removes the USB mappings.


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--phone", action="store_true", help="Open Expo Go on a USB Android phone.")
    mode.add_argument("--backend-only", action="store_true", help="Skip the Android app.")
    mode.add_argument(
        "--check-google-health",
        action="store_true",
        help="Start and check the private diary server before connecting Google Health.",
    )
    mode.add_argument("--stop", action="store_true", help="Stop only the diary test containers.")
    args = parser.parse_args()
    if args.stop:
        run(*COMPOSE, "stop")
        return
    if args.check_google_health:
        check_google_health()
        return
    if args.backend_only:
        start_backend()
        return
    cli, sdk = prepare_frontend()
    device = prepare_phone() if args.phone else prepare_emulator()
    ensure_expo_go(device, sdk)
    start_backend()
    start_android(device, cli, phone=args.phone)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"Startup stopped. {error}")
