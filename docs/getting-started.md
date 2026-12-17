# Getting Started

This guide covers the shared local-development setup for the Mood Platform monorepo.

## Prerequisites

- Docker Desktop
- Python
- Node.js 22.13+ on the 22.x line or Node.js 24.3+ on the 24.x line, with npm
- For Android phone testing, Android SDK Platform-Tools. The [USB launcher](frontend/README.md#android-phone-over-usb) installs Expo Go 58 if needed.

## First-Time Setup

Use synthetic records in an isolated development environment. The Compose stack exposes development
ports and has no named PostgreSQL data volume. Keep personal data on a separately protected database
with a tested backup and restore procedure.

1. For a **new local diary** run this from the repository root. It creates a private `.env` with a
   random owner key, leaves provider credentials blank and refuses to overwrite an existing file.
   Skip this step if you already have an `.env`.

   ```sh
   python -c "from pathlib import Path; import secrets; template = Path('.env.example').read_text(encoding='utf-8'); Path('.env').open('x', encoding='utf-8').write(template.replace('OWNER_API_KEY=', 'OWNER_API_KEY=' + secrets.token_urlsafe(32)))"
   ```

2. Install the root and mobile workspace packages with `npm ci`. In a Python virtual environment run
   `python -m pip install -r apps/backend/requirements.txt pytest ruff pre-commit`. Run
   `pre-commit install` to enable local hooks.
3. New diary and demo databases need no encryption key. **For upgrades**, keep the original
   `APP_SECRET_ENCRYPTION_KEY` in the server and migration environments. Migration 000018
   requires it for existing integration secrets and validates any nonempty key, even on a fresh
   database. Never replace a key used to encrypt existing settings.
4. Keep `OWNER_API_KEY` private and follow [Owner access](backend/owner-access.md) to
   enroll the client after startup. The verifier uses `API_HEALTH_URL=http://localhost:8000/health/ready`
   and a host-accessible `DATABASE_URL`.
5. Set the public `EXPO_PUBLIC_API_BASE_URL` for the Expo process following the
   [device examples](frontend/README.md). Use HTTPS outside the synthetic emulator or loopback
   environment. Never place owner credentials in the app environment.

## Local Development Stack

For Android over USB, use the [phone launcher](frontend/README.md#android-phone-over-usb)
after first-time setup. Run `python .\scripts\start_local.py --phone` from the repository root.
It starts its own isolated stack and Expo. Continue with [a synthetic check-in](#try-a-synthetic-check-in).

For manual startup, run the following commands from the root with the launcher stopped.

```sh
docker compose up -d postgres redis
docker compose build api worker
docker compose run --rm api python -m alembic -c alembic.ini upgrade head
docker compose up -d api worker
```

Check readiness at `http://localhost:8000/health/ready`. Once ready,
use `python scripts/verify.py` for local checks and `npm run --workspace apps/frontend start`
for Expo. See [AGENTS.md](../AGENTS.md) for the separate test suites.

Use `docker compose stop` to pause the same containers and `docker compose start` to resume them.
The reset commands below remove data. Use them only for disposable databases.

## Database And Migrations

Canonical migration command from the repo root:

```bash
python -m alembic -c apps/backend/alembic.ini upgrade head
```

Set `DATABASE_URL` before running migrations.

PowerShell example:

```powershell
$env:DATABASE_URL="postgresql://mood:mood@localhost:5432/mood"
python -m alembic -c apps/backend/alembic.ini upgrade head
```

Optional `Makefile` shortcuts:

```bash
make db-up
make migrate
make migrate-sql
make revision MSG="describe change"
make db-down
```

Create a new migration after model changes:

```bash
python -m alembic -c apps/backend/alembic.ini revision --autogenerate -m "describe change"
```

If a migration fails:

1. Confirm PostgreSQL is running: `docker compose up -d postgres`
2. Verify `DATABASE_URL` points to the running database.
3. Retry the migration command.

Only for a disposable database, remove the Compose volumes and reapply migrations after PostgreSQL is ready.

```bash
docker compose down -v
docker compose up -d postgres
python -m alembic -c apps/backend/alembic.ini upgrade head
```

## Environment Notes

The API and worker require a PostgreSQL `DATABASE_URL` with a database name. The API also needs
`OWNER_API_KEY` in every mode. Use the same optional `OWNER_USER_ID` UUID on both processes.
Readiness checks PostgreSQL and `REDIS_URL`. Only `EXPO_PUBLIC_API_BASE_URL` belongs in Expo.
Compose overrides the host URLs for its internal network and sets the database name to `mood`.

Leave `WEARABLE_MODE=diary` for the [local stack](#local-development-stack). You can also run
`python scripts/start_local.py --backend-only` with Docker Desktop for the isolated diary stack.
See [startup configuration](backend/README.md#startup-configuration) for the dedicated demo
database, Google Health checks and worker limits. Imports are off by default. Keep
`GOOGLE_HEALTH_SYNC=false` for consent tests and synthetic exercises.

## Try a synthetic check-in

1. With the API ready, open the app. On **Connect your diary**, confirm the server address.
   Enter the private `OWNER_API_KEY` from the server's root `.env` file and tap **Verify and save**.
   The app continues to **Diary** on first use unless you opened a link. An enrolled phone
   skips this step. Reloading a browser tab requires the key again. Use synthetic records only.
2. Tap **Check in** at the top. Open the question mark beside a rating, pick a number and
   tap **Save check-in**. Once the entry syncs, open it in **Diary**. Check the answer and
   expand **Entry details**. In **Trends**, choose the same rating to see your example.
3. Open **Health**. Under **Fitbit history**, check **Past readings** and **Past requests**.
   Both are read-only and may be empty on a fresh database.
4. Inspect **Settings → Watch connection**. A fresh local install normally shows **Disconnected**.
   A dedicated [demo database](backend/owner-access.md#isolate-demonstrations) shows **Demo**.
   **Reconnect later** means the server detected old Fitbit settings or tokens.
   **Setup needed** means Google Health was selected but its server configuration needs
   attention. Check the API startup log for the field names. You can still save check-ins.

Fitbit sync has ended. Keep existing history and the original encryption key. To try
[Google Health consent](backend/google-health.md), use a separate test setup. No wearable
credentials are needed for the [synthetic replay tests](backend/README.md#test-with-synthetic-data).

## Test the start screen

On the enrolled test phone, select **Settings → Start screen → Check in**. Close the app
completely and reopen it. Tap **Cancel** or use Android's Back gesture before answering
and confirm you reach **Diary**. Open **Check in** again, pick a sample rating and switch
to another app. Return to confirm your draft is still there. Tap **Cancel** and restore
**Diary** as the start screen.

On the web, reload `/trends` on the test site. Confirm **Connect your diary** appears first.
Enter the test key and tap **Verify and save** to confirm you return to **Trends**.

## Test local reminders

Use the enrolled test phone and synthetic records above. Leave the API running.

1. Open **Settings → Reminders** and choose **Set up reminders**. Enable one window a few minutes
   ahead, outside quiet hours. Set its end one minute after its start. Select
   **Turn on reminders**. Deny permission first and confirm manual check-ins still work.
2. Allow notifications in the phone settings. Set a fresh future window and save again.
   Reopen the app, then lock the phone. Check that only one reminder appears and that the
   text reveals no diary details. The OS can delay delivery.
3. Tap the reminder, choose four example ratings and save. Confirm one entry in **Diary**.
   Check the owner-only [timing report](../apps/backend/diary.md#prompt-timing-report)
   for the matching window and response. Delivery time can be unknown.
4. Try **Skip prompt** on a second reminder in another window. Confirm a skip adds no diary entry.
   Choose **Turn off reminders** and confirm the setting stays off after reopening.

## Test offline capture on Android

Use the [USB launcher](frontend/README.md#android-phone-over-usb) and the enrolled test device
above. Airplane mode can leave USB forwarding active. Keep Metro running and the USB cable
connected so Expo Go can reload the app after a restart.

1. In a second terminal at the repository root, stop only the test API.

   ```powershell
   docker compose -p mood-platform-diary -f docker-compose.yml -f compose.diary.yml stop api
   ```

2. Turn on airplane mode. Save a check-in with only **Energy 4** selected. Confirm
   **Waiting to sync** in **Diary**. A minute later, save another example. Expand the card
   with the later time and choose **Delete** then **Delete copy**.
3. Close Expo Go completely and reopen the same project while the API is stopped. Confirm only
   the first example is pending. Turn off airplane mode and restart the test API.

   ```powershell
   docker compose -p mood-platform-diary -f docker-compose.yml -f compose.diary.yml start api
   ```

4. Keep the app open. Confirm the waiting card disappears and one entry appears under its
   date. Open it and check the original time, **Energy 4** and three unanswered ratings.
   Reopen **Diary** and check that neither a duplicate nor the deleted example appears.
   See [offline check-ins](frontend/README.md#offline-check-ins) for retry and access errors.

## Questionnaire pilot

You can use the diary and reminders without joining. The [measurement pilot](../research/protocols/measurement-pilot.md)
is a separate, optional 14-day check of question wording and burden. No wearable is needed.
Keep development rehearsals synthetic. Before using personal data, check private access,
backup and restore, deletion, [offline capture](#test-offline-capture-on-android) and
[notification delivery on the intended phone](#test-local-reminders).

1. Verify **Diary access** in Settings. Under **Reminders**, enable all three
   windows, check quiet hours and allow notifications. Let the phone sync with the API.
2. Open **Settings → Research study** and select **Review pilot**. Check the three windows
   and time zone. Only select **I agree, start tomorrow** if you want to participate.
   Day one starts at the next midnight in that time zone. Check the dates with **Refresh pilot**.
3. Open the app daily so it can extend the schedule and upload pending responses. Record
   brief private feedback on days 7 and 14 using the [decision worksheet](../research/results/measurement-pilot-template.md).
   To withdraw, use **Stop pilot** and **Confirm withdrawal**. This blocks pilot export.
   Reminders and diary records stay in place. Manage them separately.
4. After the final sync, run `python scripts/review_pilot.py` from the repository root
   on the machine running the local API. The script uses `OWNER_API_KEY` from the environment
   or root `.env` and reads the latest pilot on loopback. It prints a private summary and
   saves no raw data. Add `--json` for the complete aggregate breakdown. Keep the output
   private. Review the evidence and record the decision before planning a main study.

If you still see **Fitbit Integration**, the phone has loaded an older app. Close that
Expo session, start the current checkout with `python scripts/start_local.py --phone`,
and check for **Reminders** and **Research study** in Settings after verifying access.

## More Documentation

- [Frontend Notes](frontend/README.md)
- [Backend Notes](backend/README.md)
